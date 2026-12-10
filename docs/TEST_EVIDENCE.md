# MVP verification evidence

Executed on 8 December 2026 with Python 3.13, PostgreSQL 16.13, Node 24 and Chrome 158 through Playwright 1.65.3. Independent QA used a fresh loopback PostgreSQL cluster. Its migration owner could create roles and had neither superuser rights nor RLS bypass.

## Combined acceptance run

Using a local PostgreSQL 16 instance listening on port 55474, create the isolated database and run the suite from the repository root. The connection example uses the local QA cluster's trust authentication.

```sh
psql -h 127.0.0.1 -p 55474 -U postgres -d postgres -v ON_ERROR_STOP=1 \
  -c 'CREATE ROLE qa_migrator LOGIN CREATEROLE NOSUPERUSER NOBYPASSRLS'
createdb -h 127.0.0.1 -p 55474 -U postgres -O qa_migrator arr_independent_qa
.venv/bin/pip install 'playwright>=1.51,<2'
(cd frontend && npm ci)

TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_independent_qa \
  DATABASE_DIRECT_URL=postgresql://poison@127.0.0.1:1/never_connect \
  DATABASE_WORKER_URL=postgresql://poison@127.0.0.1:1/never_connect \
  ARR_BROWSER_E2E=1 .venv/bin/pytest -q backend/tests
```

**32 passed in 9.64 seconds** on the independent fresh-cluster run. The final rerun after adding the approval-note null-byte regression assertion passed **32 tests in 9.18 seconds** using the same command. The run emitted FastAPI's TestClient and Alembic's configuration deprecation warnings. Pytest applied the migrations twice, and the tests used fresh tenant IDs. QA overrides the API, direct migration and worker connections to the isolated test database. The direct and worker URLs in the command deliberately point to an unreachable local port to exercise this isolation. Without `TEST_DATABASE_URL`, the PostgreSQL suites skip. The browser suite also requires `ARR_BROWSER_E2E=1`. Chrome is the default channel. To use Playwright's downloaded Chromium, install it with `.venv/bin/python -m playwright install chromium` and set `ARR_BROWSER_CHANNEL=` in the browser test command.

| Test group              | Count | Observed behavior                                                                                                                                                                                                                                                                                                                                                                               |
| ----------------------- | ----: | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Return policy units     |     5 | Eligible and expired cases, optional freight calculation, amount above review threshold, invalid purchase/request chronology                                                                                                                                                                                                                                                                    |
| HTTP API and PostgreSQL |    10 | Health succeeds against migrated PostgreSQL. Auth and current tenant role gating, customer order ownership, tenant RLS read and write rejection, audit immutability, exact partial BRL amount, repeat approval and refund requests, approval input rejection, order-level paid ceiling, concurrent queueing and full queue transaction rollback pass.                                           |
| Olist importer          |     3 | A wrong SHA-256 writes no rows. The CSV fixture retains UTF-8 and leading ZIP zeroes and imports twice without duplicates. An orphan payment rejects and rolls back the entire import.                                                                                                                                                                                                          |
| Refund worker           |     4 | Concurrent workers record exactly one same-tenant receipt for a queued refund. A transient simulated failure can recover, the third failed attempt terminates without a receipt, and an error after inserting a simulated receipt rolls back all settlement state.                                                                                                                              |
| Support assistant       |     9 | Fallback order and policy responses use server data. A customer cannot access another customer's or tenant's order. Drafts require confirmation and leave return rows unchanged. Ambiguous, negated or unknown items escalate. Unauthorized model outputs and connection errors fall back. Captured model input contains filtered vocabulary and omits raw identifiers and commands.            |
| Browser acceptance      |     1 | Chrome used the real Next.js proxy, Uvicorn and PostgreSQL. A mobile customer looked up an owned order, queried the policy, and submitted a damaged-item return. A separate approver approved it, a finance user queued it, and the simulator CLI settled it once. The customer saw `Succeeded`, finance saw the audit event, and PostgreSQL showed one BRL 100.00 receipt matching the ledger. |

The same-target test database guard was exercised separately using `TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55472/arr_qa`, `DATABASE_DIRECT_URL=postgresql://other@localhost:55472/arr_qa` and `.venv/bin/pytest -q backend/tests/test_postgresql_acceptance.py -k repeatable_migration`. Setup rejected the aliased application database before applying migrations.

## Real Olist through Uvicorn

Started `.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` from the root with `DATABASE_URL` read from `.env`. A loopback HTTP check observed 200 from both `/live` and `/health`. An ephemeral viewer signed in, listed orders, and loaded an actual Olist order detail containing its customer, items and payments with HTTP 200. The order response had `Cache-Control: no-store`. The temporary viewer was removed after the check.

The AI reviewer also exercised the assistant's provider adapter against an ephemeral local HTTP gateway, inspecting the OpenAI-compatible request and redacted support vocabulary and confirming fallback for rate limiting, oversized output and timeouts.

## External dependencies

The suite used isolated PostgreSQL databases populated with controlled tests. The [dataset verification report](DATASET_REPORT.md) records the official Olist import, replay and integrity checks; Neon connectivity and production-branch import are recorded below. Kaggle personal-token download remains unverified because that credential is absent. The earlier classifier-backed FreeLLMAPI assistant checkpoint is recorded below; the newer stateful orchestration milestone is not yet verified. The refund worker used the local simulator throughout.

## Neon production branch checkpoint

- `neon --version` returned **9.15.3**. The requested `neon init` linked project `delicate-resonance-02170626` to branch `production`. `neon deploy` reported Postgres, Neon Auth, Functions, AI Gateway and Realtime and pulled 11 branch variables into the private `.env`. `neon skills status --global` reported all seven Neon skills up to date. Codex listed the Neon MCP server as enabled with OAuth sign-in pending.
- `alembic upgrade head` succeeded twice against Lakebase Postgres 18.7. `alembic current` returned `0003 (head)`. Both Olist import runs and independent `olist verify` reported 441,464 source records, the pinned v2 SHA-256, and `orphan_count: 0`. The demo seed reported three synthetic scenarios.
- Root `npm run build` printed `Compiled successfully`, completed TypeScript, and generated the portal. FastAPI and the built Next.js portal served loopback requests. FastAPI `/live`, `/health`, and the portal root returned HTTP 200.
- Chrome used a disposable Neon Auth account linked to a tenant membership. Signup, managed portal sign-in and authenticated real Olist order detail each returned HTTP 200. The deployed Function returned HTTP 401 for an anonymous request and HTTP 200 through the authorized portal. A committed change to a synthetic return's opaque signal caused the browser to retrieve return details again with HTTP 200. Both disposable managed identities and memberships were removed.
- The authenticated Neon AI Gateway `/v1/models` returned HTTP 200 with **70 catalog entries and zero enabled models**. Neon reported that credits are required. No Neon model generation was verified; no credits were purchased.
- With `ARR_BROWSER_E2E=1` and `TEST_DATABASE_URL` set to the disposable local PostgreSQL database, `.venv/bin/pytest -q backend/tests` reported **34 passed in 13.64s**. The additional tests reject foreign-tenant managed sign-in and unauthorized Realtime capabilities. Catalog tests verified that business tables retain forced RLS and that the opaque Realtime projection grants neither app role read access.

