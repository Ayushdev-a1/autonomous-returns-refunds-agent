# Deployment

Use a Neon PostgreSQL branch dedicated to this MVP. Configure `DATABASE_DIRECT_URL` with the direct administrative connection and run `alembic upgrade head`. Alembic creates `arr_runtime` and `arr_worker` as restricted, non-login roles. The migration account must be allowed to create roles and grant membership. [Neon connection documentation](https://neon.com/docs/connect/connect-from-any-app)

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

## Run the API and portal

```sh
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Use `GET /live` for the process and `GET /health` for database readiness. Start the Next.js app with `ARR_API_ORIGIN` set to the FastAPI origin. In a multi-process deployment, run a separate scheduled simulator command for each tenant that needs refund settlement. The simulator processes due events and exits.

```sh
python -m backend.scripts.simulate_refunds --tenant olist-demo
```

Olist data is licensed for noncommercial use under CC BY-NC-SA 4.0. See [dataset report](DATASET_REPORT.md) for provenance and observed reconciliation differences.

Before exposing the portal publicly, terminate TLS and enforce ingress request size limits and throttling on the token and assistant endpoints. Keep FastAPI on a private interface behind the proxy. Run the isolated acceptance suite with `TEST_DATABASE_URL` on a disposable PostgreSQL database.
