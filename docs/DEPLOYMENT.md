# Deployment

The linked Neon project uses branch `production`. `neon deploy --env .env` applies `neon.ts` and pulls branch variables into the ignored local env file. Generate `ARR_NEON_FUNCTION_KEY` locally before deployment. The configuration supplies that key and the Realtime sealing secret to the return-signaling Function.

Use a Neon PostgreSQL branch dedicated to this MVP. Set `DATABASE_DIRECT_URL` or use the CLI-provided `DATABASE_URL_UNPOOLED` for the direct administrative connection, then run `alembic upgrade head`. Alembic creates `arr_runtime` and `arr_worker` as restricted, non-login roles. The migration account must be allowed to create roles and grant membership. [Neon connection documentation](https://neon.com/docs/connect/connect-from-any-app)

At the 8 December 2026 checkpoint, Neon production remains at migration `0003`. Migrations `0004`–`0007` were verified on a disposable child branch only. Follow [the safe production migration plan](NEON_MIGRATION_PLAN.md); do not run those production migrations until they are explicitly approved and the documented restore point and preflight checks are ready.

For a hosted environment, create dedicated non-inheriting logins in the Neon SQL editor or a direct admin session. Set passwords through your secure provisioning workflow and use the resulting connection strings in the corresponding environment variables.

```sql
CREATE ROLE arr_api_login LOGIN NOINHERIT;
CREATE ROLE arr_worker_login LOGIN NOINHERIT;
GRANT arr_runtime TO arr_api_login;
GRANT arr_worker TO arr_worker_login;
```

Set `DATABASE_URL` to the API login URL and `DATABASE_WORKER_URL` to the worker login URL. Supply the direct admin and Kaggle credentials only to the administrative process in hosted environments. Run migrations and import scripts from the repository root.

## Prepare data

```sh
python -m backend.scripts.seed tenant --tenant olist-demo --name 'Olist demo'
python -m backend.scripts.olist download
python -m backend.scripts.olist import --tenant olist-demo
python -m backend.scripts.olist verify --tenant olist-demo
python -m backend.scripts.seed demo-workflows
```

Provision users interactively. The customer must match an Olist `customer_unique_id` for the same tenant. The password prompt keeps credentials out of the command line.

```sh
python -m backend.scripts.seed user --tenant olist-demo --username customer --role customer --customer-unique-id CUSTOMER_ID
python -m backend.scripts.seed user --tenant olist-demo --username reviewer --role approver
python -m backend.scripts.seed user --tenant olist-demo --username finance --role finance
```

## Managed sign-in

Create the user in Neon Auth and provision an ARR membership with the correct tenant and role. Link the membership to the immutable user ID from Neon Auth.

```sh
python -m backend.scripts.seed link-neon-user --tenant olist-demo --username customer --subject NEON_USER_ID
```

When linked, the account uses **Neon Auth** in the portal. Unlinked memberships can continue to use the workspace sign-in. The API validates the credentials through managed Auth and issues its own tenant-bound token after finding the linked membership.

## Run the API and portal

```sh
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Use `GET /live` for the process and `GET /health` for database readiness. From the repository root run `npm --prefix frontend ci`, `npm run build`, and `npm run start`. Set `ARR_API_ORIGIN` at build time when FastAPI uses a different origin. For a hosted frontend, add its origin to Realtime's allowed origins before deploying the change. In a multi-process deployment, run a separate scheduled simulator command for each tenant that needs refund settlement. The simulator processes due events and exits.

```sh
python -m backend.scripts.simulate_refunds --tenant olist-demo
```

Olist data is licensed for noncommercial use under CC BY-NC-SA 4.0. See [dataset report](DATASET_REPORT.md) for provenance and observed reconciliation differences.

For the prepared container topology, see [RELEASE_READINESS.md](RELEASE_READINESS.md), `compose.yaml`, and `deploy/nginx.conf`. The API is private to the Compose network; Nginx binds loopback by default with a 1 MiB request limit and auth/agent rate limits. Digest-pinned images built successfully and an isolated Compose stack passed health, restart, proxy, and browser workflow checks on 9 December 2026. This test stack used disposable Postgres and synthetic QA data; it is not a public deployment. Before public exposure, terminate TLS at a trusted ingress, configure that exact proxy's CIDR in `deploy/trusted-proxies.conf`, and ensure it sanitizes forwarded client IP headers. Compose intentionally requires `ARR_DEPLOY_LLM_BASE_URL` and a key; the tested unreachable local provider URL exercised the explicit planner-unavailable fallback. To run the isolated acceptance suite, set `TEST_DATABASE_URL` to disposable PostgreSQL.

Neon AI Gateway is optional at runtime. Its catalog had no enabled model during verification, and no credits were purchased. Actual FreeLLMAPI inference and the authorized browser workflow were verified locally; the 52-case follow-up did not establish production-grade planner reliability, and billing tier for the named route was not independently confirmed. For hosted deployment, configure a reachable private HTTPS gateway and verify its zero-price routing before enabling AI; never copy the workstation's loopback URL into the hosted environment. The stock Compose file requires provider settings, so AI-disabled deployment needs an explicit reviewed override rather than a dummy gateway URL. Provider failures produce a visible bounded deterministic fallback response.