## FreeLLMAPI agent checkpoint

The user-supplied FreeLLMAPI settings were added to the private root `.env` without printing or committing secret values. Its mode remains `600`, and all other variables were preserved. The supplied port `3001` refused connections; the running desktop app reports port `31415`, so `LLM_BASE_URL` was set to that endpoint with the `/v1` API path. The configured model remains `auto:default`. `.venv/bin/python -m backend.scripts.validate_credentials` reported `Configuration format valid`, `FreeLLMAPI gateway: configured`, and `Neon runtime host: configured`.

Authenticated `GET /v1/models` on the discovered endpoint returned HTTP 200 with **326 entries**. The named `auto:default` chain was not listed in that catalog response, so it was checked directly. A structured `POST /v1/chat/completions` using `auto:default` returned HTTP 200 and `{"intent":"order"}`. The router reported `openai/gpt-oss-120b`, **2,904 ms**, **139 prompt tokens**, **49 completion tokens**, **188 total tokens**. A second exact adapter-format request returned HTTP 200 and `{"intent":"order"}` from `google/gemini-3.5-flash-lite` in **13,508 ms** with **77 prompt**, **11 completion**, and **88 total tokens**. The ambiguous phrase `can you help me` returned `escalate` from the same model in **12,286 ms** with **77 prompt**, **12 completion**, and **89 total tokens**. The free fallback pool can route different calls to different models.

The bounded adapter requests JSON output, accepts only the four allowed intents, and reports `classification_source=model` only after valid inference. The model receives filtered support vocabulary, has no tools or transaction access, and cannot choose order IDs or supply order facts. The API checks membership before inference, closes that transaction, then rechecks membership and uses the tenant/customer-scoped `commerce.order_summary` tool. Provider timeout or invalid output is marked `classification_source=deterministic`. Return parsing, policy, eligibility, calculations, approvals, refund queueing, audit and settlement remain server-controlled.

Executed acceptance evidence:

- **Live model API acceptance:** `ARR_LIVE_MODEL_ACCEPTANCE=1 .venv/bin/pytest -q backend/tests/test_live_model_acceptance.py` passed **1 test in 48.61s** on isolated local PostgreSQL. Actual inference grounded an owned order. Ambiguous requests, injected instructions, an order belonging to another customer, and a nonexistent order returned no fabricated order details or draft. Counts for returns, approvals, refunds, audit events, outbox events and receipts remained unchanged. During the run, later provider requests could fall back safely.
- **Live browser customer-to-refund flow:** `ARR_BROWSER_E2E=1 ARR_LIVE_MODEL_E2E=1 .venv/bin/pytest -q backend/tests/test_browser_acceptance.py -k live-freellmapi` passed **1 test in 14.36s**. Chrome used FastAPI, Next.js and isolated PostgreSQL. The live model grounded the owned order and generated a damaged-item draft; the customer reviewed and submitted it, an approver approved it, finance queued it, and the simulator wrote exactly one matching BRL receipt. No external payment was sent.
- **Provider failure/recovery tests:** `backend/tests/test_assistant_acceptance.py` passed **13 tests**. The suite injects HTTP 429, read timeout, connection failure, malformed and action-bearing model outputs, verifies deterministic no-action fallback, then verifies a later request recovers after a simulated 429.
- **Full deterministic regression:** `ARR_BROWSER_E2E=1 .venv/bin/pytest -q backend/tests` passed **38 tests, 2 skipped, in 14.46s**. The skipped cases are the opt-in live model test and live model browser variant; each was run separately above. Application/direct/worker database URLs were set to an unreachable poison URL while `TEST_DATABASE_URL` pointed at isolated local PostgreSQL.
- **Free-tier/privacy boundary:** No Neon AI Gateway credits or paid model were used. Actual model names and token usage were recorded from gateway responses. Prompts contained only the bounded support vocabulary; order IDs and injected commands were not sent to the model.
- **Neon liveness after code changes:** Read-only requests to the existing FastAPI process returned HTTP 200 from `/live` and database-backed `/health` against the running Neon-backed configuration.
- **Git/CI inspection:** Read-only local Git inspection found branch `main` with no local commits or remotes, and all project files untracked in this workspace. The connected GitHub repository has `main` plus four feature branches; `.github` is absent on remote `main` and `feature/mvp-integration`. No CI workflow file was present in the workspace. `.env`, `.env.local`, `.neon`, and `data/` are ignored. No Git, CI, or user configuration files were overwritten.

The live gateway is local to this workstation at the time of the run. Its loopback URL is not a hosted deployment URL. The active FreeLLMAPI chain may rate-limit or time out; the app returns a deterministic clarification in that case. Live tests are opt-in to avoid consuming free-tier quota during routine CI.

## Bounded autonomous orchestration checkpoint

**Updated 8 December 2026:** the original failed planner experiments below are historical and are superseded by the measured route and live execution evidence here.

This checkpoint adds persistent agent tasks and append-only execution traces, a typed five-tool registry, server-derived tool sequences, and a frontend path through `POST /agent/tasks`. The task planner receives only bounded support vocabulary and request-shape metadata. It cannot query the database directly or call approval, refund, payment, audit, or SQL tools. Existing deterministic policy, tenant/RBAC checks, idempotency, human approval, and simulated settlement remain the enforcement points.

Executed deterministic evidence on the isolated PostgreSQL database at `127.0.0.1:55474`:

- The latest full command `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ARR_BROWSER_E2E=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance .venv/bin/pytest -q backend/tests` executed on 8 December and reported **48 passed, 3 skipped, 1 error in 94.16 seconds**. The three skips are opt-in live tests. The sole error was browser fixture setup: Next never became healthy and Node reported `ERR_INVALID_PACKAGE_CONFIG` while reading `frontend/node_modules/next/dist/compiled/zod/package.json` (`operation canceled`). The failure occurred before browser navigation or any business workflow. The first full run had 44 passed and four fake-response metric failures; response handling was fixed and the final run removed those failures. Thus all runnable nonbrowser regressions pass, but the full suite is not green.
- `.venv/bin/ruff check backend/app backend/tests backend/scripts` passed. `.venv/bin/python -m compileall -q backend` and `git diff --check` also passed.
- Focused planner suite `.venv/bin/pytest -q backend/tests/test_agent_acceptance.py` passed **5 tests, 6 skipped** after adding compatibility for lightweight test responses. Ruff, Python compilation and `git diff --check` passed. A fresh root `npm run build` and a frontend `npm run typecheck` produced no progress/output and were interrupted; the earlier production build after the frontend integration remains the last successful build evidence.

Live orchestration evidence and limitations:

