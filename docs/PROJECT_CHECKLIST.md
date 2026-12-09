# Autonomous Returns & Refunds Agent — Project Checklist

**Checkpoint:** 8 December 2026
**Overall status:** Autonomous orchestration verified on the local isolated test stack. Production Neon migrations remain unapplied pending explicit approval.

Release engineering and production-readiness work is tracked separately in [RELEASE_READINESS.md](RELEASE_READINESS.md).

## Completed and verified

- [x] FastAPI backend and PostgreSQL runtime are installed and implemented.
- [x] Neon production database connectivity, database-backed health checks, and real Olist order lookup were exercised.
- [x] Official Olist data was checksum-validated, normalized, imported, re-imported idempotently, and checked for orphaned references in the verified local workflow.
- [x] Deterministic orders, returns, refund calculations, approvals, audit log, outbox, and simulated payment settlement are implemented and covered by database acceptance tests.
- [x] Tenant isolation, role checks, customer ownership checks, forced RLS, and append-only agent traces are implemented and tested.
- [x] Persistent agent tasks, recovery fencing, bounded retries, idempotency, and a typed five-tool registry are implemented.
- [x] The planner has no direct database, approval, refund, or payment tools. Deterministic policy and human confirmation remain required.
- [x] FreeLLMAPI was verified with real model inference. A separate free-only `auto:arr-planning-free` route is configured in the local gateway and selected by the private `LLM_AGENT_MODEL` setting.
- [x] Live multi-step API acceptance passed using actual inference: authorized return drafting, ambiguity clarification, prompt injection, unauthorized order access, hallucinated order prevention, and no financial writes.
- [x] Historical four-case route smoke benchmark: `auto:default` and `auto:arr-planning-free` each returned 4/4 exact valid plans with zero timeouts. Later expanded reliability tests are documented below and supersede this as the release signal.
- [x] Alembic migrations 0004–0007 were applied and catalog-checked on a disposable Neon child branch. Production remained at revision 0003.
- [x] Read-only Git/CI inspection was completed. No branch or remote was modified.
- [x] Ruff, Python compilation, and `git diff --check` passed.
- [x] No paid model was intentionally selected and no Neon AI Gateway credits were purchased; the named profile billing tier was not independently verified. Payment execution remains simulated.

## Remaining work / blocked

- [x] **Run the full browser-to-simulated-refund workflow through `POST /agent/tasks`.** Production portal was freshly built in an isolated staging directory and the live FreeLLMAPI browser test passed. Customer policy and order requests, four-tool return draft, confirmation, submission, approval, refund queueing, simulator settlement, and customer status refresh all succeeded.
- [x] **Get a green full regression run.** Fresh suite passed **51 tests with 1 skip** in **54.55 seconds**, including deterministic and live-model browser workflows.
- [x] **Re-run frontend build and verify portal startup.** Fresh staged Next 16.5.1 production build completed TypeScript and static page generation; the production server was healthy during browser acceptance. An earlier direct production smoke returned HTTP 200.
- [x] **Independently confirm simulated receipt count.** A separate read-only query of the isolated database found **2/2** latest completed browser returns with exactly one succeeded BRL 100.00 receipt each. QA independently reviewed the return-scoped assertion.
- [x] **Prepare a safe Neon migration plan.** [NEON_MIGRATION_PLAN.md](NEON_MIGRATION_PLAN.md) documents preflight, branch dry run, production checks, and restore path for migrations 0004–0007. Production remains at 0003 and was not changed.
- [ ] **Verify authenticated Kaggle API-token download.** `KAGGLE_API_TOKEN` is not configured; the existing import used the already verified archive.
- [ ] **Configure and verify a public hosted portal/API deployment** before calling the MVP release complete.
- [ ] **Apply Neon production migrations 0004–0007.** Requires explicit approval; use the prepared migration plan and verified restore point. No production change has been performed.

## Local environment note

- `npm ci --prefix frontend --cache /private/tmp/arr-npm-cache --no-audit --no-fund` restored the exact frontend lockfile tree. The previous shared npm cache contains root-owned entries, and the workspace `.venv` still has cloud-evicted (`dataless`) package files. The APFS filesystem check passed. Regression ran in a clean temporary venv under `/private/tmp`; keep future test environments on local, hydrated storage or recreate `.venv` there.

## Latest executed evidence

