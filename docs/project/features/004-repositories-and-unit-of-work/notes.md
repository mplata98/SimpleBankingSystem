# Notes for CR-004: Repositories and Unit of Work

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-12 / 2026-12-12
- **Commit:** `feat: add repositories and unit of work (CR-004)` (the hash is in `git log` for this file)

Added the storage layer: three async repository Protocols (`ClientRepository`,
`AccountRepository` and an append-only `TransactionRepository` with an optional half-open date
range) and an async `UnitOfWork` Protocol plus a `UnitOfWorkFactory` alias, with in-memory
implementations in the new `banking.in_memory` package. Each `async with uow:` block stages its
changes separately and applies them only on normal exit (any exception, including cancellation,
discards them), and repositories store and return deep copies, so a failed operation can't leave
partial state. `ClientNotFoundError` and `AccountNotFoundError` were added, and the shared test
helpers moved to `tests/helpers.py` and `tests/conftest.py`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/repositories.py` (new) | Async Protocols `ClientRepository`, `AccountRepository`, `TransactionRepository` (append-only, time order, optional `[start, end)` range) with full `Raises:` docstrings. |
| `src/banking/unit_of_work.py` (new) | `UnitOfWork` Protocol (read-only repository properties, `__aenter__` / `__aexit__ -> None`) and `type UnitOfWorkFactory = Callable[[], UnitOfWork]`. |
| `src/banking/in_memory/__init__.py` (new) | Package exports (`__all__`) for the in-memory adapters; they are not re-exported from `banking`. |
| `src/banking/in_memory/unit_of_work.py` (new) | `InMemoryStorage` (committed dicts and ledger, `apply()`, count-only repr) and `InMemoryUnitOfWork` (per-block staging, commit on normal exit, discard on any exception, re-entry and reuse guards; properties typed as the Protocols). |
| `src/banking/in_memory/client_repository.py` (new) | `InMemoryClientRepository`: dict-backed, reads through `ChainMap(staged, committed)`, stores and returns deep copies, type guard, `ClientNotFoundError`. |
| `src/banking/in_memory/account_repository.py` (new) | `InMemoryAccountRepository`: same pattern, plus `list_by_client`, duplicate-add check, `AccountNotFoundError`. |
| `src/banking/in_memory/transaction_repository.py` (new) | `InMemoryTransactionRepository`: append-only ledger, oldest first with append order for equal timestamps, timezone-aware and `start <= end` guards checked before filtering. |
| `src/banking/exceptions.py` | Added `ClientNotFoundError` and `AccountNotFoundError` (subclasses of `BankingError`). |
| `src/banking/__init__.py` | Re-exports the two new exceptions. |
| `tests/helpers.py` (new) | Shared `usd()`, `FIXED_TIME`, `fixed_clock()` (moved from three test files; CR 03 follow-up 4). |
| `tests/conftest.py` (new) | Shared fixtures `client`, `account`, `storage`, `new_uow`. |
| `tests/in_memory/test_in_memory_client_repository.py` (new) | Client repository behaviour, copy-on-write, not-found, type guard and repr tests. |
| `tests/in_memory/test_in_memory_account_repository.py` (new) | Account repository behaviour, `list_by_client`, copy-on-write, not-found, duplicate, type guard and repr tests. |
| `tests/in_memory/test_in_memory_transaction_repository.py` (new) | Ledger ordering, half-open range, timezone and bound guards, no update or delete, repr tests (file-local `deposit_at()` helper). |
| `tests/in_memory/test_in_memory_unit_of_work.py` (new) | AC rollback test, commit visibility, cancellation, re-entry, reuse after rollback, concurrent isolation, `__all__`, repr tests. |
| `tests/test_account.py`, `tests/test_money.py`, `tests/test_transaction.py` | Use the shared helpers and fixtures instead of local copies. |
| `tests/test_exceptions.py`, `tests/test_package.py` | Tests for the two new exceptions and their re-export. |
| `docs/project/architecture.md` | Storage details (repositories, ledger, UoW) and two Key design decisions rows, including the UoW factory. |
| `docs/python-guide/06-pythonic-practices.md` | §5: the repo's real Protocols and where mypy checks conformance; §11: `async with` and the UoW. |
| `docs/python-guide/07-testing.md` | §1 layout (`tests/in_memory/`, unique basenames, import mode), §4 fixtures and corrected `Bank(...)` example, PT012 note. |
| `docs/python-guide/08-async.md` | §5 copies and lost updates, §7 the Unit of Work as a real async context manager and `ChainMap`, §9 corrected `Bank(...)` example. |
| `docs/python-guide/09-fastapi.md` | §5 / §7 corrected `Bank(...)` comments (CR 03 follow-up 5). |
| `docs/project/features/004-repositories-and-unit-of-work/` | `request.md` (moved from the inbox unchanged), `plan.md`, `reviews/` (plan reviews 1 and 2, code review 1), `notes.md`. |
| `docs/project/features/README.md` | Backlog row for 004. |

## Decisions and deviations from the plan

**Design decisions (plan, approved under the owner's standing instruction of 2026-12-12):**

1. **Q1, `Bank` takes a UoW factory plus a clock.** The UoW exposes the repositories, so
   repositories still arrive by injection, via the UoW. This settles how CR 05's first acceptance
   criterion ("repositories, unit of work and clock through `__init__`") is met; recorded as a
   Key design decisions row in `architecture.md`. CR 05's `request.md` wording is not rewritten.
2. **One UoW per operation**, commit on normal exit, discard on any exception including
   `CancelledError`; `__aexit__` returns `None` so no exception is swallowed (Q2, Q14).
3. **Read-your-writes** through `ChainMap(staged, committed)` (Q4).
4. **Deep copies in and out** of storage (frozen `Transaction` stored as is), so a caller mutating
   an entity changes nothing until it calls `update` and the block commits (Q3). Entities are
   compared by `id` in later tests (Q11).
5. **`add` + `update`, no deletes**; the ledger is append-only (Q5 to Q8). Half-open
   `[start, end)` range on aware datetimes (Q9).
6. **In-memory classes exported only from `banking.in_memory`** (Q10); not-found exceptions in
   `exceptions.py` and re-exported from `banking`.
7. **`InMemoryUnitOfWork` properties typed as the Protocols** (plan review 1 S1) so mypy checks
   conformance next to the implementation; one `mypy --no-incremental` run added to the checks.
8. **Test basenames prefixed `test_in_memory_`** (Q17), because test folders have no
   `__init__.py` and basenames must be unique.
9. **Rehydration deferred to CR 16** (Q13); last commit wins between concurrent UoWs until CR 06
   adds locks (Q15).
10. **Guide `Bank(...)` comments fixed in this CR** (07 §4, 08 §9, 09 §5 / §7) rather than in
    CR 05.

**Deviations during implementation (all judged justified by code review 1, except 7, partly):**

1. The `account` fixture also moved to `tests/conftest.py` (the plan named only `client`),
   because several test files use it.
2. `src/banking/in_memory/__init__.py` was created in step 3, not step 8, because imports needed
   it; the step 8 `__all__` test therefore passed on its first run.
3. UoW tests build accounts with `Account(...)` + `deposit(...)` instead of `Account.open`, so the
   rollback test has transactions to append without unpacking a tuple.
4. The concurrency test starts from a 0.00 balance.
5. `InMemoryUnitOfWork.__aexit__` also checks `self._staging is not None` so mypy can narrow the
   type (better than an `assert`, which `python -O` strips).
6. Guide 08 §7: `transaction_scope` uses a placeholder `Session`; the async-iterator example calls
   the real `list_by_account`.
7. The `TypeError` tests match a message prefix, not the full message the plan asked for
   (partly justified; see code review N1).
8. Guide 07 §1 tree shows two of the four in-memory test files and drops the illustrative
   `test_bank.py`.
9. Guide 07 §4 `bank` fixture gained a `new_uow: UnitOfWorkFactory` parameter, matching Q1.

**Process decisions:** a second plan review round was run although the reviewer called it
optional; no fix round after code review 1, because it had no Must or Should fix.

## Review outcome

**Plan review 1** ([reviews/plan-review-1.md](reviews/plan-review-1.md)): approved with changes.

- **M1** (Must fix): multi-statement `pytest.raises` blocks fail ruff `PT012`. Resolved in plan
  rev 2: rollback, cancellation and reuse tests await a local coroutine under `pytest.raises`.
- **S1**: incremental mypy missed Protocol drift. Resolved: properties typed as the Protocols, plus
  a `mypy --no-incremental` run; the code reviewer later confirmed a deliberate drift is caught.
- **S2**: Q1 changes how CR 05's first AC is met. Resolved: owner callout in the plan, Key design
  decisions row in `architecture.md`, guide `Bank(...)` comments corrected in this CR.
- **S3**: copy-on-write untested for client `update` and account `add` / `update`. Resolved: three
  tests added.
- **S4**: ledger ordering and range tests needed distinct timestamps. Resolved: file-local
  `deposit_at()` helper.

**Plan review 2** ([reviews/plan-review-2.md](reviews/plan-review-2.md)): approved, no Must or
Should fix. Nice to know N1 (nested `async with` for the re-entry test) and N2 (`#` comment, not a
string, above the type alias) were both applied during implementation.

