"""Small, database-backed orchestration loop with a fixed authorized tool registry."""

import hashlib
import json
import re
from dataclasses import dataclass
from time import monotonic, sleep
from typing import Literal
from uuid import UUID, uuid4

import httpx
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from backend.app import assistant, commerce
from backend.app.auth import Identity, Session, authorized_session
from backend.app.returns.policy import (
    ReturnCase,
    ReturnPolicy,
    evaluate_return,
)
from backend.app.workflows import WorkflowError, business_date, lock

MAX_TOOL_CALLS = 5
MAX_PLANNER_ATTEMPTS = 2
PLANNER_RETRY_BACKOFF_SECONDS = 0.25


class AgentTaskInput(assistant.AssistantInput):
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[!-~]+$")


class EmptyToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrderLookupArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(pattern=assistant.ORDER_ID_PATTERN)


class EligibilityArgs(OrderLookupArgs):
    line_no: int = Field(gt=0, le=2147483647)


@dataclass(frozen=True)
class ToolDefinition:
    name: assistant.AgentToolName
    arguments: type[BaseModel]
    allowed_roles: tuple[str, ...]
    handler: Literal["lookup", "policy", "eligibility", "draft", "clarify"]


TOOL_REGISTRY: dict[assistant.AgentToolName, ToolDefinition] = {
    "lookup_order": ToolDefinition("lookup_order", OrderLookupArgs, ("customer", "agent"), "lookup"),
    "retrieve_policy": ToolDefinition("retrieve_policy", EmptyToolArgs, ("customer", "agent", "viewer"), "policy"),
    "evaluate_eligibility": ToolDefinition("evaluate_eligibility", EligibilityArgs, ("customer", "agent"), "eligibility"),
    "draft_return": ToolDefinition("draft_return", EmptyToolArgs, ("customer", "agent"), "draft"),
    "clarify": ToolDefinition("clarify", EmptyToolArgs, ("customer", "agent", "viewer"), "clarify"),
}


@dataclass(frozen=True)
class ToolContext:
    plan: assistant.SupportPlan
    order: dict | None = None
    policy: dict | None = None
    decision: dict | None = None


