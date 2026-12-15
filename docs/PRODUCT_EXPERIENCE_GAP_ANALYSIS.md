# Product experience and agent demonstration gap analysis

Checkpoint: 10 December 2026. This audit compares the original autonomous returns-agent objective with the release-candidate application, not just the previous walkthrough.

## Original vision versus implementation

| Original requirement | Before this checkpoint | Current implementation | Evidence status |
| --- | --- | --- | --- |
| AI-first customer workflow | A basic support form and CRUD-oriented returns portal; agent view was conditional on provider configuration. | Customer and agent roles land in a conversational workspace. It selects only authorized orders, calls `POST /agent/tasks`, restores caller-owned task history, continues a bounded conversation, displays clarification, policy, eligibility, and return-draft evidence, and binds customer confirmation to the persisted task. | Independent live browser acceptance and final local recording passed. |
| Visible autonomous planning and execution | Tool events were visible only after execution; intent, plan validation, task history, and retry metadata were not surfaced. | Persisted trace displays actual intent classification, plan generation, exact-plan validation, authorized tools, outcomes, and durations. Planner source/model, bounded token and latency metadata, retries, task duration, and fallback reason are shown when persisted. No model chain-of-thought is returned. | Independent live and fallback browser cases passed; Control Center persisted telemetry appears in the final recording. |
| Operational agent control center | No dedicated tenant operations dashboard or aggregate API. | Authorized staff have a same-tenant telemetry endpoint and Control Center for task status counts, planner sources, p50/p95 task duration, recovery, last persisted provider observation, and safe recent traces. Provider state is explicitly described as the last result, not a live health probe. | Demonstrated with API-readback-backed persisted telemetry in final recording. |
| Human approval and financial safety | Existing approval/finance controls existed outside the agent experience. | Agent drafts require customer submission; damaged/wrong-item claims remain subject to human review. Backend controls the refund calculation. Olist tax absence is shown as unavailable, freight is displayed from source records, and approval sets the eventual refund amount. Settlement remains simulator-only. | Live browser workflow, approval/refund bypass HTTP 403 responses, database receipt count and zero-success replay verified. |
| Privacy and tenant boundaries | API routes were tenant scoped, but staff task history/telemetry exposure was not separately designed. | Customer task history remains owner-only. Staff telemetry uses a separate typed projection with an allowlisting trigger, role/tenant RLS, and no prompt, order ID, or full-result columns. Each task-to-return confirmation is checked and written in the same DB transaction. | Fresh-DB regression and independent read-only security review passed. |
| Refresh/recovery | Agent task state was not restored in the UI after refresh. | Tasks and bounded conversation turns are persisted; after reauthentication the UI reloads them and can open the confirmed return. Bearer tokens remain memory-only, so refresh requires sign-in. | Browser reload, reauthentication, task-card recovery and succeeded-return readback verified. |
| Full demonstration and evaluation | The existing walkthrough did not show task orchestration, recovery, or staff telemetry clearly. | Browser acceptance covers scenarios A–G, including actual task traces, clarification, ownership denial, prompt injection, fallback disclosure, approval, exactly-once simulated receipt, and refresh recovery. | Updated live and fallback browser cases passed separately; a 2:20.08 captioned walkthrough is on the Desktop. Historical ARR-Eval ground truth and scores were not changed or rerun. |

## Current operational boundaries

- Models propose bounded tool plans only. The server validates the exact expected sequence and generates all tool arguments from validated request data and authorized observations.
- The `classify_intent` trace stage is deterministic backend classification. The configured LLM participates in bounded tool planning, not in authorization, order selection, policy decisions, or refund arithmetic.
- The agent cannot approve returns, calculate/execute external payments, or access arbitrary SQL. Human approval and the simulator remain separate backend workflows.
- Task conversation text is retained for history, capped at 800 characters per turn, and readable only by its task owner through the customer task API. A retention/redaction period has not been implemented.
- The staff telemetry endpoint is aggregate and prompt-free. Its provider observation is historical persisted telemetry, not a health check.
- The final walkthrough uses a disposable local database, loopback services and synthetic QA identities; it does not demonstrate production deployment. Provider route is observed, but upstream billing tier is not independently established. ARR-Eval metrics and ground-truth scenarios were not rerun.

## Remaining evidence required

1. Rerun ARR-Eval with its ground truth and report current metrics separately from this local acceptance run.
2. Document a conversation-history retention/redaction policy before production rollout.
3. Keep upstream provider billing confirmation and production private-network connectivity as deployment gates.