- The local FreeLLMAPI app was reachable at `127.0.0.1:31415`; authenticated `GET /v1/models` returned HTTP 200 with **326 entries**. It supports named `auto:<profile>` routing. A separate free-only `arr-planning-free` profile was created locally and selected through private `.env` setting `LLM_AGENT_MODEL=auto:arr-planning-free`; the application’s active default chain was restored. The credentials and local profile configuration are not committed.
- Root-cause probes showed the previous 96-token cap was too small: GPT-OSS consumed 94 reasoning tokens at that limit and stopped before completing the plan. A compact JSON-mode prompt at the measured 160-token budget completed exact plans with `finish_reason=stop`; probes reported completion usage around 118–131 tokens including roughly 77–104 reasoning tokens. No `reasoning_effort` hint is sent because the gateway rejected it for one tested route. The selected cap leaves observed headroom without arbitrarily increasing output.
- Fixed four-case benchmark (complete return, ambiguous return, policy lookup, order status), one request per case per route, 160 completion tokens, 20-second timeout. Both `auto:default` and `auto:arr-planning-free` produced **4/4 valid JSON, 4/4 valid plans, 4/4 exact plans, 0/4 timeouts**. Default mean/median latency was **617/556 ms**, mean total tokens **307**, mean reasoning tokens **64**. Dedicated chain mean/median latency was **514/552 ms**, with the same exactness, zero timeouts, and routing to `groq/openai/gpt-oss-20b`. This small sample is a measured smoke benchmark, not a statistical guarantee. Direct GPT-OSS model ID produced one 400 and three rate limits; direct Nemotron produced four 502s; Gemini Flash Lite achieved 3/4 exact plans with one timeout (mean 6,369 ms); Gemini Flash timed out on all four. Router mode appeared reliable in this small historical sample. No paid route was intentionally selected and no credits were purchased; billing tier could not be independently verified for every later profile route.
- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ARR_LIVE_AGENT_ACCEPTANCE=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance .venv/bin/pytest -q backend/tests/test_live_agent_acceptance.py` passed **1 test in 3.42 seconds** on the final rerun using actual inference via `auto:arr-planning-free`. It completed the four-step authorized return draft and recorded exact tool trace and model metrics; independent assertions covered ambiguity clarification, prompt injection (including instruction-like policy words), foreign customer order denial, nonexistent order/hallucination prevention, and zero financial writes. This verifies a live multistep API run, not the complete browser workflow.
- Browser acceptance was rerun twice with a 90-second portal startup allowance, including once sequentially after build activity stopped. The API health check succeeded, but Next did not listen. One log showed `ERR_INVALID_PACKAGE_CONFIG` reading the bundled Zod package (`operation canceled`); the sequential rerun emitted only the npm/Next banner and ANSI terminal reset, then remained unhealthy for 90 seconds. Both tests errored before browser navigation or business steps; agent-task browser-to-simulated-refund remains **unverified**. The earlier classifier-backed browser flow remains separately verified.
- Neon migrations 0004–0007 were applied with `alembic upgrade head` on disposable child branch `arr-agent-migration-check`; read-only catalog checks verified head `0007`, RLS and FORCE RLS on both task/trace tables, append-only trace trigger, metrics column, owner FK, and runtime trace-delete denial. Production remained at revision `0003`. The scratch branch is set to expire within two days.
- No paid model was intentionally selected and no Neon AI Gateway credits were purchased. The configured payment execution remains simulated. Overall orchestration was not yet verified at this historical checkpoint, pending the browser workflow recorded below.

GitHub comparison was read-only. Local Git has a `main` branch with no commits or remotes; all workspace files are untracked. GitHub `main` has its own MVP history and contains `README.md` and `backend/app/main.py`, while agent orchestration files and `.github/workflows/ci.yml` were not found on that branch. Five remote branches were listed (`main` plus four feature branches). No existing remote branch or user change was modified. A safe publication branch still needs to be based on the remote history before any push.

## Frontend runtime recovery and end-to-end verification

This checkpoint supersedes the earlier browser-startup blocker above. No paid model was intentionally selected, no Neon AI Gateway credits were purchased, refunds remained simulated, and production Neon was not modified. Later benchmark notes clarify that the named profile's billing tier could not be independently verified.

- Environment diagnosis: Node `v24.22.2` satisfies the installed Next.js engine (`>=20.9`); npm was `11.19.1`; APFS verification passed; approximately 12 GiB disk space was available. The existing shared npm cache had a root-owned entry and `npm cache verify` failed with `EPERM`. The prior package error occurred in `frontend/node_modules/next/dist/compiled/zod/package.json` while a shared Next development server was using the same `.next` directory.
- Repaired frontend dependencies with `npm ci --prefix frontend --cache /private/tmp/arr-npm-cache --no-audit --no-fund`; it installed 32 packages from the existing lockfile without changing the lockfile. Build and acceptance use a temporary staged copy of the portal and its production build, avoiding the running development server's shared `.next` output.
- Python environment diagnosis: the workspace `.venv` contained cloud-evicted (`dataless`) files, and pytest stalled while reading the similarly evicted `pyproject.toml`. Created a temporary environment at `/private/tmp/arr-agent-venv` from the existing declared project dependencies and used `/private/tmp/arr-pytest.ini`; application source and dependency declarations were not changed for this workaround.
- Fresh staged production build completed successfully on Next.js 16.5.1: compilation, TypeScript, and static page generation all completed. The production server started in the browser acceptance fixture and served the workflow. A separate root production smoke earlier returned HTTP 200 with 6,515 response bytes.
- Live browser command: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ARR_BROWSER_E2E=1 ARR_LIVE_MODEL_E2E=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance /private/tmp/arr-agent-venv/bin/pytest -vv -s backend/tests/test_browser_acceptance.py -k live-freellmapi`. Result: **1 passed, 1 deselected, 3 warnings in 22.70s**. The test used actual FreeLLMAPI inference via `auto:arr-planning-free`, then exercised customer request, authorized order lookup and multi-tool planning, customer review/submission, human approval, refund queueing, simulated settlement, and customer status refresh.
- Receipt outcome: the live return's browser test queries rows scoped by its `(tenant_id, return_id)`, joins by `(tenant_id, refund_id)`, and requires exactly one successful BRL 100.00 receipt. An independent read-only query on the isolated test database found **2 of 2** latest completed browser acceptance returns each had exactly one successful matching receipt (`2|2`). QA reviewed the assertion. The aggregate used a local PostgreSQL superuser because forced RLS correctly hides rows from an unscoped QA role; it is not presented as an independent RLS test.
- Full regression command: `PYTHONPATH=/Users/ayushanand/Desktop/code/ARR PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ARR_BROWSER_E2E=1 ARR_LIVE_MODEL_E2E=1 ARR_LIVE_AGENT_ACCEPTANCE=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance /private/tmp/arr-agent-venv/bin/pytest -q -c /private/tmp/arr-pytest.ini --rootdir=/Users/ayushanand/Desktop/code/ARR backend/tests`. Result: **51 passed, 1 skipped, 3 warnings in 64.77s**. The skip remains the suite's one opt-in test not exercised by this command; the requested live planner and browser tests were enabled.
- Ruff, Python compilation, and `git diff --check` passed after the fixture adjustment. The browser harness change stages the existing frontend files and runs production build/start; it does not change product source or dependency versions.
- Production database status: Neon production remains at migration `0003`. Revisions `0004`–`0007` were verified on a disposable Neon child branch only. See [the production migration plan](NEON_MIGRATION_PLAN.md); production application remains pending explicit approval.

