# Autonomous Returns & Refunds Agent

A multi-tenant returns and refunds application built around a bounded AI agent. Customers describe an order issue in natural language; the agent plans a small, typed set of authorized backend tools, checks the order and policy, and prepares a return for customer confirmation. Human approval and finance authorization remain separate steps. Refunds settle only through the database simulator in this MVP.

## Application walkthrough

[Watch the captioned 2:20 walkthrough](docs/media/ARR_Final_Autonomous_Workflow_2026-12-10.webm) (**WebM, 1920×1080**). It demonstrates natural-language order lookup, ambiguity clarification, tenant boundaries, live model planning, persisted agent traces, provider-failure fallback, customer confirmation, human approval, finance queueing, simulated settlement, and task recovery after refresh.

The recording uses synthetic QA accounts and a disposable local PostgreSQL database. The model observation is actual FreeLLMAPI inference; fallback is explicitly identified; settlement is simulated. No real payment is made. See [executed test evidence](docs/TEST_EVIDENCE.md#final-customer-workflow-and-walkthrough--10-december-2026) for the commands, API/database checks, observed model metadata, and limitations.

## What it does

- **Conversation-first customer workspace:** resolve a customer's own latest order from a message, ask them to choose when several orders match, and present policy, eligibility, and return-draft cards. Execution details can be expanded when needed.
- **Bounded autonomous orchestration:** persist tasks and traces; ask FreeLLMAPI for a structured plan; validate that plan against the backend's expected tool sequence; execute only typed tools for authorized order lookup, policy retrieval, eligibility evaluation, return drafting, clarification, and status tracking.
- **Deterministic business controls:** the backend owns tenant and customer authorization, RBAC, return policy, refund arithmetic, idempotency, approvals, finance actions, and state transitions. The model cannot issue SQL, approve a return, queue a refund, or trigger settlement.
- **Tenant isolation:** tenant scope is transaction-local, tenant keys are included in database relationships, and PostgreSQL row-level security protects tenant-owned records. Customer order reads and commands also check ownership.
- **Financial safety:** append-only audit history and transactional outbox support traceable changes and retries. The refund worker writes exactly one simulated receipt for an idempotent successful settlement.
- **Real commerce foundation:** normalized Olist Brazilian E-Commerce orders, customers, products, and payments. Synthetic records are limited to missing return/refund workflow demonstrations and kept in separate domain tables.
- **Operations view:** authorized staff can inspect tenant-scoped task status, safe planner metadata, latency, retries, fallback observations, and persisted execution traces in the Agent Control Center.

## Architecture

- **Frontend:** Next.js App Router and TypeScript
- **API:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic
- **Database:** PostgreSQL (Neon-compatible), with separate `olist` and `arr` schemas
- **AI:** OpenAI-compatible FreeLLMAPI endpoint; bounded structured planning uses the configured planner chain. No Neon AI Gateway credits were purchased for the verified local walkthrough. The observed upstream route billing tier is not independently verified.
- **Settlement:** database-backed simulator; no live payment provider
- **Ingress/development:** Docker Compose and Nginx configuration are provided; public hosting still requires TLS, trusted proxy configuration, secret injection, and private gateway connectivity.

## Local setup

### Requirements

- Python 3.11 or newer
- Node.js 22 or newer
- PostgreSQL 16 (a disposable instance for tests)
- Optional: a running FreeLLMAPI gateway and its private API key for live model inference

### Install and configure

```sh
git clone https://github.com/Ayushdev-a1/autonomous-returns-refunds-agent.git
cd autonomous-returns-refunds-agent
./scripts/bootstrap_local.sh
cp .env.example .env
```

Edit `.env` locally with PostgreSQL connection settings and a randomly generated `JWT_SECRET`. Keep `.env` private; it is ignored by Git. See [secret configuration](docs/SECRETS_SETUP.md) for the variables and role guidance. Never put a database URL, Kaggle token, API key, or JWT secret in source control.

For live planning, set `LLM_PROVIDER=freellmapi`, `LLM_BASE_URL` to the gateway's private OpenAI-compatible `/v1` endpoint, and configure `LLM_API_KEY`, `LLM_MODEL`, and `LLM_AGENT_MODEL` with the intended planner chain. Confirm the upstream route is zero-priced before enabling it in a hosted environment. The local loopback gateway address is not reachable from a remote deployment or container; use an authenticated private network path there. If no provider is configured or the provider fails, the assistant uses its bounded deterministic fallback and labels that result.

### Migrate and start

Point `DATABASE_URL` at a least-privilege API login and `DATABASE_DIRECT_URL` at an administrative migration connection for the **local/disposable** database. Configure the worker URL separately when testing settlement. Then run:

```sh
/private/tmp/arr-release-venv/bin/alembic upgrade head
/private/tmp/arr-release-venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Check `GET http://127.0.0.1:8000/live` for process liveness and `GET http://127.0.0.1:8000/health` for database readiness. In another terminal:

```sh
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend run start
```

Open `http://localhost:3000`. Use the database-backed seed and Olist scripts in [deployment and data setup](docs/DEPLOYMENT.md) to create a tenant, import the dataset, and provision customer, approver, and finance memberships. The official Olist data is licensed CC BY-NC-SA 4.0; see [dataset provenance and reconciliation](docs/DATASET_REPORT.md).

To process a queued simulated refund, run the worker for the target tenant:

```sh
/private/tmp/arr-release-venv/bin/python -m backend.scripts.simulate_refunds --tenant <tenant-id>
```

## Tests and current evidence

Use PostgreSQL for integration tests and set `TEST_DATABASE_URL` to an isolated, disposable database. Never point it at a shared runtime or production Neon database.

```sh
/private/tmp/arr-release-venv/bin/python -m pytest -q -c pyproject.toml backend/tests
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Latest local checkpoint: **57 passed, 1 skipped** in the non-browser regression suite; the live FreeLLMAPI and deterministic-fallback browser acceptance cases each passed in separate runs. A 100-request authenticated order-read load profile completed with 100 successes, 342.16 requests/second, 20.90 ms p50, and 51.45 ms p95. The recorded return task observed `openai/gpt-oss-20b` at 606 ms and 350 tokens. The upstream route's billing tier was not independently verified. Historical ARR-Eval figures (500 scenarios/885 runs) were not rerun and are not claimed as current results. Full commands and caveats are in [test evidence](docs/TEST_EVIDENCE.md).

## Project status and release limits

The local customer-to-simulated-refund workflow and bounded orchestration are verified in the documented local environment. Production readiness is **not** claimed: Neon production migrations require the documented approval and restore preflight; public ingress, private FreeLLMAPI connectivity, upstream zero-price routing confirmation, and a conversation retention/redaction policy remain open. See [implementation status](docs/IMPLEMENTATION_STATUS.md), [release readiness](docs/RELEASE_READINESS.md), and the [security review](docs/SECURITY_REVIEW.md).
