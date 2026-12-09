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
| `POST /assistant` | Classify a `message`, optionally scoped to an `order_id`, and return an explanation, authorized order summary, draft, or request for more information |
| `POST /agent/tasks` | Create or replay a persistent bounded agent task with `message`, optional `order_id`, and body `idempotency_key` |
| `GET /agent/tasks/{id}` | Read the task status, safe result, provider metrics, and append-only tool trace for the current member |

Send `Idempotency-Key` on return submission and refund queueing. A successful creation returns 201 and an identical retry returns 200. Conflicting reuses return 409. Resource lookups outside the authorized scope return 404. A request with insufficient role returns 403. List endpoints support `limit` and `after` cursors.

Queueing responds with `status=queued`. Once the simulator processes the event, tracking shows `succeeded` or `failed`.

Assistant responses include `classification_source`, set to `model` only after a valid configured provider response, and `deterministic` when rules answered or provider inference fell back. The model can only select an allowlisted intent. It cannot create returns, approve requests, calculate refund amounts, or queue payments. Drafts are informational until a separately authorized customer or agent submits them.

Agent task statuses are `running`, `completed`, `awaiting_clarification`, `awaiting_customer_confirmation`, and `failed`. A plan is limited to five tools in a single run. Provider planning gets at most two attempts per run; failed tasks can be retried twice with the same idempotency key and identical request body. Reusing the key with changed input returns 409. Current-member ownership is checked again when a task result is replayed or read. Order, policy, and ineligible results use `completed`; only a draft awaits customer confirmation. The trace is task history, not the financial audit log.
