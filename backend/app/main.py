from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import OperationalError

from backend.app import agent, commerce, workflows
from backend.app import assistant as support
from backend.app.assistant import ORDER_ID_PATTERN, AssistantInput
from backend.app.auth import Authenticated, Login, Session, TokenIdentity, authorized_session, login
from backend.app.db import settings, tenant_transaction
from backend.app.neon_services import live_return_capability
from backend.app.returns.policy import ItemCondition, ReturnReason

app = FastAPI(
    title="Autonomous Returns & Refunds API",
    version="0.1.0",
    description="Tenant-aware returns and refunds operations API.",
)
IdempotencyKey = Annotated[str, Header(min_length=1, max_length=128, pattern=r"^[!-~]+$")]
PageSize = Annotated[int, Query(ge=1, le=100)]


class ReturnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(pattern=ORDER_ID_PATTERN)
    line_no: int = Field(gt=0, le=2147483647)
    reason: ReturnReason
    condition: ItemCondition


class ApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=1, max_length=1000, pattern=r"\S")

    @field_validator("note")
    @classmethod
    def reject_null_byte(cls, note: str) -> str:
        if "\x00" in note:
            raise ValueError("Approval notes cannot contain null bytes")
        return note


def response(data, status=200):
    return JSONResponse(
        jsonable_encoder(data, custom_encoder={Decimal: str}),
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(workflows.WorkflowError)
async def workflow_error(_request: Request, exc: workflows.WorkflowError):
    return response({"detail": exc.code}, exc.status)


@app.exception_handler(OperationalError)
@app.exception_handler(psycopg.OperationalError)
async def database_error(_request: Request, _exc: psycopg.OperationalError):
    return response({"detail": "database_unavailable"}, 503)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    errors = [{"loc": err["loc"], "type": err["type"]} for err in exc.errors()]
    return response({"detail": errors}, 422)


@app.get("/live", tags=["operations"])
def live():
    return {"status": "ok"}


@app.get("/health", tags=["operations"])
def health():
    try:
        with tenant_transaction("") as conn:
            conn.execute("SELECT tenant_id FROM arr.tenants LIMIT 1").fetchone()
    except (psycopg.Error, OperationalError, ValueError):
        raise HTTPException(503, "database_unavailable") from None
    return {"status": "ok"}


@app.post("/auth/token", tags=["auth"])
def token(body: Login):
    return response(login(body))


@app.get("/auth/providers", tags=["auth"])
def auth_providers():
    config = settings()
    return response({
        "neon": bool(config.neon_auth_base_url),
        "agent": config.llm_provider.casefold() == "freellmapi"
        and bool(config.llm_base_url and config.llm_api_key and config.llm_model),
    })


@app.get("/auth/me", tags=["auth"])
def me(session: Authenticated):
    principal = session.principal
    return {"tenant": principal.tenant, "username": principal.username, "role": principal.role}


@app.get("/orders", tags=["orders"])
def orders(
    session: Authenticated,
    limit: PageSize = 50,
    after: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{0,128}$")] = "",
):
    return response(commerce.list_orders(session, limit, after))


@app.get("/orders/{order_id}", tags=["orders"])
def order_detail(order_id: Annotated[str, Path(pattern=ORDER_ID_PATTERN)], session: Authenticated):
    return response(commerce.order_detail(session, order_id))


@app.get("/returns", tags=["returns"])
def returns(session: Authenticated, limit: PageSize = 50, after: UUID | None = None):
    rows = session.conn.execute(
        """SELECT r.* FROM arr.returns r
           JOIN olist.orders o USING (tenant_id, order_id)
           JOIN olist.customers c USING (tenant_id, customer_id)
           WHERE r.tenant_id=%(tenant)s AND (%(after)s::uuid IS NULL OR r.id > %(after)s)
             AND (%(customer)s::text IS NULL OR
                  (c.customer_unique_id=%(customer)s AND r.origin='api'))
           ORDER BY r.id LIMIT %(limit)s""",
        {"tenant": session.tenant, "after": after, "limit": limit, "customer": session.customer_id},
    ).fetchall()
    return response(rows)


@app.post("/returns", tags=["returns"], status_code=201)
def submit_return(body: ReturnInput, session: Authenticated, idempotency_key: IdempotencyKey):
    session.require("customer", "agent")
    commerce.find_order(session, body.order_id)
    row, created = workflows.create_return(
        session.conn,
        session.tenant,
        session.principal.username,
        body.order_id,
        body.line_no,
        body.reason,
        body.condition,
        idempotency_key,
        workflows.business_date(),
    )
    return response(row, 201 if created else 200)


def visible_return(session: Session, return_id: UUID):
    row = workflows.find_return(session.conn, session.tenant, return_id)
    if session.customer_id is not None:
        if row["origin"] != "api":
            raise workflows.WorkflowError(404, "return_not_found")
        try:
            commerce.find_order(session, row["order_id"])
        except workflows.WorkflowError:
            raise workflows.WorkflowError(404, "return_not_found") from None
    return row


@app.get("/returns/{return_id}", tags=["returns"])
def return_detail(return_id: UUID, session: Authenticated):
    return response(visible_return(session, return_id))


@app.get("/returns/{return_id}/live", tags=["returns"])
def live_status(return_id: UUID, session: Authenticated):
    visible_return(session, return_id)
    return response(live_return_capability(session.tenant, return_id))


@app.post("/returns/{return_id}/approval", tags=["approvals"], status_code=201)
def approve_return(return_id: UUID, body: ApprovalInput, session: Authenticated):
    session.require("approver")
    row, created = workflows.review_return(
        session.conn,
        session.tenant,
        session.principal.username,
        return_id,
        body.decision,
        body.note,
    )
    return response(row, 201 if created else 200)


@app.post("/returns/{return_id}/refund", tags=["refunds"], status_code=201)
def refund_return(return_id: UUID, session: Authenticated, idempotency_key: IdempotencyKey):
    session.require("finance")
    row, created = workflows.queue_refund(
        session.conn,
        session.tenant,
        session.principal.username,
        return_id,
        idempotency_key,
    )
    return response(row, 201 if created else 200)


@app.get("/returns/{return_id}/refund", tags=["refunds"])
def refund_detail(return_id: UUID, session: Authenticated):
    visible_return(session, return_id)
    row = session.conn.execute(
        "SELECT * FROM arr.refund_transactions WHERE tenant_id=%s AND return_id=%s",
        (session.tenant, return_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "refund_not_found")
    return response(row)


@app.get("/returns/{return_id}/audit", tags=["audit"])
def audit(
    return_id: UUID,
    session: Authenticated,
    limit: PageSize = 50,
    after: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0,
):
    session.require("agent", "approver", "finance", "viewer")
    visible_return(session, return_id)
    rows = session.conn.execute(
        """SELECT id, actor, event_type, payload, created_at FROM arr.audit_events
           WHERE tenant_id=%s AND return_id=%s AND id > %s ORDER BY id LIMIT %s""",
        (session.tenant, return_id, after, limit),
    ).fetchall()
    return response(rows)


@app.post("/assistant", tags=["assistant"])
def assistant(body: AssistantInput, identity: TokenIdentity):
    plan = support.plan_support(body)
    model = support.classifier() if plan.intent == "escalate" and plan.vocabulary else None
    if model is not None:
        # Authorize before making the model request. Recheck membership once it returns.
        with authorized_session(identity):
            pass
        plan = support.classify_unknown_intent(plan, model)
    with authorized_session(identity) as session:
        return response(support.resolve_support(session, plan))


@app.post("/agent/tasks", tags=["agent"])
def create_agent_task(body: agent.AgentTaskInput, identity: TokenIdentity):
    return response(agent.execute_task(identity, body), 200)


@app.get("/agent/tasks/{task_id}", tags=["agent"])
def agent_task_status(task_id: UUID, session: Authenticated):
    return response(agent.get_task(session, task_id))