def _request_hash(body: AgentTaskInput) -> str:
    canonical = json.dumps(
        {"message": body.message, "order_id": body.order_id}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _required_steps(plan: assistant.SupportPlan) -> tuple[assistant.AgentToolName, ...]:
    if plan.intent == "policy":
        return ("retrieve_policy",)
    if plan.intent == "order":
        return ("lookup_order",) if len(plan.order_ids) == 1 else ("clarify",)
    if plan.intent != "return" or len(plan.order_ids) != 1:
        return ("clarify",)
    line_matches = list(assistant.LINE_REFERENCE.finditer(plan.claim_text))
    reason, condition = assistant.claims_from_message(plan.claim_text)
    ambiguous_lines = any(
        assistant.LINE_LIST.match(plan.claim_text, match.end()) for match in line_matches
    )
    if len(line_matches) != 1 or ambiguous_lines or reason is None or condition is None:
        return ("lookup_order", "retrieve_policy", "clarify")
    return ("lookup_order", "retrieve_policy", "evaluate_eligibility", "draft_return")


def _agent_plan(body: AgentTaskInput) -> assistant.SupportPlan:
    plan = assistant.plan_support(body)
    line_matches = list(assistant.LINE_REFERENCE.finditer(plan.claim_text))
    reason, condition = assistant.claims_from_message(plan.claim_text)
    return_words = {"return", "refund", "exchange"} & set(
        re.findall(r"[^\W\d_]+", plan.claim_text.casefold())
    )
    complete_return = bool(return_words) and len(line_matches) == 1 and reason and condition
    if complete_return:
        return assistant.SupportPlan(
            "return", plan.classification_source, plan.order_ids, plan.claim_text, plan.vocabulary
        )
    if plan.intent not in ("escalate", "policy"):
        return plan
    words = set(re.findall(r"[^\W\d_]+", plan.claim_text.casefold()))
    intent = plan.intent
    if words & {"package", "shipping", "shipped"}:
        intent = "order"
    elif {"send", "back"} <= words or "exchange" in words:
        intent = "return"
    if intent == plan.intent:
        return plan
    return assistant.SupportPlan(intent, plan.classification_source, plan.order_ids, plan.claim_text, plan.vocabulary)


def _planner_context(plan: assistant.SupportPlan) -> dict:
    reason, condition = assistant.claims_from_message(plan.claim_text)
    line_count = len(assistant.LINE_REFERENCE.findall(plan.claim_text))
    return {
        "intent": plan.intent,
        "has_order_reference": len(plan.order_ids) == 1,
        "line_reference_count": line_count,
        "reason_present": reason is not None,
        "condition_present": condition is not None,
        "support_terms": plan.vocabulary[:400],
    }


def _persist_initial(identity: Identity, body: AgentTaskInput, task_id: UUID):
    fingerprint = _request_hash(body)
    with authorized_session(identity) as session:
        lock(session.conn, session.tenant, "agent-task", f"{session.principal.username}:{body.idempotency_key}")
        # Serialize stale detection with the current runner's trace and status writes.
        existing = session.conn.execute(
            """SELECT id, request_hash, status, result, tool_calls, retry_count, created_at, updated_at,
                      (updated_at < now()-interval '5 minutes') AS stale
               FROM arr.agent_tasks WHERE tenant_id=%s AND actor=%s AND idempotency_key=%s
               FOR UPDATE""",
            (session.tenant, session.principal.username, body.idempotency_key),
        ).fetchone()
        if existing:
            if existing["request_hash"] != fingerprint:
                raise WorkflowError(409, "idempotency_key_conflict")
            recoverable = existing["status"] == "failed" or (
                existing["status"] == "running" and existing["stale"]
            )
            if recoverable and existing["retry_count"] < 2:
                session.conn.execute(
                    """UPDATE arr.agent_tasks SET status='running',result=NULL,tool_calls=0,
                       retry_count=retry_count+1,updated_at=now()
                       WHERE tenant_id=%s AND actor=%s AND id=%s""",
                    (session.tenant, session.principal.username, existing["id"]),
                )
                return existing, True, existing["retry_count"] + 1
            if existing["status"] == "running" and recoverable:
                session.conn.execute(
                    """UPDATE arr.agent_tasks SET status='failed',
                       result=%s,updated_at=now()
                       WHERE tenant_id=%s AND actor=%s AND id=%s""",
                    (
                        Jsonb({"message": "This task expired its retry limit. Start a new request."}),
                        session.tenant,
                        session.principal.username,
                        existing["id"],
                    ),
                )
                existing["status"] = "failed"
                existing["result"] = {"message": "This task expired its retry limit. Start a new request."}
            return existing, False, existing["retry_count"]
        session.conn.execute(
            """INSERT INTO arr.agent_tasks
               (tenant_id,id,actor,idempotency_key,request_hash,status)
               VALUES (%s,%s,%s,%s,%s,'running')""",
            (session.tenant, task_id, session.principal.username, body.idempotency_key, fingerprint),
        )
        return None, True, 0


def _record_trace(identity: Identity, task_id: UUID, attempt: int, seq: int, name, outcome, duration_ms):
    with authorized_session(identity) as session:
        task = session.conn.execute(
            """SELECT retry_count,status FROM arr.agent_tasks
               WHERE tenant_id=%s AND actor=%s AND id=%s FOR UPDATE""",
            (session.tenant, session.principal.username, task_id),
        ).fetchone()
        if task is None or task["retry_count"] != attempt or task["status"] != "running":
            raise WorkflowError(409, "agent_task_reclaimed")
        session.conn.execute(
            """INSERT INTO arr.agent_trace_events
               (tenant_id,task_id,seq,actor,tool_name,outcome,duration_ms)
               VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (
                session.tenant,
                task_id,
                seq,
                session.principal.username,
                name,
                outcome,
                min(max(duration_ms, 0), 60000),
            ),
        )


def _run_tool(session: Session, name: assistant.AgentToolName, ctx: ToolContext):
    definition = TOOL_REGISTRY.get(name)
    if definition is None:
        raise WorkflowError(403, "agent_tool_not_allowed")
    if session.principal.role not in definition.allowed_roles:
        raise WorkflowError(403, "agent_tool_not_allowed")
    arguments = {}
    if name == "lookup_order":
        if len(ctx.plan.order_ids) != 1:
            raise WorkflowError(404, "order_unavailable")
        arguments = {"order_id": next(iter(ctx.plan.order_ids))}
    elif name == "evaluate_eligibility":
        if ctx.order is None:
            raise WorkflowError(409, "agent_state_invalid")
        matches = list(assistant.LINE_REFERENCE.finditer(ctx.plan.claim_text))
        if len(matches) == 1:
            arguments = {"order_id": ctx.order["order_id"], "line_no": int(matches[0].group(1))}
    # Arguments are produced only from validated request state and authorized observations.
    definition.arguments.model_validate(arguments)
    handler = definition.handler
    if handler == "clarify":
        return {
            "kind": "clarification",
            "message": "Please provide one order, one item line, a return reason, and the item's condition.",
        }, ctx
    if handler == "policy":
        policy = ReturnPolicy()
        result = {
            "return_window_days": policy.return_window_days,
            "refund_shipping": policy.refund_shipping,
            "review_damaged_claims": policy.review_damaged_claims,
            "review_amount_threshold": str(policy.review_amount_threshold),
        }
        return {"kind": "policy", **result}, ToolContext(ctx.plan, ctx.order, result, ctx.decision)
    if handler == "lookup":
        order = commerce.order_summary(session, next(iter(ctx.plan.order_ids)))
        return {"kind": "order", "order": order}, ToolContext(ctx.plan, order, ctx.policy, ctx.decision)
    if handler == "eligibility":
        if ctx.order is None or ctx.policy is None:
            raise WorkflowError(409, "agent_state_invalid")
        matches = list(assistant.LINE_REFERENCE.finditer(ctx.plan.claim_text))
        reason, condition = assistant.claims_from_message(ctx.plan.claim_text)
        if len(matches) != 1 or reason is None or condition is None:
            raise WorkflowError(409, "agent_clarification_required")
        line_no = int(matches[0].group(1))
        # Recheck customer ownership in this transaction before reading any line facts.
        commerce.order_summary(session, ctx.order["order_id"])
        line = session.conn.execute(
            """SELECT o.status,o.purchased_at,i.price,i.freight
               FROM olist.orders o JOIN olist.order_items i USING (tenant_id,order_id)
               WHERE o.tenant_id=%s AND o.order_id=%s AND i.line_no=%s""",
            (session.tenant, ctx.order["order_id"], line_no),
        ).fetchone()
        if line is None:
            raise WorkflowError(404, "order_line_unavailable")
        if line["status"] != "delivered":
            result = {
                "line_no": line_no,
                "eligibility": "reject",
                "refund_amount": "0.00",
                "reason_code": "order_not_delivered",
                "human_approval_required": False,
            }
            return {"kind": "eligibility", **result}, ToolContext(
                ctx.plan, ctx.order, ctx.policy, {**result, "reason": reason.value, "condition": condition.value}
            )
        if line["purchased_at"].date() > business_date():
            raise WorkflowError(409, "order_purchase_in_future")
        case = ReturnCase(
            purchased_on=line["purchased_at"].date(),
            requested_on=business_date(),
            reason=reason,
            condition=condition,
            item_subtotal=line["price"],
            original_shipping=line["freight"],
        )
        decision = evaluate_return(case, ReturnPolicy())
        result = {
            "line_no": line_no,
            "eligibility": decision.eligibility.value,
            "refund_amount": str(decision.refund_amount),
            "reason_code": decision.reason_code,
            "human_approval_required": decision.requires_human_review,
        }
        return {"kind": "eligibility", **result}, ToolContext(
            ctx.plan, ctx.order, ctx.policy, {**result, "reason": reason.value, "condition": condition.value}
        )
    if handler == "draft":
        if ctx.order is None or ctx.decision is None:
            raise WorkflowError(409, "agent_state_invalid")
        if ctx.decision["eligibility"] == "reject":
            return {
                "kind": "not_eligible",
                "order_id": ctx.order["order_id"],
                "message": "This order does not meet the return policy. No return was created.",
                "eligibility": ctx.decision,
            }, ctx
        return {
            "kind": "draft",
            "order": ctx.order,
            "policy": ctx.policy,
            "eligibility": ctx.decision,
            "draft": {
                "order_id": ctx.order["order_id"],
                "line_no": ctx.decision["line_no"],
                "reason": ctx.decision["reason"],
                "condition": ctx.decision["condition"],
            },
            "message": "Review this draft and submit it to create a return. A flagged claim will require an approver.",
        }, ctx
    raise WorkflowError(400, "agent_tool_not_allowed")


def _finish(
    identity: Identity,
    task_id: UUID,
    attempt: int,
    status: str,
    result,
    tool_calls: int,
    planner_metrics=None,
):
    with authorized_session(identity) as session:
        row = session.conn.execute(
            """UPDATE arr.agent_tasks SET status=%s,result=%s,tool_calls=%s,planner_metrics=%s,updated_at=now()
               WHERE tenant_id=%s AND actor=%s AND id=%s AND retry_count=%s AND status='running'
               RETURNING id,status,result,tool_calls,created_at,updated_at""",
            (
                status,
                Jsonb(result),
                tool_calls,
                Jsonb(planner_metrics or {}),
                session.tenant,
                session.principal.username,
                task_id,
                attempt,
            ),
        ).fetchone()
        if row is None:
            raise WorkflowError(409, "agent_task_reclaimed")
    with authorized_session(identity) as session:
        return get_task(session, task_id)


def execute_task(identity: Identity, body: AgentTaskInput):
    task_id = uuid4()
    existing, created, attempt = _persist_initial(identity, body, task_id)
    if not created:
        if existing["status"] == "running":
            raise WorkflowError(409, "agent_task_in_progress")
        with authorized_session(identity) as session:
            return get_task(session, existing["id"])
    if existing is not None:
        task_id = existing["id"]
    planner_metrics = {}
    trace_offset = attempt * MAX_TOOL_CALLS
    last_seq = trace_offset
    completed_tools = 0
    try:
        plan = _agent_plan(body)
        expected = _required_steps(plan)
        actions = None
        model = assistant.classifier()
        if model is None or not hasattr(model, "plan_agent"):
            planner_metrics = {
                "execution_source": "deterministic_fallback",
                "fallback_reason": "planner_unavailable",
                "attempts": 0,
            }
            actions = expected
        else:
            for planner_attempt in range(MAX_PLANNER_ATTEMPTS):
                try:
                    actions = model.plan_agent(_planner_context(plan))
                    planner_metrics = {
                        **getattr(model, "last_metrics", {}),
                        "execution_source": "live_llm",
                        "attempts": planner_attempt + 1,
                    }
                    break
                except (
                    httpx.TimeoutException,
                    httpx.NetworkError,
                    httpx.HTTPStatusError,
                    RuntimeError,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                ) as exc:
                    planner_metrics = dict(getattr(model, "last_metrics", {}))
                    if planner_attempt + 1 < MAX_PLANNER_ATTEMPTS:
                        retry_after = 0.0
                        if isinstance(exc, httpx.HTTPStatusError):
                            try:
                                retry_after = float(exc.response.headers.get("retry-after", 0))
                            except (TypeError, ValueError):
                                retry_after = 0.0
                        delay = min(
                            1.0,
                            max(PLANNER_RETRY_BACKOFF_SECONDS * (2**planner_attempt), retry_after),
                        )
                        sleep(delay)
                    else:
                        planner_metrics.update(
                            {
                                "execution_source": "deterministic_fallback",
                                "fallback_reason": "planner_invalid_output"
                                if isinstance(exc, (ValueError, TypeError, KeyError, AttributeError))
                                else "planner_unavailable",
                                "attempts": planner_attempt + 1,
                            }
                        )
                        actions = expected
        if tuple(actions) != expected or len(actions) > MAX_TOOL_CALLS:
            result = {
                "kind": "clarification",
                "message": "I need a little more information before I can continue.",
                "intent": plan.intent,
            }
            _record_trace(identity, task_id, attempt, trace_offset + 1, "clarify", "clarification", 0)
            return _finish(
                identity, task_id, attempt, "awaiting_clarification", result, 1, planner_metrics
            )

        context = ToolContext(plan)
        observations = []
        for seq, name in enumerate(actions, 1):
            started = monotonic()
            try:
                with authorized_session(identity) as session:
                    observation, context = _run_tool(session, name, context)
            except WorkflowError as exc:
                if exc.code == "agent_task_reclaimed":
                    raise
                if exc.status not in (403, 404):
                    duration = int((monotonic() - started) * 1000)
                    _record_trace(identity, task_id, attempt, last_seq + 1, name, "failed", duration)
                    return _finish(
                        identity,
                        task_id,
                        attempt,
                        "failed",
                        {"message": "The agent could not complete this request. Please retry or contact support."},
                        completed_tools + 1,
                        planner_metrics,
                    )
                observation = {
                    "kind": "clarification",
                    "message": "That order or item is unavailable to your account.",
                }
                trace_name = "clarify"
            else:
                trace_name = name
            duration = int((monotonic() - started) * 1000)
            outcome = "clarification" if observation["kind"] == "clarification" else "succeeded"
            _record_trace(identity, task_id, attempt, trace_offset + seq, trace_name, outcome, duration)
            last_seq = trace_offset + seq
            completed_tools += 1
            observations.append(observation)
            if observation["kind"] == "clarification":
                break
        result = observations[-1] if observations else {"message": "Please clarify your request."}
        status = {
            "draft": "awaiting_customer_confirmation",
            "clarification": "awaiting_clarification",
        }.get(result["kind"], "completed")
        return _finish(identity, task_id, attempt, status, result, completed_tools, planner_metrics)
    except WorkflowError as exc:
        if exc.code == "agent_task_reclaimed":
            raise
        _record_trace(identity, task_id, attempt, last_seq + 1, "clarify", "failed", 0)
        return _finish(
            identity,
            task_id,
            attempt,
            "failed",
            {"message": "The agent could not complete this request. Please retry or contact support."},
            completed_tools + 1,
            planner_metrics,
        )
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        RuntimeError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        _record_trace(identity, task_id, attempt, last_seq + 1, "clarify", "failed", 0)
        return _finish(
            identity,
            task_id,
            attempt,
            "failed",
            {"message": "The agent could not complete this request. Please retry or contact support."},
            completed_tools + 1,
            planner_metrics,
        )


def get_task(session: Session, task_id: UUID):
    row = session.conn.execute(
        """SELECT id,status,result,tool_calls,planner_metrics,created_at,updated_at FROM arr.agent_tasks
           WHERE tenant_id=%s AND actor=%s AND id=%s""",
        (session.tenant, session.principal.username, task_id),
    ).fetchone()
    if row is None:
        raise WorkflowError(404, "agent_task_not_found")
    result = row["result"]
    if result:
        order_id = result.get("order_id") or result.get("draft", {}).get("order_id")
        if not order_id and result.get("order"):
            order_id = result["order"].get("order_id")
        if order_id:
            if session.principal.role not in ("customer", "agent"):
                raise WorkflowError(404, "agent_task_not_found")
            try:
                current_order = commerce.order_summary(session, order_id)
            except WorkflowError:
                raise WorkflowError(404, "agent_task_not_found") from None
            if result.get("order") is not None:
                result["order"] = current_order
            line_no = result.get("draft", {}).get("line_no")
            if line_no is not None and line_no not in {item["line_no"] for item in current_order["items"]}:
                raise WorkflowError(404, "agent_task_not_found")
    row["trace"] = session.conn.execute(
        """SELECT seq,tool_name,outcome,duration_ms,created_at FROM arr.agent_trace_events
           WHERE tenant_id=%s AND actor=%s AND task_id=%s ORDER BY seq""",
        (session.tenant, session.principal.username, task_id),
    ).fetchall()
    return row
