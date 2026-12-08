# Repository instructions

Start with `docs/IMPLEMENTATION_STATUS.md`, `docs/MVP_ACCEPTANCE_CRITERIA.md` and `docs/TEST_EVIDENCE.md`. Preserve executed evidence across sessions. Record the command, database or service used, observable result, and any remaining blocker before marking an item VERIFIED. The supported statuses are NOT_STARTED, IN_PROGRESS, BLOCKED, IMPLEMENTED, VERIFIED and FAILED.

Use native parallel agents when requested or required by the active MVP brief. Assign exclusive paths. One backend owner controls all Alembic revisions. The data owner controls Olist ingestion and seeding, the frontend owner controls `frontend/`, and independent QA controls acceptance tests and evidence. Require a separate reviewer before declaring independent verification.

Use PostgreSQL for integration. Set `TEST_DATABASE_URL` to a disposable database, never the shared Neon runtime URL. Do not use account credentials, service tokens or database URLs in tests, patches, logs or messages. Keep secrets in local `.env` or deployment secret injection. The only payment execution supported in this MVP is a database simulator.

Keep tenant scope transaction-local. Bind it from validated membership and apply it to SQL, composite keys and RLS. Customer reads and commands additionally require ownership of the order. Authorization, policy and money calculations belong to the backend. The assistant can look up authorized records and prepare a draft.