- Live browser acceptance: `1 passed, 1 deselected` in `22.70s` using actual FreeLLMAPI inference.
- Full regression: `51 passed, 1 skipped` in `54.55s`.
- Three representative concurrency tests: `3 passed` in `0.66s`.
- Latest expanded benchmark: 52 cases across separate routes. Named profile produced 15/23 exact (billing tier unverified); explicit $0 Nemotron route produced 0/29 exact valid plans, 25 HTTP errors and 4 truncations. Production planner reliability is blocked; details in [TEST_EVIDENCE.md](TEST_EVIDENCE.md#expanded-free-only-planner-reliability).
- FastAPI `/live` and `/health` and Next.js portal root each returned HTTP 200; the first 15-second Neon health request timed out and the 30-second retry succeeded.
- Live agent API acceptance: `1 passed` in `3.42s` using actual FreeLLMAPI inference.
- Latest static checks: Ruff, Python compilation, `git diff --check`, frontend typecheck and production build passed; npm audit reported zero vulnerabilities.
- Benchmark and Neon migration details: [TEST_EVIDENCE.md](TEST_EVIDENCE.md#bounded-autonomous-orchestration-checkpoint).
- Current milestone status: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md#bounded-autonomous-orchestration-checkpoint).

## Resume checklist

1. For production migration, follow [NEON_MIGRATION_PLAN.md](NEON_MIGRATION_PLAN.md) after explicit approval and record branch/revision evidence.
2. Restore a local hydrated Python environment for future workspace test commands; preserve the existing source and dependency lockfiles.
3. Configure the authenticated Kaggle token and public hosting only when those deployment steps are requested and credentials are available.

## Release readiness checklist

- [x] Pinned Python requirements and bootstrap script; npm install from the existing lockfile; local FastAPI and portal startup.
- [x] Local CI workflow and API/frontend/worker/proxy container configuration prepared; Compose validation passed.
- [x] Full live-model browser regression, concurrency tests, Python/npm advisory scans and FreeLLMAPI benchmark executed.
- [ ] Run GitHub Actions from a new branch based on the existing GitHub history after the integration review. No local file is staged and no remote branch is changed.
- [x] Build and run digest-pinned API/frontend containers, validate Nginx and exercise local health, limits, restart recovery and browser settlement on a disposable stack. Configure TLS and trusted ingress CIDR before public exposure.
- [x] Repeat migrations 0004–0007 on a fresh disposable Neon branch; migration and catalog checks passed. The child application suite had 25 passes and 1 failure (recovery-test synchronization); PITR/backup restore readiness remains unverified. Production reads `0003` and was not changed.
- [ ] Approve any production migration and remote publication separately after the preconditions in [RELEASE_READINESS.md](RELEASE_READINESS.md) pass.


## Latest release candidate checklist — 9 December 2026

- [x] Created a separate hydrated clone and local feature branch `release/production-readiness-2026-12` from remote `main` at `1467287`. Reviewed 60 paths (+4,509/-182); no deleted files, forbidden artifacts, high-confidence secret matches, or staged changes. No commit, push, PR, merge, or remote ref mutation.
- [x] Hydrated clone checks passed: lockfile npm install, Ruff, Python compilation, frontend typecheck and production build.
- [x] Earlier full live isolated regression: **52 passed, 1 skipped, 3 warnings in 51.35s**, including actual model/browser acceptance and simulated settlement. Post recovery/fallback changes, latest local suite: **50 passed, 4 skipped, 3 warnings**; fallback browser: **2 passed, 1 live case skipped**. A fresh full live-model suite was not run after provider quota/billing review.
- [x] Load profile: 100 authenticated `GET /orders` requests, concurrency 8, 100 successes, 0 errors, **406.40 req/s**, p50 **19.19 ms**, p95 **23.45 ms**; customer ownership held.
- [ ] Planner reliability: 52-case expanded benchmark has 15/23 exact on the billing-unverified named profile and 0/29 exact structured plans on the explicit $0 route. Current production reliability target is not met.
- [x] Digest-pinned Docker build, `nginx -t`, isolated stack, browser workflow, request/rate limits and restart recovery passed. The synthetic stack and disposable volume were removed after verification; this does not imply public deployment readiness.
- [ ] Neon migration: fresh child reached 0007 and catalog checks passed, but the child acceptance run had one failure. A retry stopped at DNS resolution; backup/PITR and restore permissions remain unverified. Production remains at 0003, unchanged.
- [ ] Request explicit approval before pushing this local feature branch or opening a PR. Production migration approval is separate.
