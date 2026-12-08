# Architecture

Next.js serves the customer and operations portal. Its same-origin `/api` rewrite forwards to FastAPI. FastAPI authenticates tenant-local memberships using Argon2id and short-lived bearer tokens. A request checks the current role from PostgreSQL and runs under a restricted role and transaction-local tenant context. Customer queries also use the membership's Olist customer identity.

SQLAlchemy manages PostgreSQL connections and Alembic migrations. Parameterized psycopg statements share the same request transaction. The `olist` schema normalizes the imported commerce source. The `arr` schema holds identities, return decisions, refunds, audit events, and the payment simulator. Both schemas enforce row-level security with composite tenant foreign keys.

## Return and refund flow

1. The customer or agent submits an item and reason. The backend checks order ownership, order status, the return window, and the policy.
2. The policy approves standard cases, rejects ineligible cases, and routes flagged claims to an approver.
3. Finance queues an approved refund. The backend accounts for prior queued and successful refunds against the order's recorded payments under an order-scoped transaction lock.
4. The refund, return update, audit entry, and outbox event commit together.
5. The simulator locks one due event. It atomically writes a unique receipt, changes the refund and return states, appends an audit event, and acknowledges the outbox message. Transient failures leave the event eligible for retry. After three failures, the refund is marked failed and the balance reservation is released.

## Assistant

The assistant reads through the same authorized commerce functions. The optional FreeLLMAPI adapter receives an allowlist of support words and can classify unfamiliar phrasing. The API renders policy and order information from deterministic code and authorized queries. Drafts require customer confirmation through the returns endpoint. The assistant has no write path.