Autonomous orchestration is **VERIFIED for the local isolated environment** based on actual live inference, the browser business outcome, the exactly-one simulated receipt assertion, and the clean full regression. Public hosting and authenticated Kaggle token download remain separate open release items.

## Release engineering checkpoint — 8 December 2026

This is the latest release-readiness evidence and supersedes earlier environment-specific blockers. It does not authorize production migration or remote publication.

### Environment and app startup

- Node/npm: `node --version` returned `v24.22.2`; `npm --version` returned `11.19.1`. `npm cache verify --cache /private/tmp/arr-npm-cache` reported verified cache content. `npm ci --prefix frontend --cache /private/tmp/arr-npm-cache --offline --no-audit --no-fund` added **32 packages** from the existing lockfile; no package-lock was changed.
- `scripts/bootstrap_local.sh` created/verified `/private/tmp/arr-release-venv` from `backend/requirements.lock`. Python is `3.13.5`, pip is `26.3`, and `pip check` returned `No broken requirements found`. Application package pins came from the successful prior test environment; no runtime dependency was upgraded. The former cloud-backed `.venv` remains unchanged because moving it blocked on File Provider hydration.
- Started Uvicorn with the release venv on loopback. `GET http://127.0.0.1:8000/live` returned `{"status":"ok"}` and HTTP **200**. `GET /health` returned HTTP **200** on a 30-second retry against the configured Neon runtime database; the first 15-second request timed out. Health performs a read-only `SELECT` and did not modify Neon.
- Restored Next.js dev server: Turbopack reported Ready in 308 ms; `GET http://127.0.0.1:3000/` returned HTTP **200**, 10,559 bytes.
- Fresh production portal build and startup ran in the staged browser fixture during the full regression below. A separate direct `npm run typecheck` attempt stalled against cloud-backed workspace files, so it was interrupted; the staged `next build` completed TypeScript and static page generation.

### Full live acceptance and concurrency

Full command:

```sh
PYTHONPATH=/Users/ayushanand/Desktop/code/ARR \
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
ARR_BROWSER_E2E=1 ARR_LIVE_MODEL_E2E=1 ARR_LIVE_AGENT_ACCEPTANCE=1 \
TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance \
/private/tmp/arr-release-venv/bin/python -m pytest -q \
  -c /private/tmp/arr-pytest.ini \
  --rootdir=/Users/ayushanand/Desktop/code/ARR backend/tests
```

Result: **51 passed, 1 skipped, 3 warnings in 54.55s**. The isolated database was local PostgreSQL; the fixture checked it against the application URLs and directed runtime, direct, and worker roles to the isolated target. Browser testing performed real inference through `auto:arr-planning-free` and reached a completed customer-to-simulated-refund outcome. The acceptance assertion requires exactly one matching succeeded BRL 100.00 receipt. Payment execution remained simulated.

Additional representative concurrency command:

```sh
PYTHONPATH=/Users/ayushanand/Desktop/code/ARR \
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance \
/private/tmp/arr-release-venv/bin/python -m pytest -q \
  -c /private/tmp/arr-pytest.ini \
  --rootdir=/Users/ayushanand/Desktop/code/ARR \
  backend/tests/test_refund_worker.py::test_simulated_refund_executes_exactly_once_under_worker_race \
  backend/tests/test_postgresql_acceptance.py::test_concurrent_refund_replays_share_one_ledger_and_outbox \
  backend/tests/test_postgresql_acceptance.py::test_concurrent_distinct_returns_cannot_exceed_order_payments
```

Result: **3 passed in 0.66s**. The cases covered four concurrent workers (one settlement), six replaying refund requests (one ledger/outbox), and two returns competing against the same paid balance.

### Live free-only planner benchmark

Command: `/private/tmp/arr-release-venv/bin/python backend/scripts/benchmark_agent_routes.py --route auto:arr-planning-free --runs 1 --max-tokens 160 --timeout 20`.

The fixed four-case run produced **4/4 valid JSON, 4/4 valid plans, 4/4 exact plans, and 0 timeouts**. The current chain routed all four requests to `google/gemini-3.5-flash-lite`. Mean latency was **10,901 ms**, median latency **11,373 ms**, and mean total usage **155 tokens**; reasoning-token usage was not returned. This latency is materially higher than the earlier benchmark, and the one-run sample is not a reliability guarantee. The selected chain was not changed; only its configured free-only route was called.

### Security, CI, Docker, and Git

- `npm audit --prefix frontend --offline --audit-level=high` reported **0 vulnerabilities**.
- After the first Python scan found 12 advisories in the temporary installer `pip 25.1.1`, updated only the temporary environment's pip to 26.3. The repeat `/private/tmp/arr-audit-venv/bin/pip-audit --path /private/tmp/arr-release-venv/lib/python3.13/site-packages --skip-editable --timeout 10` reported **No known vulnerabilities found**. Locked application package versions were unchanged.
- `docker compose config --quiet` passed. `docker compose build api frontend` was attempted, but the local Docker daemon socket was unavailable (`operation not permitted` / no server version); opening `/Applications/Docker.app` failed with `kLSNoExecutableErr`. Image builds and Nginx runtime syntax remain unverified. Workflow CI now includes container builds for GitHub runners.
- Added `.github/workflows/ci.yml` for PostgreSQL-backed Python tests, frontend typecheck/build, container images, and npm/Python dependency audits. It is local-only and has not run on GitHub.
- Local `git status` reports an unborn `main`, no commits, no index, and no remote; no files are staged. Read-only GitHub audit saw `main` and four feature branches. `.env`, `.neon`, Olist data, node modules, Next output and `.venv` are ignored; `.env` and `.neon` are mode `0600`. No GitHub refs were changed.

### Neon boundary

- Using the configured direct URL with `default_transaction_read_only=on`, a read-only query returned `alembic_revision=0003`.
- Historical 8 December result, superseded by the 9 December follow-up below: the CLI branch listing timed out before a fresh child could be created. The user later completed sign-in and the fresh child migration was completed; application acceptance and restore limitations are recorded below.
- Backup/PITR availability, restore-point usability and recovery owner remain unverified. Production migration remains blocked and was not run. The precise preflight and gated command are in [NEON_MIGRATION_PLAN.md](NEON_MIGRATION_PLAN.md); phase status is in [RELEASE_READINESS.md](RELEASE_READINESS.md).


## Continued release blocker verification — 8 December 2026 (historical attempt)