**Code review 1** ([reviews/code-review-1.md](reviews/code-review-1.md)): verdict **ready**, no
Must or Should fix. Nice to know N1 to N5 left as follow-ups; N6 to N8 are teaching points and
praise, no action.

## Tests

- **277 passed** (199 before, 78 new), **100% line and branch coverage** of `banking`, including
  all new modules.
- `ruff check .` and `ruff format --check .` clean; `mypy` (strict) and `mypy --no-incremental`
  clean (26 source files); gitleaks pre-commit hook passed in code review.
- Mutation checks during implementation: committing on error, and removing `deepcopy`, each made
  tests fail.

## Lessons learned

- **Protocols as ports, and choosing where mypy checks conformance** (typing the UoW properties
  as the Protocols): [06 §5](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol).
- **`raise ... from None`** to hide a `KeyError` that adds nothing: [06 §7](../../../python-guide/06-pythonic-practices.md#7-exceptions).
- **`async with` for setup / teardown that awaits**: [06 §11](../../../python-guide/06-pythonic-practices.md#11-resources-and-context-managers).
- **Unit of Work as an async context manager**, `__aexit__ -> None` so nothing is swallowed, and
  `ChainMap` as a read-your-writes overlay (and why it can't delete): [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **Cancellation must discard staged work and propagate**: [08 §4](../../../python-guide/08-async.md#4-timeouts-and-cancellation).
- **Copies and lost updates**: last commit wins until locks arrive in CR 06: [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **A concurrency test is only useful if it fails under the bug**; `asyncio.sleep(0)` to force an
  interleaving without real sleeps: [08 §9](../../../python-guide/08-async.md#9-testing-async-code).
- **`conftest.py` vs a `helpers.py` module**, unique test basenames and pytest import modes:
  [07 §1](../../../python-guide/07-testing.md#1-layout-and-naming), [07 §4](../../../python-guide/07-testing.md#4-fixtures).
- **One statement inside `pytest.raises` (ruff `PT012`)** and `match=` uses `re.search`:
  [07 §5](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises).
- **Fakes, not mocks**, e.g. a failing fake UoW for CR 07: [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **Line coverage measures what ran, not what was checked** (code review N4): [07 §9](../../../python-guide/07-testing.md#9-coverage)
  covers coverage as a map, but not this point explicitly (see follow-ups).
- **Defensive copies with `copy.deepcopy`** so stored entities can't be changed by callers: not in
  the guide yet (see follow-ups).
- **Logic must not live in `assert`** because `python -O` strips it; an `if` check also lets mypy
  narrow `X | None`: not in the guide yet (see follow-ups).
- **Reprs show counts, never personal data**, because reprs end up in logs: not in the guide yet
  (see follow-ups).
- **AI workflow:** the plan reviewer prototyped risky claims in a scratchpad (ChainMap, deepcopy,
  cancellation, PT012, import mode) instead of trusting them; the code reviewer checked the S1
  safeguard by injecting a Protocol drift on a throwaway copy; the developer ran mutation checks;
  the orchestrator skipped a fix round because every code-review item was optional:
  [Claude guide 05](../../../claude-guide/05-feature-workflow.md#the-flow).

## Follow-ups

1. **Tests: match the full `TypeError` message** (code review N1). Carry the expected type name in
   the parametrize list (`f"client must be a Client, not {type_name}"`) in the three in-memory
   repository test files.
2. **Tests: use `usd("0.00")` instead of `usd("0")`** in `tests/in_memory/test_in_memory_unit_of_work.py`
   (code review N2), matching the two-decimal form used everywhere else.
3. **Tests / guide: unpack `Account.open` instead of indexing `[0]`** in the `account` fixture in
   `tests/conftest.py` and the matching guide 07 §4 example (code review N3).
4. **Tests: pin two untested behaviours** (code review N4): a duplicate `add` inside one block
   raises (best done in CR 05, whose `create_client` relies on it), and `update` keeps an entity's
   position in `list_all` (best done in CR 16, whose shared backend tests would catch an
   `updated_at` ordering).
5. **Guide: explain the placeholder `Session` in [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators)**
   with a comment such as "a database session, e.g. SQLAlchemy's AsyncSession (CR 16)" (code
   review N5).
6. **CR 05: request wording vs. the UoW-factory decision.** CR 05's `request.md` still says
   "repositories, unit of work and clock through `__init__`"; the approved design (Q1,
   `architecture.md` Key design decisions) is `Bank.__init__(self, *, new_uow: UnitOfWorkFactory,
   clock: Clock = utc_now)`. The CR 05 plan should state that this meets the criterion, and the
   owner should confirm it.
7. **CR 05 plan notes:** read methods also open a UoW; tests compare entities by `id` (copies);
   `open_account` stages `accounts.add` and the opening `transactions.append` in one block;
   `performed_by` stays `SYSTEM_USER_ID` until CR 11 (CR 03 follow-up 3).
8. **CR 06:** the per-account lock must enclose the whole UoW block, including its exit (Q15).
9. **CR 07:** load both accounts and both clients in one block; for "force a failure during the
   second write", inject a hand-written failing fake UoW through the factory
   (`Bank(new_uow=lambda: FailingUnitOfWork(storage))`), not `monkeypatch` or a mock.
10. **CR 08:** convert statement dates to a half-open UTC `[start, end)` before `list_by_account`;
    the balances report uses `list_all` + `list_by_client`.
11. **CR 11 to 13:** a new store is a Protocol in `repositories.py`, a `UnitOfWork` property, an
    `InMemoryStorage` field plus a line in `apply`, and an in-memory class.
12. **CR 12:** idempotency keys expire, so that store needs a delete; `ChainMap` can't delete a
    committed entry, so stage deletions as tombstones or a per-UoW delete set that `apply`
    processes.
13. **CR 15:** anonymising historic `client_name` snapshots conflicts with the append-only ledger
    (no update by design); weigh keeping the snapshots or storing names outside the ledger, and
    treat a ledger rewrite as an explicit architecture change.
14. **CR 16:** `SqlUnitOfWork` opening an `AsyncSession` in `__aenter__`; parametrize `new_uow` so
    the in-memory behaviour tests run against both backends (keep basenames unique); add the
    `Account` rehydration path (Q13, CR 03 follow-up 2); normalise timestamps with
    `.astimezone(UTC)`; consider a `check_active` callable so a repository kept after its block
    raises (closes the "stale repository reference" risk).
15. **Guide update: defensive copies** (`copy.deepcopy` on the way in and out of storage, why
    frozen objects needn't be copied) in [06 §10](../../../python-guide/06-pythonic-practices.md#10-common-traps)
    or [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks).
16. **Guide update: never put logic in `assert`** (`python -O`), and narrowing `X | None` with an
    `if` for mypy, in [06 §8](../../../python-guide/06-pythonic-practices.md#8-typing).
17. **Guide update: "coverage shows what ran, not what was checked"** in
    [07 §9](../../../python-guide/07-testing.md#9-coverage), and "reprs show no personal data"
    in [06](../../../python-guide/06-pythonic-practices.md).
18. **Branching:** after CR 01 to CR 03 merge into `main`, rebase
    `feature/004-repositories-and-unit-of-work` onto `main` before opening its PR (it is stacked
    on `feature/003-accounts-and-transactions`).

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner), 2026-12-12 19:36

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/004-repositories-and-unit-of-work` created from `feature/003-accounts-and-transactions` at `996273e` (`feat: add accounts and transactions (CR-003)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/04-repositories-and-unit-of-work.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
- **Decisions:** Owner's standing instruction of 2026-12-12: each CR is stacked on the previous feature branch, because CR 04 depends on CR 02 (`Client`) and CR 03 (`Account`, `Transaction`), neither merged into `main` yet. Plan and commit approvals are pre-approved by that instruction; all agent steps (plan, plan review, implementation, code review, scribe) still run. The branch may need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-12 19:46

- **Outcome:** `plan.md` revision 1 written, status Draft; 16 open questions (Q1 to Q16), each with the default the plan uses (pre-approved by the owner's standing instruction).
- **What happened:**
  - `src/banking/repositories.py`: three async Protocols, `ClientRepository` and `AccountRepository` (`add` / `get` / `update`, plus `list_all` / `list_by_client`) and an append-only `TransactionRepository` (`append`, `list_by_account` with an optional keyword-only half-open `[start, end)` range on aware datetimes, oldest first, equal timestamps in append order). No update or delete on any repository (Q5, Q6, Q7, Q8).
  - `src/banking/unit_of_work.py`: a `UnitOfWork` Protocol that owns the repositories (read-only `clients` / `accounts` / `transactions` properties, `__aenter__` / `__aexit__ -> None`) and `type UnitOfWorkFactory = Callable[[], UnitOfWork]`; one UoW per operation (Q1, Q14).
  - `src/banking/in_memory/` package: entities stored and returned as `copy.deepcopy` (frozen `Transaction` as is); a per-block staging `InMemoryStorage` read through `ChainMap(staged, committed)` (read-your-writes); `storage.apply(staging)` atomically on normal exit, staging discarded on any exception including `CancelledError`; reprs show counts, never contents (Q2, Q3, Q4).
  - New `ClientNotFoundError` / `AccountNotFoundError` in `exceptions.py`, re-exported from `banking`; in-memory classes exported only from `banking.in_memory` (Q10).
  - Test infrastructure: `usd()`, `FIXED_TIME`, `fixed_clock()` move to `tests/helpers.py`; fixtures `client`, `storage`, `new_uow` go to `tests/conftest.py` (Q12; lands CR 03 follow-up 4). New tests under `tests/in_memory/`, including the AC rollback test. Docs updates planned for `architecture.md` and guide pages 06, 07 and 08. 9 implementation steps.
- **Decisions:**
  - Orchestrator decision on Q1: `Bank` receiving a unit-of-work factory whose UoW exposes the repositories, instead of separate repositories plus a UoW, is accepted as a refinement of CR 05's "repositories, unit of work and clock through `__init__`". The repositories still arrive by injection, via the UoW (the standard Unit of Work pattern). It does not change the agreed architecture: `architecture.md` already says `Bank` writes inside `async with uow:`.
  - Plan defaults Q2 to Q16 as listed in `plan.md` (copies, auto-commit on normal exit, read-your-writes, `add` + `update`, half-open range, no deletes, identity equality kept, rehydration deferred to CR 16, last commit wins until CR 06 locks).
  - CR 03 follow-up 1 (atomic transfer legs) is solved by copies plus staging; follow-up 2 (rehydration) deferred to CR 16 (Q13).
  - Open item recorded for CR 15: anonymising historic `client_name` snapshots would conflict with the append-only ledger (the Protocol deliberately has no update), so it would be an explicit architecture change; keeping the snapshots, or storing names outside the ledger, should be weighed in CR 15.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-12 19:53

- **Outcome:** Approved with changes: 1 Must fix (M1), 4 Should fix (S1 to S4), 8 Nice to know (N1 to N8).
- **What happened:**
  - Reviewer checked the plan's risky claims in a throwaway prototype in the session scratchpad (repo's `pyproject.toml`, Python 3.14, pytest 9.2, pytest-asyncio 1.5, mypy 2.4.1, ruff 0.17.7). Confirmed: `ChainMap` staged-over-committed reads and insertion-order iteration, `deepcopy` keeping `id` and `__slots__`, staged changes discarded on any exception including a real `task.cancel()` and `asyncio.timeout(0)`, the empty-ledger naive-bound guard being needed, the `gather` concurrency test, `from helpers import ...` under pytest's default prepend import mode (fails with `--import-mode=importlib`), mypy and ruff resolving `helpers`, Protocol bodies excluded from coverage. Baseline 199 passing tests confirmed.
  - M1: the AC rollback, cancellation and reuse tests, written as several statements inside `pytest.raises`, fail ruff `PT012`. Fix: keep `pytest.raises` to one statement, or wrap the block in a local coroutine and call it under `pytest.raises` (preferred, no `noqa`).
  - S1: incremental mypy missed Protocol drift (false green, then stale errors) because conformance was checked only via the `new_uow` fixture lambda. Fix: type the `InMemoryUnitOfWork` properties as the Protocols (`ClientRepository` etc.), verified to catch drift at once.
  - S2: Q1 (Bank receives a UoW factory and a clock) changes how CR 05's first AC is met. Fix: add a Key decisions row in `architecture.md`, flag to the owner that approving the plan settles CR 05's first criterion, and correct the `Bank(...)` comments in guides 07 §4 and 09 §5 / §7 (or say CR 05 does it).
  - S3: copy-on-write not tested for client `update`, account `add` and account `update`; add three tests. S4: ledger ordering and range tests need distinct timestamps; add a file-local explicit-timestamp helper (e.g. `deposit_at`) instead of `fixed_clock`.
  - No secrets or private information found in `request.md`, `plan.md`, `notes.md` or the backlog.
- **Decisions:** Orchestrator: the architect revises `plan.md` for M1 and S1 to S4, then a plan review 2 runs (the reviewer said a second round was optional; the orchestrator chose to run one).
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (rev 1, unchanged in this step)

### 4. Plan revision 1 (architect), 2026-12-12 19:57

- **Outcome:** `plan.md` revised to revision 2 (status still Draft); M1 and S1 to S4 addressed, N1 to N7 adopted (N8 was praise, no action).
- **What happened:**
  - M1: test-writing note with the two ruff-`PT012`-safe shapes (a single call inside `pytest.raises`, or a local coroutine awaited under it); the rollback, cancellation and reuse tests use the local-coroutine shape.
  - S1: `InMemoryUnitOfWork` properties are typed as the Protocols (`ClientRepository` etc.), with reasoning, alternative and risk; step 9 adds one `mypy --no-incremental` run so a stale cache can't hide a Protocol mismatch.
  - S2: owner callout that approving the plan settles CR 05's first acceptance criterion; a Key design decisions row for the UoW factory in `architecture.md`; the `Bank(...)` comments in guides 07 §4, 08 §9 and 09 §5 / §7 are corrected in this CR by the developer in step 9 (closes CR 03 follow-up 5).
  - S3: three copy-on-write tests added (`test_changing_a_client_after_update_changes_nothing`, `test_changing_an_account_after_add_changes_nothing`, `test_changing_an_account_after_update_changes_nothing`). S4: file-local `deposit_at()` helper with explicit timestamps for the ledger ordering and range tests.
  - N1 to N7: outside-block test split into before-entering / after-exit; `test_in_memory_` file prefix as new Q17 plus a guide 07 §1 tie-breaker rule; corrected CR 07 note (an injected failing fake UoW); `repr=False` and a `frozen` comment on `InMemoryStorage`; ChainMap teaching notes in guide 08 §7 and a CR 12 tombstone / delete-list note; `check_active` idea recorded for CR 16; pytest import-mode sentence in guide 07 §1.
- **Decisions:** Q17 added (test basenames prefixed with the subpackage, because test files without `__init__.py` are top-level modules and must have unique names). Guide fixes for the `Bank(...)` comments are done in this CR rather than deferred to CR 05.
- **Artifacts:** [plan.md](plan.md) (rev 2, see its Revision history), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan review 2 (python-reviewer), 2026-12-12 19:58

- **Outcome:** Approved: no Must fix, no Should fix, 2 Nice to know (N1, N2).
- **What happened:**
  - Reviewer checked `plan.md` revision 2 against round 1: M1 and S1 to S4 fixed as asked; N1 to N7 adopted (N2 as Q17, N6 recorded for CR 16).
  - Spot-checked with the repo's ruff config (`target-version = "py312"`, `PT` enabled): the quoted forward reference in `apply(self, changes: "InMemoryStorage")` passes and is required on 3.12; the nested `async with` re-entry shape passes PT012.
  - N1: write the re-entry test as a nested `async with uow:` (inner body `pass`) under `pytest.raises(RuntimeError, match="already active")`, instead of calling `await uow.__aenter__()` directly; it reads like the mistake it guards against and leaves no half-entered object if the guard is missing.
  - N2: a string literal under `type UnitOfWorkFactory = ...` is not attached as a docstring (`__doc__` / `help()` won't show it, PEP 257); a `#` comment above the alias is clearer.
  - Reviewer reminded that the owner should read the Open-questions callout: approving the plan settles how CR 05's first acceptance criterion is met.
- **Decisions:** Orchestrator: N1 and N2 are passed to the developer as optional polish for implementation; no further plan revision.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md) (rev 2)

### 6. Plan approved (owner), 2026-12-12 19:58

- **Outcome:** Plan approved; `plan.md` status set to Approved. Feature status In progress.
- **What happened:**
  - Approval given under the owner's standing instruction of 2026-12-12 ("Run every cr staggered on the old branch. Bypass permissions"), not by a separate message for this plan.
  - Approval covers all plan defaults Q1 to Q17, including Q1: `Bank` receives a unit-of-work factory (the UoW exposes the repositories) plus a clock, which settles how CR 05's first acceptance criterion ("repositories, unit of work and clock through `__init__`") is met.
- **Decisions:** Q1 accepted as part of the pre-approval; the owner will be told explicitly about the CR 05 consequence in the thread note after the commit. Plan review Nice-to-know N1 and N2 go to the developer.
- **Artifacts:** [plan.md](plan.md) (rev 2, Approved), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 7. Implementation (developer), 2026-12-12 20:06

- **Outcome:** All 9 plan steps done test-first; 277 tests pass, 100% coverage, `ruff check` / `ruff format --check` clean, `mypy` and `mypy --no-incremental` clean (26 files). Feature stays In progress until code review.
- **What happened:**
  - Test infrastructure: `usd()`, `FIXED_TIME`, `fixed_clock()` moved to `tests/helpers.py`; `tests/conftest.py` adds the `client` fixture (and `account`, see deviation 1); `tests/test_account.py`, `test_money.py`, `test_transaction.py` import from `helpers`.
  - Domain: `ClientNotFoundError` and `AccountNotFoundError` in `src/banking/exceptions.py`, re-exported from `src/banking/__init__.py`; tests in `tests/test_exceptions.py` and `tests/test_package.py`.
  - Ports: `src/banking/repositories.py` (`ClientRepository`, `AccountRepository`, append-only `TransactionRepository` with type, timezone-aware and range guards) and `src/banking/unit_of_work.py` (`UnitOfWork` Protocol, `UnitOfWorkFactory` alias with a `#` comment per plan review 2 N2).
  - In-memory adapters in `src/banking/in_memory/` (`InMemoryStorage`, `InMemoryClientRepository`, `InMemoryAccountRepository`, `InMemoryTransactionRepository`, `InMemoryUnitOfWork`), count-only reprs, `__all__` in `banking.in_memory`. Tests in `tests/in_memory/test_in_memory_*.py`, including the AC rollback test, cancellation, re-entry (nested `async with`, plan review 2 N1), reuse and concurrent isolation.
  - Mutation checks: temporarily committing on error and removing `deepcopy` both made tests fail, so the tests catch those defects. The S1 safeguard (properties typed as the Protocols) was checked with a temporary Protocol drift that mypy reported.
  - Docs: `docs/project/architecture.md` (details plus two Key decisions rows), guides 06, 07, 08 and 09 (including the corrected `Bank(...)` comments). `git diff --stat` on tracked files: 13 files, +289 / -89; 13 new untracked source/test files.
- **Decisions / deviations from the plan:**
  1. `account` fixture moved to `tests/conftest.py` because three test files use it.
  2. `src/banking/in_memory/__init__.py` was created in step 3 (needed for imports), so the step 8 `__all__` test passed on its first run instead of failing first.
  3. UoW tests build balances with `Account` + `deposit` rather than `open`.
  4. The concurrency test starts from a 0.00 balance.
  5. `InMemoryUnitOfWork.__aexit__` also checks `staging is not None`, so mypy can narrow the type.
  6. Guide 08 §7 `transaction_scope` example uses a placeholder `Session`; the async-iterator example calls the real `list_by_account`.
  7. Error messages chosen by the developer: "client must be a Client, not X", "... must be timezone-aware", "start must not be after end", "Account {id} already exists". Type-guard tests match on the message prefix.
- **Open items:** Accepted risks: a repository reference kept after the `async with` block is stale; last commit wins between concurrent UoWs until CR 06 adds locks. CR 05's request text still says "repositories, unit of work and clock"; the CR is not rewritten, the decision lives in `architecture.md` (follow-up for CR 05).
- **Artifacts:** [plan.md](plan.md); `src/banking/repositories.py`, `src/banking/unit_of_work.py`, `src/banking/in_memory/`, `src/banking/exceptions.py`, `src/banking/__init__.py`; `tests/helpers.py`, `tests/conftest.py`, `tests/in_memory/`, `tests/test_account.py`, `tests/test_exceptions.py`, `tests/test_money.py`, `tests/test_package.py`, `tests/test_transaction.py`; `docs/project/architecture.md`, `docs/python-guide/06-pythonic-practices.md`, `07-testing.md`, `08-async.md`, `09-fastapi.md`

### 8. Code review 1 (python-reviewer), 2026-12-12 20:09

- **Outcome:** Verdict **ready**: no Must fix, no Should fix, 8 Nice to know (N1 to N8).
- **What happened:**
  - Reviewer ran `pytest --cov=banking` (277 passed, 100% line and branch coverage), `ruff check`, `ruff format --check`, `mypy` and `mypy --no-incremental` (26 files), `pre-commit run gitleaks --all-files`, and a scan for local paths, e-mail addresses, names and keys: all clean.
  - Extra check: on a throwaway copy, made `InMemoryClientRepository.update` a plain `def`; `mypy --no-incremental` reported it at the UoW property, confirming the plan's S1 safeguard.
  - Every acceptance criterion mapped to code and tests, including the AC rollback test; every planned test exists under its planned name. All 9 implementation deviations assessed: 8 justified, 1 (prefix-only `match=`) partly justified.
  - Nice to know: N1 `TypeError` tests match only a message prefix; N2 `usd("0")` should read `usd("0.00")`; N3 unpack `Account.open` instead of `[0]` in the `account` fixture; N4 duplicate `add` inside one block and `list_all` order after `update` are not pinned by a test (CR 05 / CR 16); N5 `Session` in guide 08 §7 needs a comment; N6 and N7 teaching points (`is not None` check over `assert`; why the concurrency test fails under the bug); N8 patterns done well.
  - `git status` / `git diff --stat` at this step: 13 tracked files changed (+289 / -89), plus the rename of the CR and the untracked new source, test and feature files; unchanged since implementation.
- **Decisions:** Orchestrator: no fix round, because every item is optional. N1 to N5 are carried as follow-ups.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 9. Final checks (orchestrator), 2026-12-12 20:09

- **Outcome:** All checks pass.
- **What happened:**
  - `pytest --cov=banking`: 277 passed, coverage 100%.
  - `ruff check .`, `ruff format --check .` and `mypy` (strict): clean.
- **Decisions:** None
- **Artifacts:** None (no files changed)

### 10. Commit approved (owner), 2026-12-12 20:09

- **Outcome:** Commit approved; feature status Done.
- **What happened:**
  - Approval given under the owner's standing instruction of 2026-12-12, not by a separate message for this commit.
  - Commit message: `feat: add repositories and unit of work (CR-004)`, on branch `feature/004-repositories-and-unit-of-work`.
  - Summary sections of this file written and backlog row set to Done before the commit, so the record is committed with the code.
- **Decisions:** Code review Nice-to-know N1 to N5, the CR 05 request wording vs. the UoW-factory decision, and the plan's notes for CR 05/06/07/08/11-13/12/15/16 recorded as follow-ups.
- **Artifacts:** this file; [plan.md](plan.md); [reviews/](reviews/); changed files listed under What changed
