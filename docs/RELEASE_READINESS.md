# Release readiness checkpoint

**Checkpoint:** 9 December 2026
**Status:** Local release candidate prepared; public deployment and production migration are blocked on the listed external prerequisites.
**Financial execution:** Simulated only.

## Phase 1 — Local environment

- [x] Node `v24.22.2` and npm `11.19.1` satisfy the frontend's Node `>=20.9` requirement.
- [x] Repaired npm cache use without changing the lockfile: `npm cache verify --cache /private/tmp/arr-npm-cache` reported verified content, and `npm ci --prefix frontend --cache /private/tmp/arr-npm-cache --offline --no-audit --no-fund` installed 32 packages from `frontend/package-lock.json`.
- [x] Added `backend/requirements.lock` from the exact Python 3.13 dependency versions used by the verified test environment, a smaller runtime lock for the API/worker image, and `scripts/bootstrap_local.sh`. The bootstrap script pins the installer to pip 26.3 and installs the lock into `/private/tmp/arr-release-venv` on hydrated local storage.
- [x] The bootstrapped venv reports Python 3.13.5, pip 26.3, and `pip check` reports no broken requirements. The previous cloud-backed `.venv` was left untouched because File Provider blocked moving it; use the printed `/private/tmp/arr-release-venv` path or rerun the bootstrap script.
- [x] The FastAPI process started on loopback. `GET /live` returned HTTP 200. A database-backed `GET /health` first exceeded a 15-second client timeout, then returned `{"status":"ok"}` with HTTP 200 on a 30-second retry against the configured Neon runtime database. The actual-model browser acceptance in the full regression also built and started a staged production Next.js portal.
- [x] Restored the local Next.js development server at `127.0.0.1:3000`; after Turbopack reported ready, the portal root returned HTTP 200 (10,559 bytes).

## Phase 2 — Git, CI, and artifact handling

- Local Git is an unborn `main`: no commits, no index, and no remote. All project paths are untracked, so **nothing is staged**. GitHub has its own `main` plus four feature branches. This workspace must not be pushed as though its `main` were based on that history.
- Existing ignore rules were checked: `.env`, `.neon`, `data/`, `frontend/node_modules`, `frontend/.next`, and `.venv` are ignored. `.env` and `.neon` have owner-only mode `0600`. No credential, dataset, dependency tree, or build output is staged.
- Added `.github/workflows/ci.yml` for locked Python checks, isolated PostgreSQL integration tests, Next.js typecheck/build, container builds, and Python/npm security audits. GitHub Actions are pinned to full verified release commit SHAs; checkout credentials are not persisted. This workflow is prepared locally and has **not** run on GitHub.
- Safe integration strategy: create a separate hydrated clone from the existing remote `main`; create a new release feature branch from that remote commit; compare and selectively port the local implementation and CI files; inspect the staged patch and scan it for secrets/data/generated output; then open a PR. Do not merge, force-push, publish, or replace remote refs without explicit approval. The current local worktree remains uncommitted and no remote was changed.

## Phase 3 — Production Neon database

- A strictly read-only direct-connection query with `default_transaction_read_only=on` returned `alembic_version=0003`. No migration or data write was issued.
- After the user completed `neon login`, the CLI confirmed production branch `br-empty-rain-bi5s1jsr` was ready and created disposable child `arr-release-migration-check-20261209` (`br-winter-boat-bie2u0hn`, expires 2026-12-11 00:00 UTC). On this child, Alembic upgrade to 0007 succeeded twice and read-only catalog checks verified RLS/FORCE RLS, owner policies, append-only traces, owner FK and restricted runtime grants. The child acceptance subset ran 25 passed and 1 failed in 659.62s; the failure was the 10-second recovery synchronization timeout in `test_stale_runner_is_fenced_after_same_key_recovery`. A read-only project metadata query then timed out; see exact evidence in `TEST_EVIDENCE.md`.
- Backup/PITR retention, usable restore point, restore permissions, and recovery owner are **not verified**. Do not run production migrations until these are confirmed and a clean full acceptance run passes on a fresh child after the recovery fix.
- Exact production execution, after those prerequisites and explicit approval: pause writes; verify target branch identity and current revision `0003`; create and validate the pre-change restore point; then run `alembic upgrade head` once using the private **direct** production URL (never a pooler). Read back `0007`, verify forced RLS, policies, trace immutability, owner FK and grants, run the migration acceptance set, then resume services. On failure, stop and restore the validated pre-change state; do not downgrade. See [the migration procedure](NEON_MIGRATION_PLAN.md).
- Production remains at `0003`; **no production migration was applied**.

## Phase 4 — Deployment architecture

