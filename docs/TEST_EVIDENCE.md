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

| Test group | Count | Observed behavior |
| --- | ---: | --- |
| Return policy units | 5 | Eligible and expired cases, optional freight calculation, amount above review threshold, invalid purchase/request chronology |
| HTTP API and PostgreSQL | 10 | Health succeeds against migrated PostgreSQL. Auth and current tenant role gating, customer order ownership, tenant RLS read and write rejection, audit immutability, exact partial BRL amount, repeat approval and refund requests, approval input rejection, order-level paid ceiling, concurrent queueing and full queue transaction rollback pass. |
| Olist importer | 3 | A wrong SHA-256 writes no rows. The CSV fixture retains UTF-8 and leading ZIP zeroes and imports twice without duplicates. An orphan payment rejects and rolls back the entire import. |
| Refund worker | 4 | Concurrent workers record exactly one same-tenant receipt for a queued refund. A transient simulated failure can recover, the third failed attempt terminates without a receipt, and an error after inserting a simulated receipt rolls back all settlement state. |
| Support assistant | 9 | Fallback order and policy responses use server data. A customer cannot access another customer's or tenant's order. Drafts require confirmation and leave return rows unchanged. Ambiguous, negated or unknown items escalate. Unauthorized model outputs and connection errors fall back. Captured model input contains filtered vocabulary and omits raw identifiers and commands. |
| Browser acceptance | 1 | Chrome used the real Next.js proxy, Uvicorn and PostgreSQL. A mobile customer looked up an owned order, queried the policy, and submitted a damaged-item return. A separate approver approved it, a finance user queued it, and the simulator CLI settled it once. The customer saw `Succeeded`, finance saw the audit event, and PostgreSQL showed one BRL 100.00 receipt matching the ledger. |

The same-target test database guard was exercised separately using `TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55472/arr_qa`, `DATABASE_DIRECT_URL=postgresql://other@localhost:55472/arr_qa` and `.venv/bin/pytest -q backend/tests/test_postgresql_acceptance.py -k repeatable_migration`. Setup rejected the aliased application database before applying migrations.

## Real Olist through Uvicorn

Started `.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` from the root with `DATABASE_URL` read from `.env`. A loopback HTTP check observed 200 from both `/live` and `/health`. An ephemeral viewer signed in, listed orders, and loaded an actual Olist order detail containing its customer, items and payments with HTTP 200. The order response had `Cache-Control: no-store`. The temporary viewer was removed after the check.

The AI reviewer also exercised the assistant's provider adapter against an ephemeral local HTTP gateway, inspecting the OpenAI-compatible request and redacted support vocabulary and confirming fallback for rate limiting, oversized output and timeouts.

## External dependencies

The suite used an isolated PostgreSQL database populated with controlled tests. The [dataset verification report](DATASET_REPORT.md) records the independent import, replay and integrity checks for the official Olist data on local PostgreSQL. Neon connectivity and the user-token Kaggle download still require credentials in the local environment. Hosted model verification requires an approved model configuration. The automated suite exercised deterministic fallback and mocked transport outcomes, and the AI reviewer separately ran loopback HTTP provider tests. The refund worker used the local simulator throughout.
