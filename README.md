# Autonomous Returns & Refunds

FastAPI and Next.js support customer returns, staff approvals, and simulated refund settlement over tenant-isolated PostgreSQL. The import pipeline uses real Olist commerce data and preserves historical return examples separately from that source.

## Start locally or against Neon

1. Install Python 3.11+ and Node.js 22+.
2. From the repository root, run `scripts/bootstrap_local.sh`. It installs the pinned Python release/test dependencies into `/private/tmp/arr-release-venv` on Mac. Set `ARR_VENV_PATH` to another hydrated path if needed.
3. Configure the private `.env` using [secrets setup](docs/SECRETS_SETUP.md). See [deployment](docs/DEPLOYMENT.md) for least-privilege Neon roles, migrations and dataset setup.
4. Start FastAPI with `/private/tmp/arr-release-venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`. Verify `GET /live` and `GET /health`.
5. Install frontend dependencies with `npm --prefix frontend ci`, then run `npm run build` and `npm run start` from the repository root. Open the portal at `http://localhost:3000`.
6. Run `/private/tmp/arr-release-venv/bin/python -m backend.scripts.simulate_refunds --tenant <tenant>` to settle queued refunds.

See [implementation status](docs/IMPLEMENTATION_STATUS.md), [release readiness](docs/RELEASE_READINESS.md), and [test evidence](docs/TEST_EVIDENCE.md) for current statuses and executed commands. Compose deployments must set `ARR_DEPLOY_LLM_BASE_URL` to a privately reachable free-only FreeLLMAPI endpoint; the workstation loopback URL will not work from a container.