- Added a Python runtime image shared by FastAPI and the simulator, a separate Node/Next.js production image, and `compose.yaml`. The refund worker is opt-in under the `worker` profile and uses a separate restricted worker database URL. The API container receives only its runtime database URL and explicitly needed runtime settings; direct migration credentials, Kaggle credentials, and dataset files are excluded. Compose requires a separate `ARR_DEPLOY_LLM_BASE_URL` so the workstation's `127.0.0.1` model URL cannot be silently used from inside a container.
- Added health checks for database-ready API and frontend root. Nginx sets a 1 MiB request-body limit, returns 429 under configured login (5 requests/minute, burst 5), agent/assistant (10 requests/minute, burst 10), and general API limits, and only publishes loopback HTTP by default. Python, Node, Nginx, and disposable Postgres images are pinned by digest.
- The earlier Docker socket and macOS startup failures below are historical and superseded by the 9 December verification: both application images built, `nginx -t` passed, and an isolated Compose stack started and recovered after restart. Current runtime evidence is appended below. Production still requires TLS termination at a trusted ingress and the exact trusted ingress CIDR in `deploy/trusted-proxies.conf`; per-client rate limits cannot be relied on behind a shared proxy until this is configured.
- The workstation FreeLLMAPI URL is loopback-only and cannot be used from a remote host or container as configured. FreeLLMAPI describes itself as local-first/single-user; do not expose its port publicly or route customer prompts through an unauthenticated tunnel. Render Free web services cannot receive private-network traffic, and free Hugging Face Spaces sleep when idle, so neither meets the always-reachable private-gateway requirement ([Render free-tier limits](https://render.com/docs/free), [Spaces hardware/sleep behavior](https://huggingface.co/docs/hub/spaces-overview), [FreeLLMAPI project](https://github.com/valorisa/FreeLLMAPI)). A viable no-purchase route is to keep the gateway on a machine already controlled by the operator and connect only over a private authenticated network; otherwise keep hosted AI disabled until a privately reachable free-only endpoint is available. No paid route was intentionally selected and no credits were purchased; billing tier for the named planner profile remains unverified.

## Phase 5 — Executed verification

- Full isolated regression with live agent, live model, and browser flags enabled: **51 passed, 1 skipped, 3 warnings in 54.55s**. `TEST_DATABASE_URL` targeted the isolated local PostgreSQL database at `127.0.0.1:55474`; the test fixture rejected app/production DB aliasing.
- The live browser scenario ran actual FreeLLMAPI inference on `auto:arr-planning-free` through customer request, authorized multi-step order/policy/eligibility/draft tools, customer submission, human approval, refund queueing, simulated settlement, and refreshed customer status. The flow asserts exactly one matching succeeded BRL 100.00 receipt.
- Additional concurrency checks: **3 passed in 0.66s**, covering six concurrent replay requests, two distinct returns against one paid-balance ceiling, and four simultaneous simulator workers yielding exactly one settlement.
- Four-case live free-chain benchmark: **4/4 valid JSON, 4/4 valid plans, 4/4 exact plans, 0 timeouts**. It routed all cases to `google/gemini-3.5-flash-lite`; mean latency was **10,901 ms**, median **11,373 ms**, mean total usage **155 tokens**. This is a small sample; routed model and latency varied materially from the earlier checkpoint. The selected chain was not changed.
- `npm audit --prefix frontend --offline --audit-level=high`: **0 vulnerabilities**. Python advisory scan of the installed locked environment: **no known vulnerabilities** after replacing vulnerable installer pip 25.1.1 with pip 26.3. Locked application dependency versions were unchanged.
- Remaining test warnings: Starlette's `TestClient` deprecation with httpx and Alembic's legacy `path_separator` configuration warning. A direct workspace `npm run typecheck` stalled against cloud-backed files; the staged production build used in browser acceptance completed TypeScript checks successfully.

## Stop conditions

- **Do not publish** the local uncommitted workspace. It has no remote ancestry; prepare a feature branch from the GitHub history first.
- **Do not migrate production** until the fresh disposable branch, verified restore point/PITR and recovery owner are evidenced, then request explicit production approval.
- **Do not expose ingress** until TLS and trusted-proxy CIDRs are configured. The current Compose bind is local-only.
- **Do not enable remote FreeLLMAPI** until the gateway is reachable over a private authenticated path and the actual free-only chain/quotas are confirmed for the deployment environment.

Evidence and status are also maintained in [implementation status](IMPLEMENTATION_STATUS.md) and [test evidence](TEST_EVIDENCE.md).


## Release blocker follow-up — 8 December 2026 (historical; superseded below)

A separate hydrated clone now exists at `/private/tmp/arr-release-candidate` on `release/production-readiness-2026-12`, based on the existing remote `main` commit `1467287e60535c0f3deaea4e843093c33e3b69ad`. Its final 60-path diff has 4,509 additions and 182 removed lines, with zero deleted paths; the index is empty and the candidate has not been committed or published. The final path scan found no forbidden artifacts or high-confidence credential tokens. The public remote remains unchanged.

The hydrated clone passed a fresh lockfile `npm ci`, Ruff, Python compilation, frontend typecheck and Next.js production build. The final isolated regression passed **52 tests, 1 skipped, 3 warnings in 51.35s**. A separate 100-request authenticated `GET /orders` load profile at 8 workers returned 100 successes, 0 errors, **406.40 req/s**, p50 **19.19 ms**, p95 **23.45 ms**.

A larger live run against the configured `auto:arr-planning-free` profile covered 13 fixed request shapes: **5/13 exact plans**, **3 timeouts**, **4 provider errors**, p50 **6,322 ms**, p95 **20,002 ms**. Routing varied between Gemini Flash Lite and Nemotron. Compared with earlier observations of Groq GPT-OSS at 514 ms and Gemini Flash Lite at 10,901 ms, routing variability and provider instability contribute to the change; per-provider queue timing is unavailable, so root cause is not fully isolated. The selected profile remains unchanged; billing tier for every named route is not independently verified. No credits were purchased.

At this 8 December checkpoint, Docker Desktop's engine VM had not booted after its Dec 3 shutdown; CLI/status/socket checks timed out. This was superseded by the 9 December digest-pinned build and isolated runtime verification below.

Latest checkpoint: the user completed `neon login`; a fresh disposable child migration reached 0007 twice and catalog checks passed. The child application acceptance result was 25 passed, 1 failed due to the bounded stale-runner recovery test synchronization timeout. A later read-only Neon project metadata query timed out, leaving PITR and restore permissions unverified. Production remains at revision 0003 and was not mutated.


## Follow-up after Neon sign-in — 9 December 2026 (pre-Docker final checks)

The fresh child migration is verified, but release readiness remains blocked: (1) one Neon child acceptance case failed because the recovered task did not return within the test’s 10-second synchronization window; (2) a targeted retry could not start after a Neon CLI request error; (3) read-only project metadata timed out, so PITR/restore readiness cannot be confirmed. Production remains at `0003`, and no restore/migration or payment execution was performed. Docker verification below later succeeded on an isolated synthetic stack; publication remains pending approval.

## Final local release verification — 9 December 2026

- After the stale-runner race fix and explicit planner fallback disclosure, local PostgreSQL regression passed **50 passed, 4 skipped, 3 warnings in 11.18s**. The separate release-gate command with live-only opt-ins unset passed **10 passed, 45 skipped, 1 warning in 0.09s**; live AI tests were not rerun in that command. The earlier full live suite is recorded above. A subsequent accidental invocation with opt-in flags inherited but no private model settings failed setup (1 failed, 1 error); this is an environment/configuration failure, not a passing test, and is not counted as regression evidence.
- Current frontend `npm run typecheck` passed; `npm run build` passed with Next.js 16.5.1, including TypeScript and static page generation. Ruff, Python compileall, and `git diff --check` passed with the candidate interpreter.
- Digest-pinned API and frontend Docker builds succeeded. `nginx -t` reported syntax OK and test successful. The isolated Compose test stack used disposable Postgres 18, synthetic order/payment records, test-only credentials, and an unreachable provider endpoint; no real provider call or financial action occurred. API and frontend health checks passed. Only the loopback Nginx proxy published ports (`127.0.0.1:8080` and test port `127.0.0.1:18080`); API, frontend, and database ports remained private.
- The actual Chrome workflow completed local customer login, order lookup, planner-unavailable disclosure with deterministic bounded workflow, return submission, approver approval, finance queueing, simulated worker settlement, and customer status refresh (`Refunded`, `Succeeded`, BRL 100.00). A direct DB query found exactly **one** succeeded simulated receipt for the synthetic return. Body limit check returned **413** for a payload above 1 MiB; login request burst returned **429** (14 of 20 requests), with ordinary portal and health requests returning **200**.
- API, frontend, proxy, and refund-worker services were restarted. Compose then showed DB/API/frontend healthy and proxy/worker running; the worker reported one success before restart and zero duplicate successes afterward. The restart preserved the single receipt.
- Final source scan found 60 candidate paths, 4,509 added lines, 182 removed lines, zero deleted paths, zero forbidden artifacts, and zero high-confidence credential tokens. Candidate branch is still uncommitted/unpublished; production Neon and remote branches were not changed.

## Final blockers

The free planner reliability target is **not met**: the expanded 52-case report records 23 named-profile completions (15 exact; billing tier not independently verified) and 29 explicit zero-price route completions (0 exact structured plans, 25 HTTP errors, 4 truncations). The exact $0 provider does not support the requested structured response mode. Further tests were stopped at the provider daily cap and billing uncertainty; an automatic approval review rejected a Groq-only repeat due inability to establish the key could not incur charges. No credits were bought.

Production migration remains blocked: fresh child migration to 0007 and catalog checks passed, but its acceptance run was 25 passed and 1 failed on the 10-second stale-runner test synchronization; local tests later reproduced/fixed a separate genuine race and passed, but no clean Neon rerun was possible after DNS failure. Neon control-plane metadata timed out, so PITR, restore point usability and restore permissions are unverified. Production is still `0003` and was not mutated. Public hosting is also blocked by absent TLS/trusted-proxy deployment and lack of secure private FreeLLMAPI connectivity. GitHub CI was not run, and commit/push/PR remain pending explicit user approval.
