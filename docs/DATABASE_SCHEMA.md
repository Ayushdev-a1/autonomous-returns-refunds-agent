# Database schema

Alembic upgrades the PostgreSQL schema. Run `alembic upgrade head` with the direct admin URL. Migration locking serializes concurrent upgrades.

| Relation                                              | Purpose                                                                            |
| ----------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `olist.customers`, `olist.products`, `olist.sellers`  | Preserved source keys and commerce lookup attributes                               |
| `olist.orders`, `olist.order_items`, `olist.payments` | Order lifecycle, numeric BRL line prices and freight, and original payment records |
| `olist.imports`                                       | Per-tenant archive digest, row counts and import timestamp                         |
| `arr.tenants`, `arr.memberships`                      | Tenant and login records, staff role or linked source customer identity            |
| `arr.returns`, `arr.approvals`                        | Policy outcome and reviewer decision                                               |
| `arr.refund_transactions`                             | One refund per return with a tenant-unique request key and settlement status       |
| `arr.audit_events`                                    | Append-only events with actor, return, event type and payload                      |
| `arr.outbox`                                          | Transactional refund events, retries and acknowledgment                            |
| `arr.return_signals` | Private Realtime projection with an opaque key and revision counter. It carries no tenant identifiers or business fields. |
| `arr.simulated_refund_receipts`                       | Append-only receipt keyed by tenant and refund                                     |

Tenant-owned rows use FORCE RLS. Child relationships include tenant in their foreign keys. API and simulator each use a restricted database role. Customer ownership is enforced in the API by matching source customer identity within the tenant. Synthetic workflow rows are identified by `arr.returns.origin='synthetic'`. Seeded scenarios never create a payment dispatch event.

Neon Realtime requires a projection without row-level security. The projection is inaccessible to the app and worker database roles. Only the authenticated FastAPI route can request a capability for an authorized return, and the Neon Function seals an exact, parameterized query for its opaque key. The portal uses the signal to fetch return details through the regular tenant-scoped API.