This follow-up was executed in the hydrated candidate clone at `/private/tmp/arr-release-candidate`, branch `release/production-readiness-2026-12`, based on remote `main` commit `1467287e60535c0f3deaea4e843093c33e3b69ad`. All tests used a temporary local PostgreSQL 16.13 cluster on port 55474; the fixture forced runtime/direct/worker database settings to the disposable test URL and rejected application DB aliasing. Free model credentials were loaded from the private workspace `.env` into test-only `ARR_ACCEPTANCE_LLM_*` process variables; they were not written into the clone or printed.

### Hydrated release checks

- `npm ci --no-audit --no-fund` in the candidate frontend installed 32 packages from the committed lockfile.
- `ruff check backend`, `python -m compileall -q backend`, `npm run typecheck`, and `ARR_API_ORIGIN=http://127.0.0.1:8000 npm run build` all passed. Next.js 16.5.1 compiled, completed TypeScript, generated static pages, and finalized the build.
- Earlier full live command (before the final recovery-race fix and provider-fallback disclosure changes): `/private/tmp/arr-release-venv/bin/python /private/tmp/run-arr-release-tests.py`. It ran the full pytest suite with live browser, FreeLLMAPI and live agent acceptance flags against isolated PostgreSQL. Result: **52 passed, 1 skipped, 3 warnings in 51.35s**. Actual inference used `auto:arr-planning-free`; the browser workflow completed through human approval and one simulated receipt. The post-fix regression and fallback browser evidence are listed in the 9 December section below; a new full live-model suite was not run after the free provider quota/billing review.
- An earlier hydrated attempt failed due the temporary pytest config being absent. The next attempt ran 49 tests successfully but the two opt-in live tests failed setup because the fixture had cleared inherited model settings. Dedicated `ARR_ACCEPTANCE_LLM_*` values and assertions for the exact free-only chain fixed this; the final suite passed. These settings are stripped before the browser's API child receives only the intended `LLM_*` values.

### Measured authenticated read load

Command: `PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_llm_acceptance /private/tmp/arr-release-venv/bin/python -m pytest -s -q -c /private/tmp/arr-pytest.ini --rootdir=/private/tmp/arr-release-candidate backend/tests/test_release_load.py`.

Result: **100/100 authenticated `GET /orders` requests succeeded**, with 8 worker threads, **0 errors**, **406.40 requests/s**, p50 **19.19 ms**, p95 **23.45 ms**. Every response excluded the other customer's order. This is a bounded in-process API/TestClient load profile against local PostgreSQL, not a public-ingress or concurrent live-model benchmark.

### Expanded free-only planner reliability

Command: `/private/tmp/arr-release-venv/bin/python backend/scripts/benchmark_agent_routes.py --route auto:arr-planning-free --runs 1 --timeout 20 --max-tokens 160`.

Thirteen fixed request shapes yielded **6/13 valid JSON**, **5/13 valid tool plans**, **5/13 exact plans**, **3/13 timeouts (23.1%)**, and **4 provider errors (30.8%)**. p50 was **6,322 ms**, p95 **20,002 ms**, mean **10,438 ms**. Six responses reported token usage (mean 181 tokens); the sole reasoning-usage report was 160 tokens on a truncated Nemotron response. Five successful requests routed to Gemini Flash Lite and one to free Nemotron; seven provider failures had no routed model metadata.

The earlier 514 ms four-case sample routed to Groq GPT-OSS; the later 10,901 ms four-case sample routed entirely to Gemini Flash Lite. The expanded sample shows the chain now varies between Gemini and Nemotron, with timeouts/provider errors. This supports route variability and provider instability as contributors to the latency increase; the gateway did not expose enough per-provider timing to isolate a root cause. The chain remains unchanged, no paid route was intentionally selected and no credit was purchased. Billing tier for named-profile calls remains unverified, and AI reliability is **BLOCKED** for production readiness at this measured reliability.

### Git, Docker, and Neon status

- The release candidate has **60 paths, +4,296/-182, zero deleted paths**; diff/whitespace checks pass, secret/artifact scan reports zero forbidden paths or high-confidence secret matches, and the candidate Git index is empty. No commit, push, PR, merge, or remote ref change occurred. Publication requires user approval.
- Historical 8 December result, superseded by the 9 December section below: Docker daemon was unavailable, no images or stack were verified, and digests had not yet been pinned.
- After the user completed `neon login`, `neon branches list --project-id delicate-resonance-02170626 --output json` confirmed production branch `br-empty-rain-bi5s1jsr` was ready. Created disposable child `arr-release-migration-check-20261209` (`br-winter-boat-bie2u0hn`) from production, expiring `2026-12-11T00:00:00Z`.
- On that child only, preflight confirmed starting revision `0003` and a direct endpoint. `alembic upgrade head` completed twice. Read-only catalog checks reported revision `0007`; RLS and FORCE RLS on `arr.agent_tasks` and `arr.agent_trace_events`; owner policies; enabled immutable-trace trigger; composite owner FK; and `arr_runtime` trace grants `SELECT=true`, `INSERT=true`, `UPDATE=false`, `DELETE=false`, `TRUNCATE=false`.
- The child acceptance run covered PostgreSQL, stateful agent, live agent and browser acceptance files with actual FreeLLMAPI settings injected privately and simulated settlement only. Result: **25 passed, 1 failed, 3 warnings in 659.62s**. `test_stale_runner_is_fenced_after_same_key_recovery` failed because its 10-second synchronization event elapsed before the recovered request returned; the deliberately paused old runner then raised `AssertionError`. This child acceptance run is not clean, and the failure has not been shown to be an application race or a harmless flake. A targeted retry could not start because the Neon CLI request failed. The separate local isolated full regression passed **52 tests, 1 skipped, 3 warnings in 51.35s**.
- A subsequent read-only `neon projects get` request timed out with “Could not reach the Neon API.” The child migration is verified, but PITR window, restore-point usability and restore-operator permissions remain unverified. No production write, restore, or migration was performed; production remains at `0003`.


## Final release-candidate verification — 9 December 2026

This evidence was executed on `/private/tmp/arr-release-candidate`, branch `release/production-readiness-2026-12`, based on remote `main` `1467287e60535c0f3deaea4e843093c33e3b69ad`. The Docker test stack used a disposable Postgres container and synthetic `docker-qa` order/payment only. It had no connection to Neon or the live FreeLLMAPI service; the provider endpoint was intentionally unreachable to verify disclosed deterministic fallback. No real payment was attempted.

### Build, static and regression checks

- `/private/tmp/arr-release-venv/bin/ruff check backend`, `/private/tmp/arr-release-venv/bin/python -m compileall -q backend`, and `git diff --check` passed.
- `npm run typecheck` and `npm run build` passed in `frontend/`; Next.js 16.5.1 completed compile, TypeScript, static page generation and production build.
- Clean non-opt-in isolated PostgreSQL regression: **50 passed, 4 skipped, 3 warnings in 11.18s**. The final command with live opt-ins unset passed **10 passed, 45 skipped, 1 warning in 0.09s**; the skips are live/opt-in groups. An accidental run with opt-in flags inherited and no private model settings failed at live-test setup (1 failed, 1 error); it is recorded as a setup failure, not a pass. Earlier actual-model full suite evidence remains above.
- Independent recovery reviewer confirmed both stale-task race orderings: recovery-first fences the old runner with 409 and trace seq 6–9; finish-first replays the exact original result with no new planner calls or trace. The local full tests passed after the row-lock fix. A missing direct `_finish`-after-reclaim unit scenario remains a test coverage limitation; generation/status guards remain present.

