# Autonomous Returns & Refunds

FastAPI and Next.js support customer returns, staff approvals, and simulated refund settlement over tenant-isolated PostgreSQL. The import pipeline uses real Olist commerce data and preserves historical return examples separately from that source.

## Start locally or against Neon

1. Install Python 3.11+ and Node.js 22+.
2. From the repository root, run `python3 -m venv .venv`, activate it, and install with `pip install -e '.[dev,olist]'`.
3. Configure the private `.env` using [secrets setup](docs/SECRETS_SETUP.md). See [deployment](docs/DEPLOYMENT.md) for least-privilege Neon roles, migrations and dataset setup.
4. Start FastAPI with `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`. Verify `GET /live` and `GET /health`.
5. In `frontend/`, run `npm ci` then `ARR_API_ORIGIN=http://127.0.0.1:8000 npm run dev`. Open the portal at `http://localhost:3000`.
6. Run `python -m backend.scripts.simulate_refunds --tenant <tenant>` to settle queued refunds.

See [implementation status](docs/IMPLEMENTATION_STATUS.md) for the latest checkpoint and [test evidence](docs/TEST_EVIDENCE.md) for executed commands.
