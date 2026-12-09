# Secrets setup

Keep the root `.env` private and outside version control. The app, Alembic, and CLI scripts load it directly. Process variables can override settings for isolated tests or deployments. Use the sanitized `.env.example` when configuring a fresh checkout.

| Variable | Use |
| --- | --- |
| `DATABASE_URL` | API PostgreSQL URL with an API login that can assume `arr_runtime` |
| `DATABASE_DIRECT_URL` | Direct migration and ingestion connection with appropriate administrative rights |
| `DATABASE_WORKER_URL` | Simulator login that can assume `arr_worker`; falls back to `DATABASE_URL` in local development |
| `TEST_DATABASE_URL` | Disposable PostgreSQL test database |
| `JWT_SECRET` | Random signing secret of at least 32 bytes |
| `KAGGLE_API_TOKEN` | Kaggle personal API token for the official ZIP downloader |
| `OLIST_SHA256` | Optional SHA-256 override for a deliberately selected archive; official v2 is pinned |
| `LLM_PROVIDER` | Set to `freellmapi` when using the approved FreeLLMAPI gateway |
| `LLM_BASE_URL` | The gateway's OpenAI-compatible base URL, typically ending in `/v1` |
| `LLM_API_KEY`, `LLM_MODEL` | Gateway API key and model name from the configured free routing pool |

Generate a JWT secret locally and put it directly into the private `.env`. Use separate database roles for hosted runtime, worker, and administrative operations. Apply Neon TLS connection options as supplied in the Connect dialog. Leave the LLM variables empty for deterministic support. Set the LLM variables only for a free-only FreeLLMAPI chain. Use the endpoint shown by the desktop app's Local gateway panel; this workstation reports `http://127.0.0.1:31415` and the project `.env` uses its `/v1` API path. The documented default port may differ between installations. Do not use a loopback URL in a remote deployment; a remote gateway must use HTTPS. [FreeLLMAPI REST reference](https://github.com/emmgmm/FreeLLMAPI/blob/main/docs/en/api/01-rest-api.md)