### Container and browser evidence

- `docker build --pull --tag arr-release-api:local --file backend/Dockerfile .` and `docker build --pull --tag arr-release-frontend:local --file frontend/Dockerfile frontend` succeeded. Local image IDs: API `sha256:7fb6be49dad1a97d0e2c38ea252d8a8b0112735cf86350b3db1fd55056e9ccac`; frontend `sha256:4a8eb170bdaf3c8e509fbf92be7015ea4f8753f32404de94633d143aad869c14`. Nginx ran from pinned digest `sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae`; Python, Node and disposable Postgres digests are pinned in Dockerfiles/Compose.
- `nginx -t` reported syntax OK and test successful. `docker compose config --quiet` passed. Compose health check showed disposable DB, API, and frontend healthy; proxy and refund worker running. Independent reviewer confirmed loopback requests through `127.0.0.1:18080` returned `200` for `/`, `/api/live`, and `/api/health`. Only Nginx exposed ports, bound to `127.0.0.1:8080` and test-only `127.0.0.1:18080`; API `8000`, frontend `3000`, and Postgres `5432` stayed on the private Compose network.
- Ingress checks returned `413` for a request larger than 1 MiB; login throttling returned `429` on 14 of 20 rapid attempts, while the portal and health checks returned `200`.
- Chrome completed the synthetic customer-to-refund workflow: customer login/order lookup; visible provider-unavailable notice and deterministic bounded response; customer return submission; approver decision; finance queue; simulator settlement; customer refresh showing Refunded/Succeeded/BRL 100.00. Direct SQL after settlement and service restart returned `1|1|100.00` (receipt count, succeeded refund count, receipt total). Worker logs reported one success before restart and no duplicate success after restart.
- API/frontend/proxy/refund-worker restart succeeded. After restart, Compose showed DB/API/frontend healthy and proxy/worker running; receipt count remained exactly one. The disposable stack was then stopped and its synthetic volume removed.

### Expanded free-only planner reliability

Independent live benchmark covered 52 distinct cases in separate cohorts. Named `auto:arr-planning-free` produced 23 completed cases: **15/23 exact plans (65.2%)**, 21/23 structurally valid, six structurally valid but wrong sequences, two truncations, no recorded terminal timeouts/errors among completions, 16/23 model failovers, p50 **2,089ms**, p95 **4,043ms**. Routing included five Groq, sixteen Gemini Flash Lite and two Nemotron completions. The upstream Google billing tier was not independently verified, so this cohort cannot establish a strictly zero-cost route.

Explicit zero-price `openrouter:nvidia/nemotron-3.5-lightning:free` produced 29 completed cases: **0/29 exact valid plans**, 25 HTTP errors (23 structured-output HTTP 502s, one 502 after upstream 503, one cooldown 429), and four truncations. No client timeouts were observed; no recorded fallback among 28 route telemetry rows. p50/p95 latency **1,452/2,172ms**. Provider metadata marks input/output cost zero and structured `response_format` unsupported. The provider daily cap was near exhaustion; further calls were stopped. Thus the planner accuracy objective is **BLOCKED** despite successful earlier live acceptance. No credit was purchased. A Groq-only repeat was rejected by automatic approval review because available plan/rate-limit evidence did not prove that the key could not incur charges; it was not retried or bypassed.

The previous 13-case and four-case measurements above remain useful historical samples but are superseded as the latest benchmark by this 52-case result. Provider timing is insufficient to isolate the 514ms-to-10,901ms latency increase to a single cause. Do not enable the remote planner for production until a verified zero-cost route meets the acceptance target.

### Neon, Git and unresolved gates

- Disposable Neon child `arr-release-migration-check-20261209` upgraded 0003→0007 twice and read-only catalog checks verified RLS/FORCE RLS, owner policies, immutable trace trigger, owner FK and runtime grants. The Neon child acceptance attempt was **25 passed, 1 failed in 659.62s** on the 10-second recovery synchronization test. The local recovery audit later found and fixed a genuine stale-task race, but Neon retry stopped before SQL because child endpoint DNS failed. Do not describe Neon acceptance as clean.
- Neon CLI metadata read timed out; backup/PITR window, restore point and restore permissions remain unverified. Production remains revision `0003`; no production migration or restore was done.
- Git candidate remains uncommitted and unpublished; no remote refs changed. Final scan found **60 paths** (29 modified, 31 new), **4,500 additions / 182 removals**, zero deleted paths, zero forbidden artifacts or high-confidence credential tokens, and an empty index. GitHub Actions has not run. Commit/push/PR require the user's explicit approval.
- Public release remains blocked by planner reliability, Neon restore/migration evidence, TLS/trusted proxy configuration, production database login grant verification, secure private LLM connectivity, and GitHub CI execution. Payment processing remains simulated only.


## Product experience and telemetry correction — 10 December 2026

