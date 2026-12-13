# Notes for CR-013: Admin audit log

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add admin audit log (CR-013)` on `feature/013-admin-audit-log`, stacked on c91b3ec (CR-012); the hash is in `git log` for this file.

Admin actions (`create_client`, `rename_client`, `open_account`) now write an immutable `AuditEntry` (who, what, when, target, non-personal details) to an append-only audit log, staged in the same unit of work as the action, so the action and its entry are stored together or not at all. Admins read the log through `GET /api/v1/admin/audit-log`, newest first, as a paginated envelope `{items, total, limit, offset}`. `Bank.create_client` and `Bank.rename_client` now take a required keyword-only `performed_by: UUID`, which the routes fill with the logged-in admin's ID.

## What changed

| File | Change |
| --- | --- |
| `src/banking/audit.py` (new) | `AuditAction` (all six CR values), frozen/slots/kw_only `AuditEntry` with a `MappingProxyType` copy of `details` and a UTC (`is UTC`) check, and `AuditLogPage`. |
| `src/banking/in_memory/audit_log_repository.py` (new) | `InMemoryAuditLogRepository`: `append` (rejects duplicate IDs across staged and committed data), `list_newest_first`, `count`; no update or delete. |
| `src/banking/api/schemas/audit.py` (new) | Pydantic query model (`limit` 1 to 100, default 50; `offset` at least 0; `extra="forbid"`) and the `AuditEntryOut` / page response schemas. |
| `src/banking/repositories.py` | New append-only `AuditLogRepository` Protocol. |
| `src/banking/unit_of_work.py` | `audit_log` attribute on the Unit of Work Protocol. |
| `src/banking/in_memory/unit_of_work.py` | Audit-log storage, its staging/commit and `audit_log=` in `repr(storage)`. |
| `src/banking/in_memory/__init__.py`, `src/banking/__init__.py` | Re-export the new classes. |
| `src/banking/bank.py` | `performed_by` on `create_client` / `rename_client` (with Raises docs); `_audit` stages the entry last in the action's unit of work; new `Bank.audit_log` with a `_require_page` check. |
| `src/banking/api/routes/clients.py` | Pass `admin.id` as `performed_by` on create and rename. |
| `src/banking/api/routes/admin.py` | New `GET /api/v1/admin/audit-log` on the admin-only router. |
| `tests/test_audit.py` (new) | `AuditEntry` immutability, UTC rule, `details` types, equality/hash. |
| `tests/in_memory/test_in_memory_audit_log_repository.py` (new) | Append-only behaviour, ordering with ties, paging, `count` over staged and committed entries. |
| `tests/in_memory/test_in_memory_unit_of_work.py` | Audit-log staging/commit/rollback and updated exact `repr` strings. |
| `tests/test_bank.py` | Audit entries per action, atomicity in both directions (`CrashingAuditLogUnitOfWork`, `CrashingClientUpdatesUnitOfWork`), rejected actions log nothing, money operations log nothing, no personal data, paging; reworked `dated_account` fixture. |
| `tests/helpers.py` | `add_client` passes `performed_by=TEST_USER_ID`. |
| `tests/api/test_api_admin.py` | Audit-log endpoint: order, paging, envelope, 422 cases, customer 403. |
| `tests/api/test_api_clients.py` | "Records the logged-in admin" tests for the three admin routes; money requests add no entries. |
| `tests/api/test_api_main.py` | Route in the 401 walk; 403-before-422 test renamed and parametrized with a `?limit=0` case. |
| `tests/test_package.py` | New public names importable. |
| `docs/project/architecture.md` | Audit log in the design, append-only rule, `performed_by` signature, commit wording made count-independent. |
| `docs/project/api-errors.md` | `forbidden` and `validation_error` cover the new endpoint and its query parameters. |
| `docs/python-guide/06-pythonic-practices.md` | `MappingProxyType` read-only mappings section; §8 mypy example with `performed_by`. |
| `docs/python-guide/07-testing.md` | §7: why `dated_account` opens through the fixed-clock bank. |
| `docs/python-guide/09-fastapi.md` | §3 `create_client` example with `performed_by`. |
| `docs/project/features/013-admin-audit-log/` | `request.md` (moved from the inbox), `plan.md`, `reviews/plan-review-1.md`, `reviews/code-review-1.md`, this `notes.md`. |
| `docs/project/features/README.md` | Backlog row 013. |

## Decisions and deviations from the plan

- **Branch stacked on CR-012** (`feature/012-idempotency-keys`, c91b3ec) instead of `main`, at the owner's request. Needs a rebase onto `main` once CR-012 is merged.
- **Q1 (flagged, pending with the owner): no personal data in `details`.** `CLIENT_RENAMED` has empty details, departing from the CR's "old and new name" example and the CR 05 note. Keeps the log strictly append-only and leaves nothing for CR 15 to erase. Fallback if the owner disagrees: a deliberate `redact` operation in CR 15 (plan Alternatives).
- **Q3 (flagged, pending with the owner): `performed_by: UUID`** is required and keyword-only on `create_client` and `rename_client`, as agreed in CR 11. Strict mypy finds every call site.
- **Q2, Q4 to Q11 (architect defaults):** only the three admin actions are logged (no reads, money operations, `create_admin` or failed attempts); all six `AuditAction` values defined now; `ACCOUNT_OPENED` details hold `client_id` and `currency`, not the initial balance; envelope with `limit` 1 to 100 (default 50); newest first, later-stored first on ties; `Bank` checks the type of `performed_by` but not the role; the API shows `performed_by`; same-name renames are logged.
- **Only one plan review round:** round 1 had no Must-fix and revision 2 applied only the reviewer's concrete items without design changes.
- **Deviation 1 (justified by the reviewer):** the `dated_account` fixture opens an empty account through the fixed-clock `bank`, then makes its money operations (including the day-0 100.00 deposit) through `dated_bank`, because audit entries now read the stepping clock and would shift the fixture's dates. Guide 07 §7 updated.
- **Deviation 2 (justified):** `test_audit_log_holds_no_personal_data` and `test_money_operations_add_no_audit_entries` moved from step 4 to step 5, because they need `Bank.audit_log()`, which step 5 adds.
- **Minor (justified):** exact `repr(storage)` strings end in `audit_log=1` (not the plan's `0`) where the arrangement calls `add_client`, which now logs `CLIENT_CREATED`; the 403-before-422 test renamed to `..._with_invalid_input_returns_403_not_422` and parametrized (the new case is a query, not a body); a named GMT zone in the UTC test (an unnamed zero offset *is* `datetime.UTC`); `architecture.md` commit wording made count-independent.

## Review outcome

- **Plan review 1** (approved with changes, 0 Must-fix): S1 mutation I restated against `Bank.audit_log` with `total=len(entries)` and a 3-entries/`limit=2` test, plus I2: resolved in revision 2. S2 mirror mutations B2, C2, D2 so each action is mutation-tested in both directions: resolved. S3 stale docs and docstrings listed (guides 06 and 09, `api-errors.md`, `architecture.md`, Raises sections): resolved in revision 2 and implemented. S4 `test_audit_log_holds_no_personal_data` as one parametrized assertion on `repr(page)`: resolved. N1 to N8 applied in revision 2.
- **Code review 1** (verdict **ready**): no Must-fix, no Should-fix. The reviewer independently re-ran 23 mutations on a throwaway copy, all killed; all focus areas (atomicity both ways, append-only, ordering/ties/paging, immutability, no personal data, `performed_by` everywhere, admin-only access, private-data rule) hold; all deviations judged justified. Nice-to-know N1 to N7 are follow-ups below.

## Tests

- 1065 tests pass (81 new), coverage 100% (1657 statements, 262 branches, 0 missed); the new modules `audit.py`, `in_memory/audit_log_repository.py` and `api/schemas/audit.py` are fully covered.
- `ruff check .` and `ruff format --check .` clean (90 files); `mypy` strict clean (83 source files, also with `--no-incremental`); release guard and the working-tree gitleaks scan clean.
- Mutation checks: the developer ran 27 (A to U, I2, B2, C2, D2), the reviewer independently re-ran 23; all killed.

## Lessons learned

- **Immutable records:** `@dataclass(frozen=True, slots=True, kw_only=True)` for an audit entry, and `field(hash=False)` for a field that is not hashable in the way you want. See [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **Read-only mappings:** a frozen dataclass doesn't freeze a `dict` field; copy it and wrap it in `types.MappingProxyType`. Since Python 3.12 a proxy hashes its underlying mapping, so `hash=False` is still needed. See [06 §3 (Read-only mappings)](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **`is UTC` vs. a zero offset:** `timezone(timedelta(0))` is the `datetime.UTC` singleton, so a test of "a zero-offset zone that isn't UTC" needs a named zone. See [06 §10 common traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
- **Dataclasses don't check types at runtime;** only mypy and `__post_init__` checks do (code review N4). See [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **Required keyword-only parameters as an API change:** adding `*, performed_by: UUID` lets strict mypy list every call site. See [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **Append-only storage as a Protocol** with no update/delete methods. See [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol).
- **Same unit of work for action and audit entry** (atomicity), and why no lock is needed when there's no invariant across entries. See [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks) and [08 §7 async context managers](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **`ChainMap` read-your-writes and stable sort for tie order** (`sorted(reversed(...), key=..., reverse=True)` puts the later-stored entry first). See [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **Test doubles that fail one write** (`CrashingAuditLogUnitOfWork`, `CrashingClientUpdatesUnitOfWork`) to test atomicity in both directions, and fixtures that depend on how often the clock is read. See [07 §7 mocks and test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **One parametrized assertion** instead of several copies (`test_audit_log_holds_no_personal_data`). See [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Clear Assert step:** check the status code before reading the body (code review N2). See [07 §3 Arrange, Act, Assert](../../../python-guide/07-testing.md#3-structure-each-test-as-arrange-act-assert).
- **FastAPI query parameters as a model** with `extra="forbid"`, and role checks running before validation (403 before 422). See [09 §3 query parameters as a model](../../../python-guide/09-fastapi.md#query-parameters-as-a-model), [09 §8 role checks on the router](../../../python-guide/09-fastapi.md#role-checks-on-the-router) and [09 §8 dependencies run before the body is validated](../../../python-guide/09-fastapi.md#dependencies-run-before-the-body-is-validated).
- **AI workflow:** flagged open questions with defaults let autopilot continue while the owner decides (Q1, Q3); a reviewer re-running mutations independently gives evidence, not opinion; one plan-review round is enough when there's no Must-fix. See [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow).
- **Mutation checks** (break the code on purpose, confirm a test fails, revert) were the main evidence in plan and code review, but the guide doesn't explain them yet: see the follow-up below.

## Follow-ups

- **Owner decision on Q1 and Q3.** If the owner wants old and new names in `CLIENT_RENAMED` details (Q1), add them in a fix commit and plan a `redact` operation for CR 15; `test_audit_log_holds_no_personal_data` must change. If the owner rejects `performed_by` on `Bank` (Q3), redesign how `Bank` learns the acting admin.
- **Rebase `feature/013-admin-audit-log` onto `main`** after CR-012 (`feature/012-idempotency-keys`) is merged, before opening the PR.
- **CR 14 (account closing):** write one `ACCOUNT_CLOSED` audit entry per closed account (not one per client) when closing a client's accounts.
- **N1:** add a comment to the named `GMT` zone case in `tests/test_audit.py` explaining that an unnamed `timezone(timedelta(0))` is the `datetime.UTC` singleton and would pass the `is UTC` check.
- **N2:** assert `response.status_code` before reading the body in the three "records the logged-in admin" tests in `tests/api/test_api_clients.py`.
- **N3:** optionally arrange the expected IDs in `test_audit_log_returns_admin_actions_newest_first` through a plain `new_uow()` read instead of `bank.audit_log()` (taste call).
- **N4:** decide whether `AuditEntry` (and `Transaction`) should check the runtime types of `performed_by`, `target_id` and `action` in `__post_init__`, or document that mypy is the guard.
- **N5:** if a database adapter is added later, enforce audit entry ID uniqueness with a primary key; concurrent in-memory commits don't check it (safe with `uuid4`).
- **N6:** re-wrap the new over-long lines in `docs/python-guide/07-testing.md` §7 and three `architecture.md` paragraphs to about 100 characters.
- **N7:** same as the Q1/Q3 follow-up above.
- **Guide update:** add a section on mutation checks (what they are, how this project uses them in plans and reviews) to `docs/python-guide/07-testing.md`.
- **From the plan (Q9, Q10):** a security-event log of failed or forbidden attempts; an endpoint that resolves a user ID to a username for the audit log view.
- `docs/project/architecture.md` was updated in this CR; no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator), 2026-12-13 20:17

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - `/implement-cr` (run under the owner's autopilot) moved the CR from `docs/project/inbox/13-admin-audit-log.md` to `request.md` unchanged (git records it as a rename).
  - `plan.md` and `notes.md` were copied fresh from `_template/`; `reviews/` created.
  - Branch `feature/013-admin-audit-log` was created from `feature/012-idempotency-keys` (commit c91b3ec), stacked on CR-012 as the owner asked, instead of from `main`.
  - The CR depends on CR 11 (Authentication and roles), which is Done. It does not mention CR 16; CR 16 (SQLite persistence) was dropped by the owner, and the CR text stays unchanged.
- **Decisions:** Stack the branch on `feature/012-idempotency-keys` rather than branching from `main` (owner's request).
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 20:28

- **Outcome:** `plan.md` revision 1 written; status Draft, ready for plan review.
- **What happened:**
  - Domain: new `src/banking/audit.py` with `AuditAction` (all six values from the CR), a frozen `AuditEntry` whose `details` is a read-only `MappingProxyType` copy, and `AuditLogPage`.
  - Storage: an append-only `AuditLogRepository` Protocol, `InMemoryAuditLogRepository`, and `uow.audit_log` on the Unit of Work.
  - Service: `Bank._audit` stages the entry in the same unit of work as the action (`create_client`, `rename_client`, `open_account`); atomicity is tested both ways (failing audit write stores nothing; failing action logs nothing).
  - API: `GET /api/v1/admin/audit-log` returns a paginated envelope `{items, total, limit, offset}` (limit 1 to 100, default 50; unknown parameters give 422).
  - Test plan includes mutation checks A to U.
- **Decisions:**
  - Q1 (flagged, departs from the CR's example): `details` never hold personal data, so `CLIENT_RENAMED` has empty details instead of old and new names. This keeps the log strictly append-only and makes CR 15 anonymisation trivial. The orchestrator asks the owner in the thread and continues on this default; the fallback (a `redact` operation in CR 15) is under Alternatives.
  - Q3 (flagged, changes `Bank`'s API, as agreed in CR 11): `performed_by: UUID` is required and keyword-only on `create_client` and `rename_client`.
  - Q2 and Q4 to Q11 take the architect's defaults (for example: only the three admin actions are logged, money operations and failed attempts are not; newest first with later-logged first on ties; the API shows `performed_by`).
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 20:33

- **Outcome:** Approved with changes: 0 Must-fix, 4 Should-fix, 8 Nice-to-know. Revision 2 by the architect is next.
- **What happened:**
  - The reviewer checked plan revision 1 against the code on the branch (CRs 01 to 12), `CLAUDE.md`, `architecture.md`, guide pages 06 to 09, and the later CRs 14 and 15.
  - A throwaway prototype confirmed the risky claims: `AuditEntry` immutability (frozen, slots, kw_only, `MappingProxyType` details) with its equality and hash behaviour; the UTC check (same rule as `Transaction`); newest-first ordering with ties later-first; the atomicity model (audit in its own unit of work after the action is caught only by the failing-audit fake, before it only by the failing-action fake); and the query model (`limit` / `offset` bounds and unknown parameters give 422, and a customer gets 403 before any 422).
  - Should-fix: **S1** mutation I can't be applied as written (`count()` has no page in scope); restate it as `Bank.audit_log` using `total=len(entries)`, and the total test must use more entries than `limit` (3 entries, `limit=2`). **S2** add mirror mutations B2, C2 and D2 so each action is mutation-tested in both directions, and note that `audit_log=0` in the `repr(storage)` strings is what makes those tests atomicity checks. **S3** add stale docs and docstrings to the plan: guide 09 §3 `create_client` example, the guide 06 mypy example (needs `performed_by`), `api-errors.md` (`forbidden` and `validation_error`), two `architecture.md` passages, and new `TypeError` / `ValueError` entries in the Raises sections of `create_client` and `rename_client`. **S4** make `test_audit_log_holds_no_personal_data` a parametrized single assert on `repr(page)`, including the username.
  - Nice-to-know: N1 a `MappingProxyType` hashes its underlying mapping since Python 3.12, so the comment needs rewording (`hash=False` is still needed); N2 ties are ordered by commit, not append; N3 a second form of offset drift; N4 lax mode accepts `?limit=1.0`; N5 add the audit-log route to the 403-before-422 test; N6 API tests see entries written by fixtures; N7 Q1 also overrides the CR 05 note, and dangling user IDs after CR 15 are fine; N8 smaller notes for later CRs and naming.
  - Q1 (no names in `details`) and Q3 (`performed_by` on `create_client` / `rename_client`) were asked of the owner in the thread and are still pending; work continues on the architect's defaults.
- **Decisions:** Apply S1 to S4 in revision 2 (wording and test-shape changes, no redesign). Proceed on the Q1 and Q3 defaults until the owner answers.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md)

### 4. Plan revision 2 (architect), 2026-12-13 20:36

- **Outcome:** `plan.md` revision 2 written; all four Should-fix and all eight Nice-to-know items from plan review 1 applied. Design unchanged.
- **What happened:**
  - **S1:** mutation I restated as `Bank.audit_log` using `total=len(entries)`; the total test arranges 3 entries with `limit=2`. New mutation I2 (`count` counts staged entries only), killed by the renamed `test_count_includes_committed_and_staged_entries`.
  - **S2:** mirror mutations B2, C2 and D2 added with their killing tests, so each audited action is mutation-tested in both directions; step 4 runs all six. Step 2 and Risks state that the exact `audit_log=0` strings in the `repr(storage)` assertions must stay.
  - **S3:** Changes by file and step 7 now list the stale docs and docstrings: guide 09 §3 `create_client` example, guide 06 §8 mypy example, `api-errors.md` (`forbidden`, `validation_error`), `architecture.md` around lines 339 and 348, and the `performed_by` `TypeError` and clock `ValueError` in the Raises sections of `create_client` / `rename_client`.
  - **S4:** `test_audit_log_holds_no_personal_data` is a single parametrized assertion on `repr(page)` (snippet in the plan); mutation N names its cases.
  - **N1 to N8:** `hash=False` comment and Reasoning §4 reworded (a `MappingProxyType` hashes its dict); ties ordered "later-stored first" (commit order), tests renamed; the skipped-entries form of offset drift added to Risks; lax `?limit=1.0` noted as accepted and kept out of the 422 list; a `?limit=0` audit-log case added to the 403-before-422 test; a fixtures note in step 6 and Risks; Q1 also names the CR 05 override, and the CR 15 note says a dangling `user_id` is intended; notes on future admin-creation endpoints, a CR 14 suggestion of one `ACCOUNT_CLOSED` entry per account, and the `entries` → `items` comment in `from_domain`.
- **Decisions:** Keep the design as in revision 1; Q1 and Q3 stay on the architect's defaults while the owner's answer is pending.
- **Artifacts:** [plan.md](plan.md) (Revision history row 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan approved (owner), 2026-12-13 20:36

- **Outcome:** Plan revision 2 approved (pre-approved under the owner's autopilot); status In progress.
- **What happened:**
  - No second plan review round was run. Plan review 1 had no Must-fix, and revision 2 applies only the reviewer's own concrete Should-fix and Nice-to-know items without design changes; the workflow allows up to 2 rounds, not a minimum.
  - Q1 (no names in the audit `details`) and Q3 (`performed_by` on `create_client` / `rename_client`, as agreed in CR 11) were put to the owner in the thread. No reply yet.
- **Decisions:** Skip a second review round (reason above). Implement on the Q1 and Q3 defaults; if the owner answers differently, that is recorded as a deviation.
- **Artifacts:** [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 6. Implementation (developer), 2026-12-13 20:51

- **Outcome:** All 8 plan steps done, test-first; 1065 tests pass (+81), 100% coverage (1657 statements, 262 branches); ruff, mypy (83 files), the release guard and the working-tree gitleaks scan are clean. Status stays In progress until code review starts.
- **What happened:**
  - Domain `src/banking/audit.py` (`AuditAction`, `AuditEntry`, `AuditLogPage`); `AuditLogRepository` Protocol, `InMemoryAuditLogRepository`, `uow.audit_log` and its storage, with 6 exact `repr` assertions updated.
  - `performed_by` added to `Bank.create_client` / `Bank.rename_client`; the client and admin routes pass `admin.id`. `Bank._audit` stages the entry last in `create_client`, `rename_client` and `open_account`.
  - `Bank.audit_log` with a `_require_page` check; `GET /api/v1/admin/audit-log` with its schemas in `src/banking/api/schemas/audit.py`.
  - Docs updated: `architecture.md` (including the commit wording), `api-errors.md`, guides 06, 07 and 09.
  - 27 mutations (A to U, I2, B2, C2, D2) were each caught by the tests, then reverted and checked with `cmp`.
- **Decisions:**
  - Deviation 1: the `dated_account` fixture now opens an empty account through the fixed-clock bank and then makes its 4 money operations through `dated_bank`. Reason: audit entries now read the clock, which shifted the fixture's dates. Guide 07 §7 updated to match.
  - Deviation 2: two audit-read tests moved from step 4 to step 5.
  - Minor: the exact `repr(storage)` strings end in `audit_log=1`; the 403-before-422 test is renamed and parametrized; a GMT zero-offset zone case was added; the client-route tests passed when first written, and mutation P pins them.
  - Q1 (no names in `details`) and Q3 (`performed_by` on `create_client` / `rename_client`): still waiting for the owner's reply; implemented on the plan defaults.
- **Artifacts:** New: `src/banking/audit.py`, `src/banking/in_memory/audit_log_repository.py`, `src/banking/api/schemas/audit.py`, `tests/test_audit.py`, `tests/in_memory/test_in_memory_audit_log_repository.py`. Changed (21 files, +1070 / -78 per `git diff --stat`): `src/banking/{__init__,bank,repositories,unit_of_work}.py`, `src/banking/in_memory/{__init__,unit_of_work}.py`, `src/banking/api/routes/{admin,clients}.py`, `tests/{helpers,test_bank,test_package}.py`, `tests/api/test_api_{admin,clients,main}.py`, `tests/in_memory/test_in_memory_unit_of_work.py`, `docs/project/{architecture,api-errors}.md`, `docs/python-guide/{06-pythonic-practices,07-testing,09-fastapi}.md`, `docs/project/features/README.md`.

### 7. Code review 1 (python-reviewer), 2026-12-13 20:55

- **Outcome:** Verdict **ready**: 0 Must-fix, 0 Should-fix, 7 Nice-to-know. No fix round needed.
- **What happened:**
  - Checks re-run: 1065 passed, 100% coverage (1657 statements, 262 branches); ruff check and format clean; mypy strict clean (83 files, also `--no-incremental`); gitleaks working-tree scan and a manual grep for private data clean.
  - The reviewer re-ran 23 mutations independently on a throwaway copy of `src/` and `tests/` (A, B, B2, C, C2, D, D2, E, F, G, I, I2, J, K, L, M, N, P, Q, R, S, T, U); all were killed, each atomicity mutation by exactly the test the plan names.
  - All focus areas hold: atomicity in both directions, append-only storage, ordering/ties/paging, `AuditEntry` immutability, no personal data, `performed_by` at every call site, admin-only access, the private-data rule.
  - All plan deviations (the `dated_account` fixture, two tests moved to step 5, `audit_log=1` repr strings, the renamed 403-before-422 test, the named GMT zone, the `architecture.md` commit wording) judged justified; no undocumented deviations.
  - Nice-to-know N1 to N7: comment the named GMT zone; check status codes first in the three API "records the admin" tests; arrange expected IDs without `bank.audit_log()`; dataclasses don't type-check at runtime; concurrent commits aren't a uniqueness check; re-wrap long doc lines; Q1/Q3 still open.
- **Decisions:** Nice-to-know N1 to N7 become follow-ups rather than a fix round. `git status` / `git diff --stat` unchanged since implementation (21 tracked files, +1070 / -78, plus 5 new source/test files).
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 8. Commit approved (owner), 2026-12-13 20:55

- **Outcome:** Commit approved (pre-approved under the owner's autopilot); status Done.
- **What happened:**
  - Commit message: `feat: add admin audit log (CR-013)` on `feature/013-admin-audit-log`, stacked on c91b3ec (CR-012).
  - Q1 (no names in `details`) and Q3 (`performed_by` on `create_client` / `rename_client`) are still pending with the owner.
  - Summary sections above filled in before the commit, so this record ships with the code.
- **Decisions:** Commit on the Q1 and Q3 defaults; if the owner disagrees, a follow-up fix commit changes them.
- **Artifacts:** [notes.md](notes.md), [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md), [reviews/code-review-1.md](reviews/code-review-1.md)
