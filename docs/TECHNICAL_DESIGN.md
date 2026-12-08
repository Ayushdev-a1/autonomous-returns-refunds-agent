# Technical design

Authenticated requests own one database transaction. A function-scoped FastAPI dependency commits before the response is sent. If downstream code raises, the transaction rolls back with any audit and outbox changes.

An idempotency-key lock serializes duplicate requests within a tenant. A separate order lock serializes line eligibility and refund balance checks for an order. Approval and refund queueing lock the return row before changing state. Database uniqueness constraints enforce one active return per line and one refund per return. The seeded historical scenarios use their own origin so they do not occupy live return slots.

The payment simulator uses a transactional receipt as the side effect. A row lock with `SKIP LOCKED` lets workers consume distinct events concurrently. Receipt, final state, audit event and acknowledgment share one transaction. A configured worker may be run periodically per tenant. A live processor would require a separate adapter, provider idempotency and reconciliation.