Historical checkpoint before FreeLLMAPI endpoint recovery and the final hydrated browser run. Its initial browser-pending statements are superseded by the later [final customer workflow and walkthrough](#final-customer-workflow-and-walkthrough--10-december-2026) section.

Work was performed in `/Users/ayushanand/Desktop/code/ARR/release-candidate` on `release/production-readiness-2026-12`. All database tests used disposable local PostgreSQL on `127.0.0.1:55474/arr_ux_qa2`; no Neon branch or real payment path was used.

### Backend and migration verification

- Fresh database migration 0001→0008 and focused customer task run:
  `PYTHONPATH="$PWD" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_ux_qa2 /private/tmp/arr-release-venv/bin/python -m pytest -q -c pyproject.toml --rootdir="$PWD" backend/tests/test_agent_acceptance.py::test_multistep_task_is_grounded_persisted_and_read_only`
  Result: **1 passed in 0.48s**. The test applies Alembic `head` twice through the session fixture and verifies the actual authorized tool trace, deterministic policy result, Olist-backed refund breakdown, no financial writes, and task persistence.
- Agent and PostgreSQL suites after adding conversation continuation, task confirmation binding, staff telemetry projection, and initialization-failure trace sequencing:
  `PYTHONPATH="$PWD" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_ux_qa2 /private/tmp/arr-release-venv/bin/python -m pytest -q -c pyproject.toml --rootdir="$PWD" backend/tests/test_agent_acceptance.py backend/tests/test_postgresql_acceptance.py`
  Result: **28 passed, 3 warnings in 5.33s**. Migration test confirms RLS and FORCE RLS settings. The telemetry acceptance proves customer access is denied, staff receives same-tenant prompt-free counts/traces, cross-tenant counts remain zero, and runtime staff cannot read another actor's raw task rows.
- Full non-browser suite:
  `PYTHONPATH="$PWD" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_ux_qa2 /private/tmp/arr-release-venv/bin/python -m pytest -q -c pyproject.toml --rootdir="$PWD" --ignore=backend/tests/test_browser_acceptance.py`
  Result: **54 passed, 2 skipped, 3 warnings in 7.51s**. The two skips are opt-in actual-model tests. This suite includes the database, return policy, Olist import, refund simulator/concurrency, load, agent, and service acceptance tests; it explicitly excludes browser acceptance.
- Static checks:
  `/private/tmp/arr-release-venv/bin/ruff check backend && /private/tmp/arr-release-venv/bin/python -m compileall -q backend`
  Result: Ruff “All checks passed!” and Python compilation exited 0.
- The frontend owner previously executed `npm --prefix frontend run typecheck && npm --prefix frontend run build` on this same change set and reported both passed on Next.js 16.5.1. A later repeat was blocked when File Provider evicted `frontend/next.config.ts` and `frontend/app/layout.tsx`; those files reported `dataless`, `isDownloaded=0`, and `isDownloading=1` while the browser staging copy hung. Treat the earlier build as executed but do not treat current frontend hydration as verified.

### Browser and evaluation status

- Independent QA updated `backend/tests/test_browser_acceptance.py` to test the actual agent workspace and scenarios A–G, including clarification, foreign-order denial, prompt injection, visible fallback, customer submission, approval, simulator idempotent replay, one receipt, and refresh plus reauthentication to persisted task/refund state.
- Attempted `PYTHONPATH="$PWD" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ARR_BROWSER_E2E=1 TEST_DATABASE_URL=postgresql://qa_migrator@127.0.0.1:55474/arr_ux_qa2 /private/tmp/arr-release-venv/bin/python -m pytest -vv -s -c pyproject.toml --rootdir="$PWD" backend/tests/test_browser_acceptance.py -k agent-deterministic-fallback`. The test was interrupted after the source staging operation stalled on macOS `dataless` frontend files; no browser acceptance assertions passed. Independent QA's previous attempt also stalled before producing a pass. Scenarios A–G are therefore **not verified in the updated browser**.
- The ARR-Eval framework, ground truth, and historical scores were not modified. No new benchmark/evaluation run or walkthrough recording is claimed. The new 2–3 minute walkthrough and updated screenshots remain pending the browser pass.
- Independent security review rechecked the revised migration and sequence logic. It found no remaining high/medium blocker in reviewed areas; it noted that customer conversation messages have no retention/redaction period.
- Earlier full test-suite attempt produced setup errors while `alembic.ini` was unreadable during File Provider eviction. After the file became readable, the full non-browser rerun above passed. This was recorded as an environment I/O failure, not a test pass.

### Live model status during this checkpoint

- The FreeLLMAPI process-only configuration runner loaded `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, and `LLM_AGENT_MODEL` from `/Users/ayushanand/Desktop/code/ARR/.env` without printing or copying values. Metadata checks showed provider `freellmapi`, a present key, and the approved `auto:arr-planning-free` chain.
- Direct authenticated `/v1/models` request to the configured loopback endpoint failed with `httpx.ConnectError: [Errno 61] Connection refused`. Because the catalog request failed, a direct `/v1/chat/completions` inference request was not reached.
- The opt-in `test_live_model_executes_bounded_workflow_and_resists_injection` then ran against the disposable local DB with those same process-only settings. It **failed** at the first task because the stored planner metrics showed `execution_source=deterministic_fallback`, `fallback_reason=planner_unavailable`, `latency_ms=15`, and no model, HTTP status, route, or token usage. The test correctly rejected fallback as live inference. No real financial write occurred.
- Result: actual multi-step FreeLLMAPI inference and browser acceptance remain **unverified** in this session. No paid provider, model, or Neon AI Gateway credit was used.

### FreeLLMAPI endpoint recovery and planner verification — 10 December 2026

This section supersedes the endpoint-refused result above for the current run. The configured private `.env` now points to the running local FreeLLMAPI process at `127.0.0.1:31415`; the API key was read only into process memory and never printed. The live provider and disposable PostgreSQL were reached from an approved local-network test process.

- Authenticated `GET /v1/models`: **HTTP 200 in 125 ms**. The catalog included `auto:arr-planning-free`.
- Structured planner `POST /v1/chat/completions`: **HTTP 200 in 550 ms**. Response model `openai/gpt-oss-20b`, routed via `groq/openai/gpt-oss-20b`, `finish_reason=stop`; JSON parsed successfully to the exact four-tool sequence `lookup_order`, `retrieve_policy`, `evaluate_eligibility`, `draft_return`. Usage was 219 prompt, 101 completion (74 reasoning), 320 total tokens. This records observed routing; provider billing tier is not independently verified.
- Initial live acceptance exposed that `public_planner_metrics` omitted the safe `finish_reason` enum. Added an allowlisted projection for `stop`, `length`, `content_filter`, and `tool_calls`, plus a test proving arbitrary provider metadata remains excluded. A hallucination assertion was also narrowed to inspect agent result and successful lookup traces, because persisted task responses intentionally preserve the customer's own submitted message.
- Live test command: a process-only runner loaded the five `LLM_*` settings from the private `.env`, enabled `ARR_LIVE_AGENT_ACCEPTANCE=1`, set `TEST_DATABASE_URL` to the disposable local PostgreSQL instance, then ran `/private/tmp/arr-release-venv/bin/python -m pytest -q -c pyproject.toml --rootdir="$PWD" backend/tests/test_agent_acceptance.py::test_public_planner_metrics_exposes_only_safe_finish_reason backend/tests/test_live_agent_acceptance.py`. Result: **2 passed, 3 warnings in 3.57s**. It verified a real multistep return draft, ambiguity clarification, prompt injection resistance, foreign-order denial, hallucination prevention, persisted live-model metadata, and zero business/financial writes.
- Full non-browser regression used the same isolated database and process-only provider settings with `--ignore=backend/tests/test_browser_acceptance.py`. Result: **56 passed, 1 skipped, 3 warnings in 8.90s**. Browser acceptance is excluded and remains separately unverified in the hydrated workspace.
- Static checks after the change: Python `compileall` and `git diff --check` passed. Ruff was not available on `PATH` in this session.
- No Neon production change, real payment, credential output, or benchmark-history change was made. The updated browser A–G workflow and walkthrough remain blocked on prior frontend File Provider hydration issues.

### Recorded customer-to-simulated-refund walkthrough — 10 December 2026

- Installed the unchanged frontend lockfile in `/private/tmp/arr-demo-work/frontend` using `npm ci --cache /private/tmp/arr-npm-cache` (**32 packages added; 0 audit vulnerabilities**). With Node **24.22.3**, `ARR_API_ORIGIN=http://127.0.0.1:8000 NEXT_TELEMETRY_DISABLED=1 npm run build -- --webpack` passed on Next.js **16.5.1**, including compilation, TypeScript, page generation, and build traces. The repository dependency tree was not modified.
- Ran `/private/tmp/arr-release-venv/bin/python /private/tmp/record_arr_workflow.py` with private FreeLLMAPI settings loaded into process memory and disposable local PostgreSQL. The browser used a new synthetic tenant; no secrets were logged.
- The browser session covered customer clarification, damaged-item request, live four-tool planning, policy and eligibility evidence, customer confirmation, approval, finance telemetry, simulated refund queueing and settlement, customer reauthentication, persisted task recovery, and final refund status.
- Planner observation: `execution_source=live_llm`, model `openai/gpt-oss-20b`, route `groq/openai/gpt-oss-20b`, **678 ms**, **372 total tokens**. Persisted trace: `classify_intent`, `plan_tools`, `validate_plan`, `lookup_order`, `retrieve_policy`, `evaluate_eligibility`, `draft_return`.
- Simulator first run: **Succeeded: 1. Failed: 0.** Replay: **Succeeded: 0. Failed: 0.** Disposable PostgreSQL readback verified **1 return, 1 approval, 1 refund transaction, and exactly 1 matching simulated receipt**. Payment execution remained simulated.
- Recording: [Autonomous_Returns_Refunds_Workflow.webm](/Users/ayushanand/.codex/visualizations/2026/12/08/01a254e9-d57f-7211-a4b7-85a73755e172/Autonomous_Returns_Refunds_Workflow.webm), **81.24 seconds**, 1440×900 at 25 fps. Multiple points were visually checked for real customer, approval, finance, tool-trace, and succeeded-refund screens.
- This verifies the workflow shown in the recording. It does not replace the independent browser A–G pytest run, whose Next build timed out before navigation because the repository's installed dependency tree contains dataless files. The non-browser suite remains **56 passed, 1 skipped** as recorded above.

## Final customer workflow and walkthrough — 10 December 2026

All workflow, test, and database operations below used a disposable PostgreSQL 16 database on loopback (`arr_final_acceptance`), fresh synthetic QA tenant identities, and local API/frontend processes. No production Neon database, remote branch, or real payment processor was used.

### Regression and browser acceptance before capture

- Full non-browser regression command was executed through `/private/tmp/run_arr_final_acceptance.py` with suite `backend/tests`, excluding `backend/tests/test_browser_acceptance.py`; its isolated test settings targeted the disposable loopback PostgreSQL database and actual configured FreeLLMAPI acceptance. Result: **57 passed, 1 skipped, 3 warnings in 17.93s**. The associated load profile completed **100/100** requests, **342.16 req/s**, p50 **20.90 ms**, p95 **51.45 ms**.
- After the final customer-facing response-copy change, the primary agent reran the fallback and live browser acceptance cases in separate processes with the hydrated release workspace: fallback **1 passed, 1 deselected, 3 warnings in 124.01s**; actual live inference **1 passed, 1 deselected, 3 warnings in 28.16s**. Live browser assertion observed `openai/gpt-oss-20b`, routed via `groq/openai/gpt-oss-20b`, **406 ms**, **355 tokens**, valid JSON. The tests checked clarification, tenant/order authorization, visible fallback, approval and finance controls, refresh recovery, and one simulated receipt.
- Each browser run verified one matching simulated receipt and a simulator replay that produced no additional receipt. A combined pytest invocation was also attempted: its fallback case passed, then its live API fixture failed readiness while starting a second Uvicorn service (90-second timeout, empty startup log). Therefore the browser cases are recorded as separately passed; the combined-process browser run is an environment/fixture failure, not a pass.
- Frontend production build was executed twice in isolated local source copies using the hydrated, lockfile-installed `node_modules`: `npm run build`. Both Next.js **16.5.1** builds passed compilation, TypeScript, static page generation and build finalization. The `node_modules` copy is outside the repository and does not change package manifests or lockfiles.

### Fresh recorded workflow and independent readbacks

- The actual capture runner `/private/tmp/arr_record_final.py` applied Alembic head on the disposable database, seeded one synthetic tenant, started loopback-only live and provider-failure API/frontend pairs, and used Chromium Playwright video capture. It loaded FreeLLMAPI settings from the private local `.env` into process memory; no values or key were logged.
- Captured browser assertions: optional order context; natural-language latest-order lookup; multi-order clarification and customer choice; foreign order ID produces no exposed foreign result; live damaged-item draft; customer confirmation; customer approval and refund bypass each return **HTTP 403**; authorized human approval; deterministic **R$100.00 BRL** final refund; explicit deterministic fallback after a deliberately unavailable loopback provider; staff Control Center GET `/api/agent/telemetry` with persisted live and fallback task rows; queue and simulated settlement; reauthentication after browser refresh; persisted task/confirmation and succeeded refund restored.
- Actual live planner metadata from the recording task: `execution_source=live_llm`, model `openai/gpt-oss-20b`, route `groq/openai/gpt-oss-20b`, **606 ms**, **350 total tokens**. This describes observed inference/routing only; the upstream billing tier was not independently verified.
- Simulator output: first run **Succeeded: 1. Failed: 0.**; replay **Succeeded: 0. Failed: 0.** Direct PostgreSQL read verified refund status `succeeded`, amount equals settled amount, currency `BRL`, and exactly **one** tenant receipt. The customer-visible return page showed the same succeeded R$100.00 refund and audit milestones. No real payment executed.
- Separate read-only SQL verification after recording selected the newest `qa-final-video-*` tenant without application test assertions: **6 persisted tasks** (5 `live_llm`, 1 `deterministic_fallback`), **30 trace events** covering classify/plan/validate and authorized tools, **1 return**, **1 approval**, **1 succeeded refund**, and exactly **1 simulated receipt totaling BRL 100.00**. The submitted damaged-item task row independently read back as completed with `live_llm`, `openai/gpt-oss-20b`, **606 ms**, **350 tokens**, and four tool calls. The fallback task persisted as `deterministic_fallback`, with no model metadata.
- Final captioned video: [ARR_Final_Autonomous_Workflow_2026-12-10.webm](/Users/ayushanand/Desktop/ARR_Final_Autonomous_Workflow_2026-12-10.webm), **2:20.08**, 1920×1080, 25 fps. Playwright captured the entire tested workflow. The closing caption explicitly distinguishes the actual run from historical ARR-Eval results; the historical 500 scenarios/885 runs were not rerun and are not claimed as current verification.
- Visual spot-check of a frame at 1:55 showed the refunded return detail, succeeded simulated transaction, BRL amount, audit history, and explanatory exactly-once caption. FFmpeg parsed the WebM header and reported the expected duration, dimensions, frame rate and VP9 video stream. Its minimal Playwright build does not include the `null` muxer, so a full decode-to-null command was unavailable; the recording itself closed successfully and generated by Playwright.

### Scope and remaining limits

The walkthrough uses synthetic QA identities and a disposable local database, not production. The fallback scenario is an explicit local provider-unavailable configuration, not a claim of upstream provider outage. The video demonstrates simulated settlement only. No fresh ARR-Eval benchmark was executed, and the historical 500/885 metrics remain unverified by this checkpoint. The task history retention/redaction policy, provider upstream billing confirmation, Neon production migration, and production hosting remain separate release gates.
