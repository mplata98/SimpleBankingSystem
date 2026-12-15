# Notes for CR-016: SQLite persistence

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: none (dropped before planning) · Reviews: none

## Summary

> Drop record. CR 16 was later revived and implemented: see
> [Revival summary](#revival-summary-implemented-2026-12-15).

- **Status:** Dropped
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `docs: drop SQLite persistence (CR-016) from version 1.0.0`, its own commit on
  `feature/005-bank-clients-and-accounts`, before the CR 05 work

The owner dropped this CR before any planning: no plan, no reviews, no code. CR 16 would have
added SQLAlchemy 2.0 async (SQLite) implementations of every repository. It is removed from the
version 1.0.0 scope because, in the owner's words, "the app is feature complete without SQL db".
The CR is kept here unchanged as a record.

## What changed

No application code or tests changed for this feature. Documentation and tooling edits that
remove the promise of CR 16:

| File | Change |
| --- | --- |
| `docs/project/inbox/16-sqlite-persistence.md` → [request.md](request.md) | CR moved unchanged into this feature folder, kept as a record |
| `docs/project/features/016-sqlite-persistence/notes.md` | This record (drop reason and decisions) |
| `docs/project/features/README.md` | Backlog row 016 added with status Dropped |
| `scripts/release_guard.py` | `V1_CR_COUNT` 16 → 15, at the owner's request; comment records the drop |
| `docs/project/inbox/README.md` | Row 16 removed from the 1.0.0 table; note added that CR 16 was dropped, linking here |
| `docs/project/architecture.md` | Roadmap now lists 15 CRs; SQLite moved to the "Later list"; references to "SQLite (CR 16)" reworded as "a database adapter, if one is ever added" |
| `docs/python-guide/06-pythonic-practices.md` | One line no longer refers to CR 16 |
| `src/banking/repositories.py` | Comment only: no longer promises CR 16 |
| `src/banking/in_memory/client_repository.py` | Comment only: no longer promises CR 16 |
| `tests/conftest.py` | Comments only: no longer promise CR 16 |

## Decisions and deviations from the plan

There was no plan. Decisions made when dropping (by the owner, or by the orchestrator carrying out
the owner's instruction):

- **Dropped from 1.0.0 (owner).** The app is feature complete without a database; persistence
  stays in-memory only.
- **Folder numbered 016, not the next free number (orchestrator).** Feature numbers keep matching
  CR numbers, so the gap is avoided and the record is easy to find.
- **CR kept, not deleted (orchestrator).** Follows the transparent-process rule: dropped features
  are committed and never removed.
- **`V1_CR_COUNT` changed 16 → 15 (owner's request).** CLAUDE.md allows only the owner to change
  it, for example when a CR is dropped; this is that case.
- **Docs and comments updated (orchestrator).** `architecture.md`, the inbox README, python-guide
  page 06 and three code comments no longer promise CR 16.
- **Historical records left unchanged (orchestrator).** Plans, reviews and notes of features
  001-004 still mention CR 16; they are a record of what was known at the time and are not
  rewritten.

## Review outcome

None: the CR was dropped before planning, so there were no plan or code reviews.

## Tests

None: no code was written. The three edits under `src/` and `tests/` are comments only.
pytest / ruff / mypy results for this drop: Not recorded.

## Lessons learned

- **Dropping a feature is part of the workflow, and the record is kept.** See
  [Claude guide 05, Everything is committed](../../../claude-guide/05-feature-workflow.md#everything-is-committed).
- **The release guard ties the version to the CR count.** Dropping a CR means the owner adjusts
  `V1_CR_COUNT`, so 1.0.0 is not blocked by a CR that will never be done (CLAUDE.md, Git section).
- **Repository Protocols keep the storage choice open.** Because `Bank` only depends on the async
  Protocols, a database adapter can still be added later without changing `Bank`; see
  `docs/project/architecture.md` (Sync core, async shell).

## Follow-ups

These earlier follow-ups pointed to CR 16 and are now **unscheduled**. Each could become a new CR
if persistence is ever added:

- Add a way to rebuild an `Account` from storage (restore balance and state without replaying
  operations).
- Make `id` a keyword-only parameter of `Client.__init__`, so a stored client can be recreated
  with its existing ID.
- Add a `check_active` guard where a rebuilt object needs it.
- Consider ID-based equality (`__eq__` / `__hash__` on `id`) for entities such as `Client`, if
  objects loaded twice from storage must compare equal.
- Optional: a new CR for SQLite persistence (SQLAlchemy 2.0 async), now on the "Later list" in
  `docs/project/architecture.md`.

## Revival summary (implemented, 2026-12-15)

> The sections above record the **drop** (2026-12-13) and are kept unchanged. This section
> records the **revived** work (log entries 2 to 11). It is the current state of the feature.

### Summary

- **Status:** Done
- **Revived / finished:** 2026-12-14 / 2026-12-15
- **Commit:** `feat: add SQLite persistence (CR-016)` on `feature/016-sqlite-persistence`,
  stacked on `129ae3b` (CR 15); hash not known when this was written.
- **Plan:** [plan.md](plan.md) (revision 3, Approved) · **Reviews:**
  [plan review 1](reviews/plan-review-1.md), [plan review 2](reviews/plan-review-2.md),
  [code review 1](reviews/code-review-1.md)

Data can now be kept in a SQLite file. A new package `src/banking/sqlite/` implements the six
repository Protocols and the `UnitOfWork` on the SQLAlchemy 2.1 async ORM with `aiosqlite`; each
unit of work is one database transaction started with `BEGIN IMMEDIATE`, with `version` columns as
an optimistic check. One optional setting, `BANKING_DATABASE_URL`, chooses the backend (unset
means in-memory, as before), and `Bank` is unchanged. The repository and unit-of-work contract
tests now live in `tests/shared/` and run against both backends.

### What changed

New files (untracked before the commit):

| File | Change |
| --- | --- |
| `src/banking/sqlite/__init__.py` | Package; `__all__` exports the repositories, unit of work and database helpers, not the row models |
| `src/banking/sqlite/models.py` | Row models on a declarative `Base` with `type_annotation_map`; `version_id_col` on clients, accounts and users |
| `src/banking/sqlite/types.py` | `DecimalText` (exact money as text) and `UtcDateTime` (UTC-aware timestamps) `TypeDecorator`s |
| `src/banking/sqlite/database.py` | `require_sqlite_url`, `create_sqlite_engine` (`hide_parameters=True`, WAL, busy timeout, `BEGIN IMMEDIATE`), `create_schema` with the `PRAGMA user_version` guard |
| `src/banking/sqlite/{client,account,transaction,user,idempotency,audit_log}_repository.py` | The six SQLite repositories |
| `src/banking/sqlite/unit_of_work.py` | `SqliteUnitOfWork`: one session, one transaction |
| `tests/shared/test_shared_*.py` (7 modules) | Contract tests moved from `tests/in_memory/`, run `[memory]` and `[sqlite]` |
| `tests/sqlite/test_sqlite_{types,database,unit_of_work,concurrency,bank}.py` | SQLite-only tests: types, schema and engine, unit of work, stale data and races, `Bank` end to end with restart |
| `docs/python-guide/10-sqlalchemy.md` | New guide page: SQLAlchemy for this project, mapped to JPA |
| `docs/project/features/016-sqlite-persistence/plan.md`, `reviews/` | Plan and the three review reports |

Changed files:

| File | Change |
| --- | --- |
| `src/banking/client.py`, `account.py`, `user.py` | Keyword-only `id=` and a `restore()` class method with invariant checks, to rebuild objects from rows |
| `src/banking/transaction.py` | `check_period_bounds()` moved here; `balance_after` must be in the amount's currency |
| `src/banking/repositories.py` | Docs and comments for two implementations |
| `src/banking/in_memory/client_repository.py`, `transaction_repository.py` | Use the shared period check; comment updates |
| `src/banking/api/settings.py` | Optional `BANKING_DATABASE_URL`, validated by `require_sqlite_url`; empty value rejected |
| `src/banking/api/main.py` | Lifespan opens storage, creates the schema, ensures the first admin (hashing only when it creates it), disposes the engine |
| `pyproject.toml` | Dependencies `sqlalchemy[asyncio]>=2.1`, `aiosqlite>=0.22` |
| `.gitignore` | SQLite files (`*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal`) |
| `tests/conftest.py`, `tests/helpers.py` | Parametrized `backend_uow` fixture, SQLite engine fixtures, shared helpers |
| `tests/in_memory/test_in_memory_*.py` (7 modules) | Shrunk to in-memory-only tests; the contract tests moved to `tests/shared/` |
| `tests/test_client.py`, `test_account.py`, `test_user.py`, `test_transaction.py` | Tests for `restore()`, `id=` and the new transaction invariant |
| `tests/api/test_api_main.py`, `test_api_settings.py` | Lifespan tests on both backends; database URL settings tests |
| `docs/project/architecture.md` | SQLite adapter design, schema, concurrency table, lock invariant 3; CR 16 marked as revived |
| `docs/project/development.md` | How to run with a SQLite file, what gets created, the empty-URL rule |
| `docs/project/inbox/README.md` | Note that CR 16 was revived on 2026-12-14 as a post-1.0.0 CR |
| `README.md`, `docs/python-guide/README.md` | Link to guide page 10 |
| `docs/python-guide/05-caches-and-gitignore.md` | The new `.gitignore` entries |
| `docs/python-guide/07-testing.md` | Contract tests across two implementations; `monkeypatch` as a call-counting spy |
| `docs/python-guide/08-async.md` | Locks versus database transactions; lock invariant 3; `SqliteUnitOfWork` as the same protocol over a real session |
| `docs/python-guide/09-fastapi.md` | Navigation footer links on to page 10 |
| `docs/project/features/016-sqlite-persistence/notes.md`, `../README.md` | This record and the backlog row |

`src/banking/bank.py` and `scripts/release_guard.py` are unchanged.

### Decisions and deviations from the plan

Plan decisions (defaults for the owner questions; owner answers: Not recorded):

- **Q1:** post-1.0.0; `V1_CR_COUNT` stays 15 and CR 16 is not in the inbox README's 1.0.0 table.
- **Q2:** no Alembic yet; `create_all` plus a `PRAGMA user_version` guard that refuses a database
  with another schema version.
- **Q4:** in-memory stays the default backend.
- **Q6:** `StaleDataError` propagates as a 500 (a broken invariant with one process).
- **Q8:** the first admin is created only if missing; an existing admin is kept and the password
  setting does not rotate it; a customer with the admin name stops startup.
- **Other plan choices:** no foreign keys (Q5); money as text (Q12); WAL (Q11); SQLAlchemy 2.1
  (Q10); only the repository and unit-of-work contract tests run on both backends, plus a SQLite
  `Bank` suite (Q7); `BEGIN IMMEDIATE` on every unit of work; lock invariant 3 (no `asyncio` lock
  awaited and no second unit of work opened while a unit of work is open).

Process decisions:

- **Revision 3 as a binding note (orchestrator).** After two plan review rounds, the review-2
  fixes were added to the plan as a "Revision 3 changes" note instead of a third architect round.
- **No second code review round.** No Must-fix; the fixes were small and verified.

Deviations during implementation (all judged justified in code review 1):

1. Versioned repositories keep the rows they read (`_rows` / `_keep`), because SQLAlchemy's
   identity map holds unchanged rows only weakly; without this the version check could never fire.
   The plan had assumed Hibernate-like semantics.
2. `restore()` and `id=` on `Account` and `User` too, with invariant checks (already implied by
   the plan's Q9).
3. `UtcDateTime` raises `TypeError` for values that are not datetimes.
4. `type_annotation_map` set on `Base`.
5. Extra temporary `memory_only` marks during step 8; all removed afterwards.
6. `banking.sqlite.__all__` excludes the row models.
7. `__repr__` on the repositories, without row data.
8. `SqliteUnitOfWork.__aexit__` raises `RuntimeError` when called without `__aenter__`.
9. Extra tests beyond the plan (three added because mutations survived).
10. `bank.py` compared against `HEAD`, not `main`, because local `main` predates CRs 05 to 15.
11. Guide page 05 also updated.
12. (Review fixes) The empty-URL test is its own test, not a parametrize case, because the
    invalid-URL test checks the URL is not echoed and `""` is in every string.
13. (Review fixes) The user stale-data test is a third separate test, not a parametrization over
    the three row types.
14. An empty `BANKING_DATABASE_URL` is rejected, not treated as unset (fail loud instead of losing
    data at restart); owner confirmation: Not recorded.

### Review outcome

Plan review 1 (Approved with changes):

- **M1** error messages would show bound parameters (password hashes, names): fixed with
  `hide_parameters=True`, a test and a mutation check.
- **S1** `users.delete` must flush: fixed, with a test.
- **S2** audit `details` stored as `dict(...)`: fixed, with a round-trip test.
- **S3** switch shared tests one module at a time: done through a temporary `memory_only` marker.
- **S4** version numbers corrected. **S5** `Client.restore` rejects `ANONYMISED` with another
  name: fixed, with tests.

Plan review 2 (Approved with changes):

- **S1** step 8 could not be green at first: `NotImplementedError` placeholders in
  `SqliteUnitOfWork`, per-test marks, deselection through `item.callspec.params` (binding note).
- **S2** patch `banking.api.main.hash_password`, not the security module (binding note); guide 07
  sentence added.

Code review 1 (ready):

- **S1** no stale-data test for `UserRow`: added
  `test_user_update_after_a_concurrent_change_raises_stale_data_error`; the reviewer's mutation now
  fails it directly.
- **S2** empty URL untested and undocumented: added
  `test_empty_database_url_is_rejected_not_read_as_unset` and a sentence in `development.md`.
- **N5** typo fixed. N1 to N4 left as follow-ups; N6 and N7 needed no action.

### Tests

- 1544 tests pass (1260 before this CR); coverage 100% (statement count after the fixes: Not
  recorded; 2401 statements and 434 branches at code review 1).
- ruff check and format, mypy (strict), the release guard (`V1_CR_COUNT = 15`), pip-audit and
  gitleaks are clean.
- Mutation checks: 27 at implementation (25 killed, 2 equivalent survivors predicted by the plan;
  3 more survived at first and got tests), plus the reviewer's `_keep` mutation, now killed by
  the user stale-data test.

### Lessons learned

- **Keep the domain unmapped; rebuild objects with `restore()`.** Row models are separate
  classes, and a row is validated like any other input.
  [10 §2](../../../python-guide/10-sqlalchemy.md#2-keep-the-domain-unmapped)
- **Typed table declarations.** `Mapped[]`, `mapped_column()` and `type_annotation_map`.
  [10 §3](../../../python-guide/10-sqlalchemy.md#3-declaring-tables-with-mapped)
- **SQLAlchemy is not Hibernate: the identity map is weak, and INSERTs flush before DELETEs.**
  This caused deviation 1 and plan review 1 S1.
  [10 §4](../../../python-guide/10-sqlalchemy.md#4-the-session-autoflush-the-identity-map-and-flush-order)
- **Custom column types** for exact money and UTC timestamps; their errors arrive wrapped in
  `StatementError`. [10 §5](../../../python-guide/10-sqlalchemy.md#5-custom-column-types-typedecorator)
- **SQLite transactions from Python:** `BEGIN IMMEDIATE`, WAL, the busy timeout, and
  `hide_parameters=True` to keep personal data out of logs.
  [10 §6](../../../python-guide/10-sqlalchemy.md#6-sqlite-transactions-from-python)
- **Schema: `create_all` now, Alembic later**, with a `user_version` guard.
  [10 §7](../../../python-guide/10-sqlalchemy.md#7-the-schema-create_all-now-alembic-later)
- **Contract tests: one suite, two implementations**, through a parametrized fixture.
  [07 §6 contract tests](../../../python-guide/07-testing.md#contract-tests-one-test-several-implementations),
  [10 §8](../../../python-guide/10-sqlalchemy.md#8-testing-two-implementations-with-one-test-suite)
- **Patch where a name is looked up, and `monkeypatch` as a spy** (plan review 2 S2).
  [07 §7 mocks](../../../python-guide/07-testing.md#7-mocks-and-test-doubles)
- **Locks versus database transactions, and lock invariant 3.**
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks)
- **Storage in the lifespan and settings from the environment.** The guide pages were not
  extended for the storage setting; the existing sections apply.
  [09 §5 lifespan](../../../python-guide/09-fastapi.md#5-startup-and-shutdown-lifespan),
  [09 settings](../../../python-guide/09-fastapi.md#settings-from-the-environment)
- **Protocols paid off: a second backend without changing `Bank`.**
  [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol)
- **Mutation checks find missing tests**, as with the reviewer's `_keep` mutation that passed only
  by chance. Not covered in the guide yet: see follow-ups.
- **A dropped feature can be revived without rewriting its record** (AI workflow).
  [Claude guide 05, Everything is committed](../../../claude-guide/05-feature-workflow.md#everything-is-committed)
- **Fail loud on an empty setting** rather than silently changing behaviour (code review 1 S2).
  `development.md` documents the rule; the guide has no general section on it yet.

### Follow-ups

- **Owner answers:** confirm or change the plan defaults for Q1 (1.0.0 scope; only the owner
  may change `V1_CR_COUNT`), Q2 (Alembic now or later), Q4 (default backend), Q6
  (`StaleDataError` as a 500), Q8 (ensure the first admin) and the empty-URL rejection.
- **N1:** consider the session-level `strong_reference_session` recipe instead of the per-repository
  `_rows` / `_keep` dictionaries.
- **N2:** decide whether `require_sqlite_url` should refuse `?mode=ro` URLs.
- **N3:** make `create_schema` refuse a non-empty database that was never stamped
  (`user_version = 0`).
- **N4:** review the connection pool size against the busy timeout under load.
- **Alembic:** introduce Alembic migrations as their own CR at the first schema change.
- **409 for `StaleDataError`:** add a `ConcurrentUpdateError` mapped to 409 ("retry") when
  multiple instances (or PostgreSQL) arrive.
- **Rebase the stack onto `main`:** this branch is stacked on CR 15, and local `main` predates
  CRs 05 to 15.
- **Guide:** add a section on mutation testing (python-guide 07) and on failing loud for empty
  settings (python-guide 09, Settings from the environment).
- **Release guard comment:** `scripts/release_guard.py` still says only that CR 16 was dropped;
  the owner may want it to mention the revival (comment only; `V1_CR_COUNT` unchanged).
- `docs/project/architecture.md` was updated in this CR; no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Dropped (owner), 2026-12-13 00:04

- **Outcome:** CR 16 dropped from the development list and from version 1.0.0 before planning.
- **What happened:**
  - Owner, 2026-12-13: "Drop SQL lite CR from development list and 1.0.0 requirements" and
    "Like said before do not implement the last cr. the app is feature complete without SQL db".
  - CR moved unchanged from `docs/project/inbox/16-sqlite-persistence.md` to this folder as
    `request.md`.
  - `V1_CR_COUNT` in `scripts/release_guard.py` changed 16 → 15 (git diff confirms).
  - `architecture.md`, inbox README, python-guide 06 and comments in `repositories.py`,
    `in_memory/client_repository.py` and `tests/conftest.py` no longer promise CR 16
    (`git diff --stat` of tracked files: 7 files, 24 insertions, 17 deletions).
- **Decisions:** Folder numbered 016 so feature numbers match CR numbers; CR kept as a record;
  historical records of 001-004 left unchanged; follow-ups that pointed to CR 16 now unscheduled.
- **Artifacts:** [request.md](request.md), `scripts/release_guard.py`,
  `docs/project/architecture.md`, `docs/project/inbox/README.md`,
  `docs/python-guide/06-pythonic-practices.md`, `src/banking/repositories.py`,
  `src/banking/in_memory/client_repository.py`, `tests/conftest.py`

## Revival (2026-12-14)

> The drop record above (Summary through log entry 1) is kept unchanged. CR 16 was dropped on
> 2026-12-13 (see [entry 1](#1-dropped-owner-2026-12-13-0004)); on 2026-12-14 the owner asked for
> it to be implemented after all. The entries below record the revived work. The summary
> sections above describe the drop and will be supplemented, not rewritten, when this work ends.

### 2. Feature revived (orchestrator, /implement-cr on the owner's request), 2026-12-14 17:14

- **Outcome:** CR 16 revived and moved back into the workflow; planning starts next.
- **What happened:**
  - Owner, 2026-12-14: "Run implementation of CR 16".
  - All 15 v1.0.0 CRs (001-015) are Done and committed; the latest is
    `129ae3b feat: add hard close that anonymises a closed client (CR-015)`.
  - Branch `feature/016-sqlite-persistence` created from `feature/015-hard-close` at `129ae3b`,
    stacked like the earlier features (`git log` confirms `HEAD` is `129ae3b`).
  - [plan.md](plan.md) and [reviews/README.md](reviews/README.md) added from the template; the
    plan is still the unfilled template. `git status` shows only these two as untracked; no
    tracked files changed.
  - [request.md](request.md) is unchanged from the drop.
- **Decisions:**
  - `V1_CR_COUNT` in `scripts/release_guard.py` stays at 15 (confirmed) and the release guard is
    untouched. Only the owner may change it.
  - Whether CR 16 rejoins the 1.0.0 scope is the owner's call. Until they decide, it is treated
    as a post-1.0.0 feature.
  - The drop record is kept as history, following the transparent-process rule; the drop-time
    edits (architecture "Later list", inbox README, comments) are not reverted by this step.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template),
  [reviews/README.md](reviews/README.md)

### 3. Plan (architect), 2026-12-14 17:29

- **Outcome:** [plan.md](plan.md) revision 1 written, status **Draft**; ready for plan review.
- **What happened:**
  - New `src/banking/sqlite/` package planned: row models (`models.py`), storage types
    (`types.py`: `DecimalText` for money, `UtcDateTime` for timestamps), engine and transactions
    (`database.py`), six repositories and `SqliteUnitOfWork`.
  - Concurrency on SQLite: every unit of work starts with `BEGIN IMMEDIATE` (via the aiosqlite
    event recipe), WAL journal mode, a 5 s busy timeout, and `version` columns for optimistic
    checks. The existing `asyncio` locks are kept; the plan's lock table explains what each one
    still guarantees and what the database now enforces.
  - Domain additions: keyword-only `id=None` and a `restore()` class method on `Client`,
    `Account` and `User`; `check_period_bounds()` moves into `transaction.py`; `Transaction`
    gains a `balance_after` currency invariant.
  - Composition: one optional setting, `BANKING_DATABASE_URL` (unset means in-memory); the
    lifespan opens storage, ensures the first admin and disposes the engine on shutdown.
  - Tests: contract tests move from `tests/in_memory/` to `tests/shared/` and run on both
    backends through a parametrized `backend_uow` fixture; new SQLite-only tests for types,
    schema, unit of work, concurrency and `Bank` end to end; mutation checks listed.
  - New dependencies `sqlalchemy[asyncio]>=2.1` and `aiosqlite>=0.22`. Docs planned:
    `architecture.md`, `development.md`, inbox README, a new python-guide page
    `10-sqlalchemy.md`, and updates to guide pages 07 and 08.
  - `git status`: `plan.md` and `reviews/` untracked; tracked changes only in `notes.md` and
    the backlog README (`git diff --stat`: 2 files, docs only). No code changed yet.
- **Decisions:**
  - `bank.py` stays unchanged (to be checked in code review with `git diff main -- src/banking/bank.py`).
  - New lock **invariant 3**: while a unit of work is open, never await an `asyncio` lock and
    never open a second unit of work in the same task (a nested unit of work would deadlock on
    `BEGIN IMMEDIATE` until the busy timeout).
  - No foreign keys (Q5): repositories don't check references, `Bank` does; unique and primary
    keys are used where the contract has matching rules.
  - Money stored as text (Q12), WAL (Q11), SQLAlchemy 2.1 (Q10), only repository and unit-of-work
    contract tests run on both backends, not the whole suite (Q7).
  - Defaults proposed for the owner questions:
    - Q1: post-1.0.0; `V1_CR_COUNT` stays 15. The release guard blocks a 1.0.0 release while
      row 016 is open, so release 1.0.0 before this branch merges or after CR 16 is Done.
    - Q2: no Alembic yet; `create_all` plus a `PRAGMA user_version` guard that refuses a
      database with another schema version. Alembic comes with the first schema change.
    - Q4: in-memory remains the default backend.
    - Q6: `StaleDataError` propagates as a 500 (signals a broken invariant).
    - Q8: the first admin is created only if missing; an existing admin is kept (the password
      setting does not rotate it); a customer holding the admin name stops startup.
  - Owner answers: Not recorded yet (pending plan approval).
- **Artifacts:** [plan.md](plan.md)

### 4. Plan review 1 (python-reviewer), 2026-12-15 09:54

- **Outcome:** **Approved with changes** for [plan.md](plan.md) revision 1: 1 Must-fix, 5 Should-fix,
  9 Nice-to-know. Next: architect revision 2.
- **What happened:**
  - The reviewer checked the plan's risky claims in a throwaway prototype outside the repository
    (SQLAlchemy 2.1.10, aiosqlite 0.22.1). It confirmed `BEGIN IMMEDIATE` through the `begin`
    event, WAL on every connection, the busy timeout, and `version` columns raising
    `StaleDataError`, also for the two-row flush of a transfer. It also confirmed exact `Decimal`
    and UTC round trips. A nested unit of work fails with `database is locked` after about 5 s
    instead of hanging, and the event loop keeps running meanwhile. `pip-audit` found no known
    vulnerabilities.
  - **M1:** SQLAlchemy error messages include the bound parameters, so password hashes and
    client names would reach the server logs. Fix: `hide_parameters=True` on the engine, a
    test (`test_database_errors_do_not_show_parameters`) and a matching mutation check.
  - **S1:** `users.delete` must flush. SQLAlchemy runs INSERTs before DELETEs in one flush, so
    re-adding a freed username only works today because `add` happens to run a select first.
  - **S2:** convert audit `details` with `dict()` before storing it, because a `MappingProxyType`
    is not JSON serialisable.
  - **S3:** switch the shared tests to SQLite one module at a time (for example with a
    `memory_only` marker), instead of leaving the suite red through steps 8a to 8f.
  - **S4:** fix the out-of-date version numbers (SQLAlchemy 2.1.10 / 2.0.59, Alembic 1.20.1).
  - **S5:** `Client.restore` must reject `ANONYMISED` status when the name is not
    `ANONYMISED_CLIENT_NAME`.
  - Nice-to-know N1 to N9 cover: `version` needs `mapped_column()`; `TypeDecorator` errors
    arrive wrapped in `StatementError`; "deadlock" should read "timeout" in Risks; the version
    only goes up when a value changes; no `type: ignore` is needed; how the stale-data test
    reaches the session; `*.db-journal` in `.gitignore`; "requires Python >= 3.12"; and hashing
    the admin password only when the admin is created.
  - The reviewer confirmed that `V1_CR_COUNT` is still 15 and the plan contains no private data.
  - `git status`: `plan.md` and `reviews/` are untracked. Tracked changes are only in `notes.md`
    and the backlog README (`git diff --stat`: 2 files, docs only). No code has changed.
- **Decisions:** None by the owner. The reviewer found that the architecture, the
  acceptance-criteria mapping, the concurrency design and the test plan need no rework. The
  architect is to apply M1 and S1 to S5 in revision 2.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md)

### 5. Plan revision 2 (architect), 2026-12-15 09:58

- **Outcome:** [plan.md](plan.md) revision 2 resolves every finding of plan review 1; status
  back to **Draft**. Next: plan review 2, required because review 1 had a Must-fix.
- **What happened:**
  - **M1:** the engine uses `hide_parameters=True`. Added `test_database_errors_do_not_show_parameters`,
    a mutation check, a constraint row in the test plan and a Risks bullet warning against `echo`.
  - **S1:** `users.delete` flushes explicitly. Added
    `test_delete_flushes_so_the_username_is_free_at_once` and a mutation check.
  - **S2:** audit `details` are stored as `dict(entry.details)`. Added the shared test
    `test_entry_with_details_round_trips` and a mutation check.
  - **S3:** step 8 switches the shared test modules to SQLite one at a time (8a to 8f) through a
    temporary `memory_only` marker and a conftest hook. The marker is registered in
    `pyproject.toml` meanwhile and removed in 8f.
  - **S4:** versions corrected to SQLAlchemy 2.1.10 (2.0.59 for the 2.0 line), aiosqlite 0.22.1
    and Alembic 1.20.1; PyPI sources added. **S5:** `Client.restore` rejects `ANONYMISED` status
    with any other name than `ANONYMISED_CLIENT_NAME`, with two tests and a mutation check.
  - **N1 to N9** applied: `version: Mapped[int] = mapped_column()`; `TypeDecorator` errors noted
    as `StatementError`; "deadlock" now reads "fails with a timeout"; a version moves only on a
    real value change; no `type: ignore`; the stale-data test procedure spelled out;
    `*.db-journal` in `.gitignore`; "requires Python >= 3.12"; and (N9) `_ensure_admin` hashes the
    admin password only when it creates the admin, with
    `test_lifespan_restart_does_not_hash_the_admin_password` and a mutation check.
  - `git status`: `plan.md` and `reviews/` still untracked; tracked changes only in `notes.md`
    and the backlog README (`git diff --stat`: 2 files, docs only). No code has changed.
- **Decisions:** Every review finding accepted; the plan records no disagreement with the
  review. Owner questions Q1 (post-1.0.0, `V1_CR_COUNT` stays 15), Q2 (`create_all` plus a
  `PRAGMA user_version` guard), Q4 (in-memory default), Q6 (`StaleDataError` becomes a 500) and
  Q8 ("ensure" the first admin) are unchanged; owner answers still Not recorded.
- **Artifacts:** [plan.md](plan.md) (revision history row 2),
  [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 6. Plan review 2 (python-reviewer), 2026-12-15 10:01

- **Outcome:** **Approved with changes** for [plan.md](plan.md) revision 2: no Must-fix,
  2 Should-fix, 5 Nice-to-know.
- **What happened:**
  - Every round-1 item was confirmed resolved, M1 included. The reviewer also checked that
    `hide_parameters=True` hides the values in a `StatementError` raised from a `TypeDecorator`,
    so the N2 path doesn't leak. The N6 stale-data procedure was checked in the throwaway
    prototype and works as written.
  - **S1:** the step-8 sequence (round-1 S3) could not be green at its first sub-steps. Fix:
    `SqliteUnitOfWork` gets temporary properties that raise `NotImplementedError` until each
    `Sqlite*Repository` exists, so mypy stays green. The unit-of-work tests are marked
    `memory_only` one by one, not as a whole module. The conftest hook deselects `[sqlite]` items
    through `item.callspec.params`.
  - **S2:** the N9 test must patch `banking.api.main.hash_password` (where `main.py` looks it up),
    not `banking.api.security.hash_password`. Otherwise the cached dummy hash from `warm_up()`
    makes the test depend on test order. Guide 07 §7 also gets a sentence on using `monkeypatch`
    as a call-counting spy.
  - Nice-to-know: a fixture-level skip is a simpler alternative to the hook; use distinctive
    values in the M1 test; add the SQLite classes to the `has_no_update_or_delete` params in 8c
    and 8f; every new lifespan test uses `clean_environment`.
  - `git status`: `plan.md` and `reviews/` are untracked. Tracked changes are only in `notes.md`
    and the backlog README (`git diff --stat`: 2 files, docs only). No code has changed.
- **Decisions:** None by the owner. The reviewer judged that neither Should-fix needs another
  plan round, because each needs only a few lines of plan text.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md)

### 7. Plan approved (owner, under the standing autopilot pre-approval), 2026-12-15 10:01

- **Outcome:** Plan **Approved** (revision 3). Next: implementation by the developer.
- **What happened:**
  - The owner asked "Run implementation of CR 16". This step runs under the owner's standing
    autopilot pre-approval.
  - The 2-round plan review limit was reached. So the orchestrator, not the architect, added a
    binding "Revision 3 changes" note at the top of Implementation steps (S1, S2 and the
    review-2 Nice-to-know items) and revision history row 3, and set the plan status to Approved.
    CR 11 and CR 12 set the precedent.
  - Owner questions Q1, Q2, Q4, Q6 and Q8 were posted in the thread. There is no reply yet.
- **Decisions:**
  - Apply the review-2 fixes as a binding note instead of a third architect round, because the
    review limit is 2 rounds.
  - Continue on the plan's defaults for the open questions until the owner answers: Q1
    (post-1.0.0, `V1_CR_COUNT` stays 15), Q2 (`create_all` plus a `PRAGMA user_version` guard),
    Q4 (in-memory default), Q6 (`StaleDataError` becomes a 500), Q8 ("ensure" the first admin).
    Owner answers: Not recorded.
- **Artifacts:** [plan.md](plan.md) ("Revision 3 changes" note, revision history row 3),
  [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 8. Implementation (developer), 2026-12-15 10:33

- **Outcome:** All 14 plan steps done. 1542 tests pass (up from 1260), 100% coverage
  (2401 statements, 434 branches); ruff, mypy (106 files), gitleaks, pip-audit and the release
  guard are clean. Next: code review 1.
- **What happened:**
  - New package `src/banking/sqlite/`: `models.py`, `types.py`, `database.py`, six repositories
    (`account`, `audit_log`, `client`, `idempotency`, `transaction`, `user`) and
    `unit_of_work.py`.
  - Contract tests moved from `tests/in_memory/` into `tests/shared/` (7 modules, run on both
    backends); new SQLite-only tests in `tests/sqlite/` (`types`, `database`, `unit_of_work`,
    `concurrency`, `bank`). The `tests/in_memory/` modules shrank accordingly.
  - Domain: `restore()` and keyword-only `id=` on `Client`, `Account` and `User`;
    `transaction.py` gained `check_period_bounds()` and the `balance_after` currency invariant.
    Composition: `api/settings.py` (`BANKING_DATABASE_URL`) and `api/main.py` (lifespan opens
    storage, ensures the first admin, disposes the engine).
  - Dependencies: `sqlalchemy[asyncio]>=2.1` and `aiosqlite>=0.22` in `pyproject.toml`;
    installed SQLAlchemy 2.1.10, aiosqlite 0.22.1, greenlet 3.5.6. Suite time 24.7 s (was about
    19.6 s).
  - Mutation checks: 27 run, 25 killed, 2 equivalent survivors predicted by the plan (`seq` in
    `ORDER BY`; the redaction `!=` filter). 3 more survived at first because tests were missing;
    a test was added for each.
  - Docs: `architecture.md`, `development.md`, inbox README, root `README.md`, new guide page
    `docs/python-guide/10-sqlalchemy.md`, guide pages 05, 07, 08, 09 and the guide README;
    `.gitignore` updated. `git diff --stat HEAD` (tracked): 37 files, 1368 insertions,
    1582 deletions; untracked: `src/banking/sqlite/`, `tests/shared/`, `tests/sqlite/`,
    `docs/python-guide/10-sqlalchemy.md`, `plan.md`, `reviews/`.
- **Decisions (deviations from the plan, as reported by the developer):**
  1. Versioned repositories keep the rows they read (`_rows` / `_keep`), because the session's
     identity map holds them only weakly and the stale-data check would otherwise never fire.
  2. `restore()` and `id=` also added to `Account` and `User`, with invariant checks.
  3. `UtcDateTime` raises `TypeError` for values that are not datetimes.
  4. `type_annotation_map` set on `Base`.
  5. The step-8 scaffold gained extra `memory_only` marks; all removed afterwards.
  6. `banking.sqlite.__all__` excludes the row models.
  7. `__repr__` added to the repositories.
  8. `SqliteUnitOfWork.__aexit__` raises `RuntimeError` if called without `__aenter__`.
  9. Extra tests beyond the plan.
  10. The diff was compared against `HEAD`, not `main`, because local `main` is behind.
  11. Guide page 05 also updated.
- **Open:** An empty `BANKING_DATABASE_URL` is rejected rather than treated as unset (to be
  confirmed). Owner questions Q1, Q2, Q4, Q6 and Q8 still unanswered; the plan's defaults are in
  use. Owner answers: Not recorded.
- **Artifacts:** [plan.md](plan.md), `src/banking/sqlite/`, `tests/shared/`, `tests/sqlite/`,
  `src/banking/{account,client,user,transaction,repositories}.py`,
  `src/banking/api/{main,settings}.py`, `src/banking/in_memory/{client,transaction}_repository.py`,
  `tests/conftest.py`, `tests/helpers.py`, `pyproject.toml`, `.gitignore`,
  `docs/python-guide/10-sqlalchemy.md`, `docs/project/architecture.md`,
  `docs/project/development.md`

### 9. Code review 1 (python-reviewer), 2026-12-15 10:37

- **Outcome:** **ready.** No Must-fix, 2 Should-fix, 7 Nice-to-know. Next: the developer fixes
  S1, S2 and N5.
- **What happened:**
  - Checks all clean: 1542 tests pass, coverage 100 % (2401 statements, 434 branches); ruff
    check and format, mypy (106 files), the release guard (`V1_CR_COUNT = 15`), pip-audit and a
    gitleaks working-tree scan. `git diff HEAD -- src/banking/bank.py` is empty, and
    `import banking` does not load SQLAlchemy.
  - Extra reviewer mutation: removing `_keep` in `SqliteUserRepository` was caught only by
    chance, through a `KeyError` in `delete()`. No test checks the optimistic version of
    `UserRow`.
  - **S1:** add a stale-data test for `UserRow`, ideally by parametrizing the existing stale-data
    test over the account, client and user rows.
  - **S2:** an empty `BANKING_DATABASE_URL` is rejected at startup, but no test or doc says so.
    Fix: add an `""` case to the invalid-URL test and a sentence in `development.md`; a
    dedicated error message is optional.
  - Nice-to-know: N1 deviation 1 is correct and leak-free per unit of work (the identity map
    holds rows weakly; `strong_reference_session` recipe as an alternative); N2 `?mode=ro`
    passes the URL check; N3 `create_schema` trusts `user_version = 0`; N4 pool size versus the
    busy timeout; N5 typo "a Account" in `sqlite/account_repository.py:25`; N6 settings now
    import SQLAlchemy (fine in the composition root); N7 things done well. N1 to N7 are
    teaching points.
  - All 11 deviations judged justified. Every acceptance criterion is implemented and tested.
  - `git status`: 43 entries; `git diff --stat HEAD` (tracked): 37 files, 1418 insertions,
    1582 deletions (the extra insertions since entry 8 are this record and the backlog). No
    code changed in this step.
- **Decisions:**
  - Reviewer recommends keeping the rejection of an empty URL: an empty value usually comes from
    a failed substitution, and treating it as in-memory would lose data silently at restart.
    `env_ignore_empty=True` would change the rule for every `BANKING_*` variable. The owner
    should confirm; owner answer: Not recorded.
  - Owner questions Q1, Q2, Q4, Q6 and Q8 still unanswered; plan defaults in use.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md), `src/banking/sqlite/`,
  `src/banking/api/settings.py`, `tests/sqlite/test_sqlite_concurrency.py`,
  `tests/api/test_api_settings.py`, `docs/project/development.md`

### 10. Review fixes (developer), 2026-12-15 10:39

- **Outcome:** S1, S2 and N5 of code review 1 fixed. 1544 tests pass (up from 1542), 100%
  coverage; ruff, mypy, the release guard, pip-audit and gitleaks are clean. No second code
  review round.
- **What happened:**
  - **S1:** added `test_user_update_after_a_concurrent_change_raises_stale_data_error` in
    `tests/sqlite/test_sqlite_concurrency.py`. It calls `update()` only, not `delete()`. With the
    reviewer's mutation (removing `_keep` in `SqliteUserRepository`) the test now fails with
    "DID NOT RAISE StaleDataError", not by chance through a `KeyError`. The mutation was reverted
    and the file checked against the original with `cmp`.
  - **S2:** added `test_empty_database_url_is_rejected_not_read_as_unset` in
    `tests/api/test_api_settings.py`, plus a sentence in `docs/project/development.md`: an empty
    `BANKING_DATABASE_URL=` is rejected like any invalid URL, and the variable must be unset to
    use the in-memory store.
  - **N5:** the typo "a Account" in the comment in `src/banking/sqlite/account_repository.py` is
    fixed.
  - `git diff --stat HEAD` (tracked): 37 files, 1472 insertions, 1582 deletions (entry 9: 1418
    insertions; the difference is these fixes, this record and the backlog). Untracked as before:
    `src/banking/sqlite/`, `tests/shared/`, `tests/sqlite/`,
    `docs/python-guide/10-sqlalchemy.md`, `plan.md`, `reviews/`.
- **Decisions:**
  - The empty URL got its own test instead of a case in the invalid-URL parametrize (as the
    review suggested), because that test also checks that the URL is not echoed in the error
    (`url not in str(...)`), and `"" in s` is always True, so an `""` case would always fail.
  - The user stale-data test is a third separate test next to the account and client ones, not a
    parametrization of the existing test over three row types (the review's "ideally").
  - No second code review round: there was no Must-fix, and the fixes are small and verified.
  - The empty-URL rejection is kept as the reviewer recommended; owner confirmation: Not recorded.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md),
  `tests/sqlite/test_sqlite_concurrency.py`, `tests/api/test_api_settings.py`,
  `docs/project/development.md`, `src/banking/sqlite/account_repository.py`

### 11. Commit approved (owner, under the standing autopilot pre-approval), 2026-12-15 10:39

- **Outcome:** Commit **approved**. Status **Done**.
- **What happened:**
  - Commit message: `feat: add SQLite persistence (CR-016)`, on `feature/016-sqlite-persistence`,
    stacked on `129ae3b` (CR 15). The commit hash is not known when this record is written.
  - `V1_CR_COUNT` in `scripts/release_guard.py` stays 15 (checked; the file is unchanged).
  - The revival summary below is written before the commit, so the record is committed with the
    code.
- **Decisions:** Whether CR 16 belongs to 1.0.0 is still the owner's Q1; until answered it is
  post-1.0.0 and not in the inbox README's 1.0.0 table. Owner answers to Q1, Q2, Q4, Q6, Q8 and
  the empty URL: Not recorded.
- **Artifacts:** this file, [the backlog](../README.md) (row 016 set to Done)
