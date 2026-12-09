# Safe Neon production migration plan: 0004–0007

**Status:** Prepared; production application is not authorized or performed.
**Current recorded production revision:** `0003`.
**Migration target:** `0007` (`0003 → 0004 → 0005 → 0006 → 0007`).

## Release-readiness recheck — 8 December 2026

- A session-read-only query over the configured direct Neon connection confirmed `alembic_version=0003`. It executed only a `SELECT` with `default_transaction_read_only=on`.
- `neon branches list --project-id delicate-resonance-02170626` was retried with the Neon CLI 9.15.3 and network access; the control-plane request did not return within 90 seconds. No fresh child branch was created.
- The prior disposable-branch result remains useful evidence, but this requested fresh dry run is still pending. Backup/PITR availability, restore point usability, restore operator, and recovery procedure have not been independently confirmed. Production execution is therefore not ready for approval yet.

When the control plane responds, the approved disposable test request is:

```sh
neon branches create \
  --project-id delicate-resonance-02170626 \
  --parent production \
  --name arr-release-migration-check-20261208 \
  --expires-at 2026-12-10T00:00:00Z \
  --no-secrets
```

This command creates only a short-lived child of production; do not run it until the live branch listing confirms the intended project and parent. The production command remains gated below.

## What these revisions change

| Revision | Change | Operational concern |
| --- | --- | --- |
| 0004 | Creates `arr.agent_tasks` and `arr.agent_trace_events`, owner RLS policies, append-only trace trigger, and restricted runtime grants. | Creates new relations; migration is transactional. |
| 0005 | Adds bounded retry state and widens trace sequence limit. | Changes check constraints; expected to be quick. |
| 0006 | Adds `planner_metrics` JSONB column with an empty-object default and limited runtime update grant. | Table rewrite risk depends on Neon/Postgres behavior and existing row count; this table is new in 0004, so production should have no legacy rows unless the branch is already partially migrated. |
| 0007 | Adds `completed` task status and changes the trace FK to bind tenant, task, and actor. | Drops and recreates a foreign key; preflight must confirm no orphaned or owner-mismatched trace rows. |

All four migration `downgrade()` functions intentionally raise an error because dropping agent history is unsafe. Rollback means restoring the pre-migration Neon restore point/branch, not downgrading Alembic.

## Preconditions

- [ ] Obtain explicit approval to modify the production database.
- [ ] Schedule a short maintenance window and pause API/worker deployment or writes that could create agent tasks during migration.
- [ ] Confirm the Neon project and target branch identity in the Neon console/CLI. Do not infer the target solely from an environment variable name.
- [ ] Confirm current production Alembic revision is exactly `0003` and inspect for partial agent tables/constraints.
- [ ] Confirm the latest production restore point/PITR window and document the restore procedure. If point-in-time restore is unavailable, create and verify a production child branch/backup before proceeding.
- [ ] Confirm the migration login is the authorized direct connection with required schema/role privileges. Do not use a pooled connection for Alembic.
- [ ] Keep all DSNs in the private `.env` or secret injection. Never place a DSN, token, or password in command output, evidence, shell history, or Git.

## Dry run on a disposable branch

The revisions were already applied successfully to disposable Neon child branch `arr-agent-migration-check`, and catalog assertions confirmed head `0007`, both agent tables have RLS and FORCE RLS, the trace immutability trigger exists, the owner-bound FK exists, and `arr_runtime` cannot delete traces. Production remained at `0003`. Before any future production change, repeat against a fresh child branch from the then-current production branch:

1. Create a short-lived child branch from production; obtain its **direct** DSN without printing it.
2. Set `DATABASE_DIRECT_URL` and `DATABASE_URL` to that child DSN only in the isolated migration process (and provide the appropriate direct worker setting if required by configuration).
3. Run `.venv/bin/alembic current`, `.venv/bin/alembic upgrade head`, then `.venv/bin/alembic upgrade head` again to check repeatability.
4. Verify `alembic_version` is `0007`; inspect RLS/ FORCE RLS, policies, trigger, composite owner FK, role grants, and check constraints using read-only catalog queries.
5. Deploy the exact candidate API to the child environment and run isolated acceptance, including live agent-task authorization where permitted. Confirm no real payment provider is configured; settlement stays simulated.
6. Record the branch ID, commands, exit status, catalog assertions, app health, and cleanup/expiration date without recording the DSN.

## Production execution — only after approval

1. Pause production agent-task writes and confirm no migration is currently running. Check current Alembic revision is still `0003`; if it differs, stop and re-plan against that schema.
2. Create/confirm a pre-change restore point or branch and verify it is usable. Record its identifier and the owner who can restore it.
3. From a controlled deployment runner, use the direct production DSN injected privately and run `.venv/bin/alembic upgrade head`. Capture only the command name, target branch identity, exit code, and Alembic revision; redact DSNs and environment values.

Exact command after all preconditions pass and explicit approval is recorded (run from the repository root on the migration runner whose private environment contains the verified direct production URL):

```sh
/private/tmp/arr-release-venv/bin/alembic upgrade head
```

Do not run this command as part of the current release preparation. The local `.env` is configured for production, so invoking it now would mutate production.
4. If any migration fails, stop application rollout and writes. Do not attempt `alembic downgrade`; restore the pre-change Neon state using the documented Neon recovery procedure.
5. After a successful upgrade, read back `0007` and verify:
   - `arr.agent_tasks` and `arr.agent_trace_events` exist with RLS enabled and forced;
   - owner policies are present and the trace immutability trigger is enabled;
   - `agent_trace_owner_fk` covers `(tenant_id, task_id, actor)`;
   - runtime grants allow the required task operations but deny trace update/delete/truncate;
   - database-backed `/health` and `/live` respond successfully;
   - tenant-scoped task creation, trace reads, and existing refund flows pass acceptance;
   - no external payment was sent and no more than one simulator receipt is created per refund.
6. Resume the API/worker only after all post-checks pass. If an app error occurs, pause writes and restore/redeploy according to the tested recovery plan.

## Approval boundary

This document is an execution plan only. The production branch was not changed during preparation. Run the production command only after the user separately approves the concrete production migration window and recovery point.


## Control-plane retry — 8 December 2026

A further read-only review identified the Neon CLI's saved OAuth profile as expired (expiry was 2026-12-08 13:55 UTC). Historical result: the CLI did not return a browser authorization URL before timing out. The user then completed `neon login`; see the final follow-up below.

## Latest disposable child result — 9 December 2026

- The CLI confirmed production branch `br-empty-rain-bi5s1jsr` and created child `arr-release-migration-check-20261209` (`br-winter-boat-bie2u0hn`), from production at `0003`, with expiry `2026-12-11T00:00:00Z`.
- Using the child direct DSN only, `alembic upgrade head` completed twice. Read-only catalog queries verified revision `0007`, RLS and FORCE RLS on agent tasks and traces, owner policies, immutable trace trigger, owner-bound FK, and `arr_runtime` trace `SELECT/INSERT` allowed with `UPDATE/DELETE/TRUNCATE` denied. No production DDL was executed.
- The child application acceptance run ended **25 passed, 1 failed, 3 warnings in 659.62s**. The failing recovery synchronization test exposed a 10-second test event deadline. A local independent race audit subsequently reproduced a real task-row race, locked the task during recovery, and passed both orderings in disposable PostgreSQL. A fresh Neon child retry could not reach SQL because endpoint DNS resolution failed. Do not claim the Neon child acceptance suite passed cleanly.
- A later read-only Neon metadata request timed out. PITR retention, restore-point usability, and restore permissions are therefore still unverified. Production remains at `0003` and was not modified.

Production migration is still gated on a clean acceptance run on a fresh child, verified PITR/restore authority, verified target login grants, and a separate explicit production approval. The production command above was not executed.
