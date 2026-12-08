# API documentation

Interactive OpenAPI is available at `/docs`. Authenticated requests use the bearer token from `POST /auth/token`. Money fields are decimal strings in BRL. Tenant scope comes from the authenticated membership.

| Method and path | Purpose |
| --- | --- |
| `GET /live` | Process liveness |
| `GET /health` | PostgreSQL and runtime-role readiness, returning 503 on failure |
| `POST /auth/token` | Sign in with `tenant`, `username` and `password` |
| `GET /auth/me` | Report the current membership and role |
| `GET /orders`, `GET /orders/{id}` | List or inspect authorized orders, items, and payments |
| `GET /returns`, `GET /returns/{id}` | List or inspect authorized return requests |
| `POST /returns` | Submit `order_id`, `line_no`, `reason` and `condition` as a customer or agent |
| `POST /returns/{id}/approval` | Approver submits `decision` (`approve` or `reject`) and a required `note` |
| `POST /returns/{id}/refund` | Finance queues an approved refund for the simulator |
| `GET /returns/{id}/refund` | Read the refund status and amount |
| `GET /returns/{id}/audit` | Staff reads append-only history |
| `POST /assistant` | Classify a `message`, optionally scoped to an `order_id`, and return an explanation, order summary, draft, or request for more information |

Send `Idempotency-Key` on return submission and refund queueing. A successful creation returns 201 and an identical retry returns 200. Conflicting reuses return 409. Resource lookups outside the authorized scope return 404. A request with insufficient role returns 403. List endpoints support `limit` and `after` cursors.

Queueing responds with `status=queued`. Once the simulator processes the event, tracking shows `succeeded` or `failed`.
