# Notes for CR-005: Bank service for clients and accounts

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13 (feature folder created 2026-12-12 20:10; plan and all later steps on 2026-12-13)
- **Commit:** `feat: add bank service for clients and accounts (CR-005)` on
  `feature/005-bank-clients-and-accounts`, stacked on `32ebef1` (CR 16 drop), which sits on CR 04
  (`71283d1`). Needs a rebase onto `main` once the earlier PRs merge.

Adds `Bank`, the async service in `src/banking/bank.py`, with seven methods for clients and
accounts: `create_client`, `get_client`, `list_clients`, `rename_client`, `open_account`,
`get_account` and `list_accounts`. Each method runs in exactly one unit of work, reads included;
`open_account` stores the account and its opening `DEPOSIT` together, and two hand-written
failing fakes prove that atomicity whichever write comes first. `Bank` receives a unit-of-work
factory and a clock through a keyword-only `__init__` and is re-exported from `banking`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/bank.py` | New (144 lines): `Bank` with seven async methods, `__repr__`, the module-level `_require_uuid` ID guard, and learner comments. |
| `src/banking/__init__.py` | Re-exports `Bank`. |
| `tests/test_bank.py` | New (428 lines, 30 test functions, 33 tests with parametrize): behaviour tests for every method, plus the fakes `SimulatedCrashError`, `CrashingLedger` / `CrashingLedgerUnitOfWork` and `CrashingAccounts` / `CrashingAccountsUnitOfWork` for the atomicity tests. |
| `tests/conftest.py` | New `bank` fixture (sync, fixed clock); the `account` fixture unpacks `Account.open` instead of indexing `[0]` (CR 04 follow-up 3); one docstring fix. |
| `tests/in_memory/test_in_memory_client_repository.py` | `test_add_same_client_twice_in_one_block_raises_value_error` (CR 04 follow-up 4, first half). |
| `tests/test_package.py` | Expects `Bank` in the package exports. |
| `docs/project/architecture.md` | Status line names CR 05; new "Details (implemented in `bank.py`, CR 05)" list: constructor and composition root, one UoW per method, snapshots, ID guards, check order, `list_accounts` client check, `performed_by`, no locks yet. |
| `docs/python-guide/06-pythonic-practices.md` | §4: DO pass collaborators in through `__init__` (DI without a framework), with the two-line composition root. |
| `docs/python-guide/07-testing.md` | §4: `account` fixture unpacks the tuple; real `bank` fixture and test (after code review S1); §7: DO line on hand-written fakes that force a failure; §10: the real async test. |
| `docs/python-guide/08-async.md` | §9: the real sync `bank` fixture, async fixtures as a comment; "illustrative" label now only until CR 06. |
| `docs/python-guide/09-fastapi.md` | §5 / §7: `Bank(new_uow=lambda: InMemoryUnitOfWork(storage))` instead of `Bank(...)` placeholders. |
| `docs/project/features/005-bank-clients-and-accounts/` | `request.md` (moved from the inbox, unchanged), `plan.md`, `reviews/plan-review-1.md`, `reviews/code-review-1.md`, `notes.md`. |
| `docs/project/features/README.md` | Backlog row 005. |

## Decisions and deviations from the plan

Design decisions (plan Q1 to Q15, all pre-approved under the owner's standing autopilot instruction):

- **Q1, constructor:** `Bank(*, new_uow: UnitOfWorkFactory, clock: Clock = utc_now)`, keyword-only,
  instead of injecting repositories. This follows CR 04 Q1 and reads AC 1 ("repositories, unit of
  work and clock through `__init__`") non-literally; the owner was told and has not objected.
  `request.md` was not rewritten.
- **Q2:** `initial_balance` is a required `Money`.
- **Q3:** the opening deposit uses a hard-coded `SYSTEM_USER_ID` until CR 11 adds a required
  keyword-only `performed_by`.
- **Q4:** `rename_client` returns the renamed `Client`. **Q5:** `list_accounts` raises
  `ClientNotFoundError` for an unknown client. **Q8:** methods return snapshots.
- **Q6:** `_require_uuid` raises `TypeError` for a non-`UUID` ID before any unit of work opens.
- **Q9 / Q10:** no locks until CR 06; no closed-client checks until CR 14.
- **Q11, check order:** ID guard, then storage lookup, then domain rules (so `ClientNotFoundError`
  wins over a bad currency or balance). `create_client` validates the name before opening a UoW.
- **Q12:** only `Bank` is re-exported. **Q13:** `__repr__` only, showing the two dependencies,
  no counts.
- **Q14:** tests read the ledger through the `new_uow` fixture.
- **Q15, atomicity proof:** two test-local fakes, one per write (added in plan revision 2 after
  plan review S1), no `unittest.mock`. The accounts-crash test asserts
  `repr(storage) == "InMemoryStorage(clients=1, accounts=0, transactions=0)"`, the one named
  exception to "assert through public APIs only".

Deviations during implementation (no design change; the code review judged all justified):

- `list_clients` was written in step 1 instead of step 2, and `list_accounts` in step 3 instead
  of step 5, because earlier steps' tests assert "nothing stored" through them. Their own tests
  were still added in the planned steps.
- Learner comments in `bank.py`, `tests/test_bank.py` and `tests/conftest.py` beyond the plan's
  snippets, and a second paragraph in the `bank` fixture docstring.
- One `conftest.py` docstring fix not in the plan.

Process decisions:

- No second plan-review round: plan review 1 had no Must-fix and every Should-fix was applied as
  proposed.
- No developer fix round and no second code-review round: code review S1 was a doc-only fix,
  which the orchestrator made itself.
- Plan and commit approvals came from the owner's standing instruction ("Run every cr staggered on
  the old branch. Bypass permissions"), not from per-step approvals.
- The branch is stacked (on `32ebef1`, then CR 04) instead of starting from `main`.

## Review outcome

Plan review 1 (approved with changes, no Must-fix):

- **S1** the planned single ledger-crash fake caught a non-atomic `open_account` only when the
  account is written first. Resolved in plan revision 2: second fake `CrashingAccountsUnitOfWork`,
  a test asserting no ledger entry was committed, and mutation checks in both orders.
- **S2** guide 08 §9 planned an `async def` fixture that awaits nothing. Resolved: the guide shows
  the real sync fixture.
- **S3** the guide 07 pointer to the fake belonged in §7, not §5. Resolved: moved to §7 with a new
  DO line.
- **S4** match the full `InvalidAmountError` message. Resolved in the parametrized test.

Code review 1 (verdict ready, no Must-fix):

- **S1** guide 07 §4 snippet claimed to be `tests/test_bank.py` but still folded the Act step into
  the assert. Resolved by the orchestrator: separate act line (`loaded = await
  bank.get_client(client.id)`) plus `id` and `name` asserts, matching the real test.
- N1 to N7 were teaching points; no change required.

## Tests

- 311 tests pass (277 before, +34), 100% coverage of `banking` (527 statements, 102 branches,
  0 missed); `bank.py` fully covered.
- `ruff check .` and `ruff format --check .` clean; `mypy` and `mypy --no-incremental` clean on
  28 files; release guard passes; gitleaks and the private-data scan clean (code review 1).
- Mutation checks (developer, all reverted): A (account written first, non-atomic) failed only the
  ledger-crash test; B (ledger written first) failed only the accounts-crash test. Removing each of
  the five `_require_uuid` calls and the `list_accounts` client check each failed its test. The
  code reviewer re-ran mutation B in a scratch copy and confirmed it.

## Lessons learned

- **Dependency injection without a framework**, keyword-only collaborators and a composition
  root of two lines: [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **`Bank` as a plain class, not a singleton or module functions**, because it holds state
  (code review N7): [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **`Final` with an inferred type**, and `@override` with `@property` outermost so the runtime
  `__override__` marker survives (PEP 698; code review N2, N6):
  [06 §8](../../../python-guide/06-pythonic-practices.md#8-typing). The `@property` / `@override`
  order is not in the guide yet (see follow-ups).
- **Type hints are not enforced at runtime**, so a runtime `isinstance` guard still matters; and
  why `warn_unreachable` would flag it (code review N1):
  [06 §8](../../../python-guide/06-pythonic-practices.md#8-typing); the `warn_unreachable` point is
  not in the guide yet (see follow-ups).
- **`return` inside `async with`** runs `__aexit__` before the caller gets the value, like
  try-with-resources (code review N3): [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **One unit of work per service method; returned objects are snapshots (copies)**:
  [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks),
  [07 §4](../../../python-guide/07-testing.md#4-fixtures).
- **Sync fixtures for async tests** when setup awaits nothing:
  [08 §9](../../../python-guide/08-async.md#9-testing-async-code),
  [07 §10](../../../python-guide/07-testing.md#10-async-tests).
- **Fakes, not mocks; fail each write in turn** to prove atomicity, and raise in unused fake
  methods so misuse fails loudly (code review N5): [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **One Act line, then asserts** (code review S1): [07 §3](../../../python-guide/07-testing.md#3-structure-each-test-as-arrange-act-assert).
- **Tuple unpacking with `_`** instead of indexing: [07 §4](../../../python-guide/07-testing.md#4-fixtures).
- **AI workflow:** the plan reviewer prototyped the design in a scratchpad and used mutation
  checks to find that one fake only caught one write order; the developer and the code reviewer
  ran mutation checks to prove the tests bite; a doc-only Should-fix was handled by the
  orchestrator without another round:
  [Claude guide 05](../../../claude-guide/05-feature-workflow.md#the-flow).

## Follow-ups

1. **Branching:** after CR 01 to CR 04 and the CR 16 drop commit merge into `main`, rebase
   `feature/005-bank-clients-and-accounts` onto `main` before opening its PR.
2. **CR 06:** add a per-account lock registry and `_lock_for(account_id)`; the lock encloses the
   whole unit-of-work block, including its exit; guard `account_id` with `_require_uuid`. Decide
   one `performed_by` style for the whole `Bank` API (suggested: keyword-only) and update guide
   08 §9 to match.
3. **CR 07:** reuse the failing-fake technique and fail each write in turn; move
   `SimulatedCrashError` and the fakes to `tests/helpers.py` if a second test file needs them.
4. **CR 08:** `balances_report()` reads all clients and accounts in one unit of work, not via
   `list_clients` / `list_accounts`, so the report is a consistent snapshot.
5. **CR 09:** declare IDs as `UUID` path parameters so `Bank` never sees a string (otherwise a
   500); `PATCH /clients/{id}` returns what `rename_client` returns.
6. **CR 11:** add a required keyword-only `performed_by: UUID` to `create_client`,
   `rename_client` and `open_account`, remove the hard-coded `SYSTEM_USER_ID` (grep `src/`), and
   create the client's login in the same unit of work with fail-each-write tests.
7. **CR 13:** the audit entry is one more staged write in each method's block (test with a
   failing-audit fake); `CLIENT_RENAMED` takes the old name from `client.name` before `rename`.
8. **CR 14:** `open_account` and `rename_client` reject a closed client; serialise client writes
   (a concurrent rename and close could lose an update).
9. **CR 04 follow-up 4, second half, still open:** pin that `update` keeps an entity's position in
   `list_all`. It was assigned to CR 16, which is dropped, so it needs a new home.
10. **Guide update: `@property` outermost over `@override`** (runtime `__override__` marker, PEP
    698) in [06 §8](../../../python-guide/06-pythonic-practices.md#8-typing).
11. **Guide update: runtime guards on typed parameters**, and that mypy's `warn_unreachable` would
    then need `value: object`, in [06 §8](../../../python-guide/06-pythonic-practices.md#8-typing).
12. **Guide 07 §4 snippet:** consider restoring the short comment "a copy: compare IDs and fields,
    not `is`" proposed in code review S1 (the applied fix omitted it; the following paragraph
    covers the point).

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner), 2026-12-12 20:10

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/005-bank-clients-and-accounts` created from `feature/004-repositories-and-unit-of-work` at `71283d1` (`feat: add repositories and unit of work (CR-004)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/05-bank-clients-and-accounts.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
- **Decisions:** Owner's standing instruction of 2026-12-12: each CR is stacked on the previous feature branch, because CR 05 depends on CR 04 (repositories and Unit of Work), not merged into `main` yet. Plan and commit approvals are pre-approved by that instruction; all agent steps (plan, plan review, implementation, code review, scribe) still run. The branch may need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 00:07

- **Outcome:** `plan.md` revision 1 written, status Draft; ready for plan review.
- **What happened:**
  - Plans `Bank(*, new_uow: UnitOfWorkFactory, clock: Clock = utc_now)` in a new `src/banking/bank.py` with seven async methods (`create_client`, `get_client`, `list_clients`, `rename_client`, `open_account`, `get_account`, `list_accounts`) and `__repr__` only. Each method, reads included, runs in exactly one `async with self._new_uow() as uow:` block; the service stays thin and leaves name, currency and money validation to the domain classes.
  - A module-level `_require_uuid(value, name)` guard raises `TypeError` for a non-`UUID` `client_id` / `account_id` before a unit of work opens (Q6).
  - `open_account` stages `accounts.add` and the opening `DEPOSIT` (`transactions.append`) in the same unit of work, with `performed_by=SYSTEM_USER_ID` hard-coded until CR 11 (Q3).
  - Atomicity is proven with a hand-written test-local fake, `CrashingLedgerUnitOfWork` (an `InMemoryUnitOfWork` subclass whose ledger raises `SimulatedCrashError` on `append`), not `unittest.mock` (Q15). Tests read the ledger through the `new_uow` fixture (Q14).
  - Also plans: a `bank` fixture in `tests/conftest.py`; the `account` fixture unpacks `Account.open` (CR 04 follow-up 3); a duplicate-`add`-in-one-block repository test (CR 04 follow-up 4, first half); re-export of `Bank`; updates to `architecture.md` and guide pages 06, 07, 08 and 09.
  - The architect was interrupted once by a usage limit and resumed. Meanwhile the owner dropped CR 16 (SQLite persistence) from version 1.0.0, so the plan plans nothing for a database and calls such reasoning "a future database adapter (not planned)".
- **Decisions:** Q1 to Q15 defaults used, pre-approved under the owner's standing instruction. Main ones: UoW factory plus clock instead of injected repositories, following CR 04 Q1 (flagged to the owner because it reads AC 1 non-literally; `request.md` not rewritten) (Q1); `initial_balance` is a required `Money` (Q2); `rename_client` returns the renamed `Client` (Q4); `list_accounts` raises `ClientNotFoundError` for an unknown client (Q5); methods return snapshots (Q8); no locks until CR 06 (Q9); no closed-client checks until CR 14 (Q10); check order is ID guard, then storage lookup, then domain rules (Q11); only `Bank` is re-exported (Q12). Notes for CRs 06, 07, 08, 09, 11, 13 and 14 recorded in the plan, not acted on.
- **Artifacts:** [plan.md](plan.md) (revision 1, Draft)

### 3. Plan review 1 (python-reviewer), 2026-12-13 00:11

- **Outcome:** Approved with changes; no Must-fix, four Should-fix (S1 to S4).
- **What happened:**
  - Baseline on the branch: `pytest --cov=banking` 277 passed, 100% coverage; `ruff check .`, `ruff format --check .` and `mypy` clean.
  - The reviewer built a throwaway prototype of the planned `Bank`, fixtures and fakes in the session scratchpad (not in the repo): mypy strict clean, 7 of 7 prototype tests passed; renaming a Protocol method in the fake fails mypy (Protocol drift caught).
  - S1: mutation checks showed the planned `CrashingLedgerUnitOfWork` test catches a non-atomic `open_account` only when the account is written first; with the deposit written first, the test still passes. Fix: add a second fake, `CrashingAccountsUnitOfWork` (account `add` fails), and a test asserting no ledger entry was committed (via `repr(storage)` counts, a stated exception to "never read `storage` directly"); run the mutation check in both orders; CR 07 note should say "fail each write in turn".
  - S2: guide 08 §9 planned an `async def bank` fixture that awaits nothing, against 08 §8's DON'T rule; show the real sync fixture instead. S3: the guide 07 pointer to the fake belongs in §7 (test doubles), not §5, with a new DO line for fakes that force failures. S4: match the full message `"Invalid amount -0.01 USD: opening balance must not be negative"`.
  - Nice-to-know: N1 keep `@property` outermost over `@override` (the other order type-checks but silently loses the runtime `__override__` marker, PEP 698); N2 currency and balance `TypeError`s come after the client lookup, so word the docstring and Q11 precisely; N3 Q2 example uses a nonexistent `eur()` helper; N4 notes for CR 11 (client login creation) and CR 13 (old name for `CLIENT_RENAMED`); N5 decide one `performed_by` style (keyword-only) in CR 06. N6 lists teaching points to keep.
- **Decisions:** None by the owner. The architect is revising the plan to revision 2 to apply S1 to S4.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1)

### 4. Plan revision 2 (architect), 2026-12-13 00:14

- **Outcome:** `plan.md` revision 2 written; all of plan review 1's Should-fix (S1 to S4) and Nice-to-know items N1 to N5 applied; design unchanged.
- **What happened:**
  - S1: adds a second fake, `CrashingAccountsUnitOfWork` (account `add` fails), and the test `test_open_account_stores_no_opening_deposit_when_account_write_fails`, which asserts `repr(storage) == "InMemoryStorage(clients=1, accounts=0, transactions=0)"`. This is the one named exception to "assert through public APIs only". Step 4 now runs the mutation check in both orders: A (account written first) and B (ledger written first). Q15, Reasoning and Alternatives say "a fake per write"; the CR 07 note says "fail each write in turn".
  - S2: guide 08 §9 shows the real sync `bank` fixture, with async fixtures as a comment. S3: the guide 07 pointer moved to §7 (test doubles), with a new DO line on fakes that force a failure. S4: the parametrized test matches the full `InvalidAmountError` message.
  - N1: `@property` stays outermost over `@override`, with the runtime reason; the "swap if mypy objects" fallback is removed. N2: Q11, the `open_account` docstring and Reasoning say ID guards come first and the currency / balance `TypeError`s come after the client lookup. N3: Q2's example uses `usd("0.00")`. N4: notes added for CR 11 (client login in the same unit of work) and CR 13 (old name in `rename_client`). N5: CR 06 note to choose one `performed_by` style (suggested: keyword-only).
  - Revision history row 2 added to `plan.md`.
- **Decisions:** No second review round: review 1 had no Must-fix, and every Should-fix was applied as the reviewer proposed.
- **Artifacts:** [plan.md](plan.md) (revision 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan approved (owner), 2026-12-13 00:14

- **Outcome:** Plan approved; status In progress.
- **What happened:**
  - The owner pre-approved the plans for all remaining CRs on autopilot, in their own words: "Run every cr staggered on the old branch. Bypass permissions".
  - The orchestrator set the plan status to Approved under that instruction.
  - The Q1 reading (a UoW factory plus a clock instead of injected repositories, a non-literal reading of AC 1) was told to the owner earlier; no objection so far.
- **Decisions:** Plan revision 2 approved without a separate per-plan approval, under the standing instruction. Q1 reading accepted unless the owner objects.
- **Artifacts:** [plan.md](plan.md) (revision 2, Approved)

### 6. Implementation (developer), 2026-12-13 00:18

- **Outcome:** `Bank` implemented test-first; 311 tests pass (+34), 100% coverage; ruff and mypy clean. Ready for code review.
- **What happened:**
  - New `src/banking/bank.py` (144 lines): `Bank` with the seven planned async methods, `__repr__`, and the module-level `_require_uuid` guard. `Bank` re-exported from `src/banking/__init__.py`; `tests/test_package.py` updated.
  - New `tests/test_bank.py` (428 lines, 30 test functions, 33 tests with parametrize) with the test-local fakes `SimulatedCrashError`, `CrashingLedger` / `CrashingLedgerUnitOfWork` and `CrashingAccounts` / `CrashingAccountsUnitOfWork`. `tests/conftest.py`: new `bank` fixture, the `account` fixture unpacks `Account.open`, one docstring fix. `tests/in_memory/test_in_memory_client_repository.py`: duplicate-`add`-in-one-block test.
  - Mutation checks, all reverted: A (account written first, non-atomic) failed only the ledger-crash test; B (ledger written first) failed only the accounts-crash test (`transactions=1`). Removing each of the five `_require_uuid` calls in turn failed its test; the `list_accounts` client-existence check was proven the same way.
  - Docs updated: `docs/project/architecture.md`, guide 06 §4, 07 §4 / §7 / §10, 08 §9, 09 §5 / §7.
  - Developer's results: `pytest --cov=banking` 311 passed, 100% coverage (527 statements, 102 branches); `ruff check .` and `ruff format --check .` clean; `mypy` and `mypy --no-incremental` clean on 28 files. Scribe checked `git status` and `git diff --stat`: 10 tracked files changed (107 insertions, 19 deletions) plus the untracked `bank.py` and `test_bank.py`, matching the report.
- **Decisions:** Deviations from the plan's step order, no design change: `list_clients` written in step 1 instead of step 2 (step 1 tests call it); `list_accounts` written in step 3 instead of step 5 (a step 3 test calls it). Learner comments added in `bank.py` (not in the plan). One `conftest.py` docstring fix (not in the plan).
- **Artifacts:** [src/banking/bank.py](../../../../src/banking/bank.py), [tests/test_bank.py](../../../../tests/test_bank.py), `src/banking/__init__.py`, `tests/conftest.py`, `tests/in_memory/test_in_memory_client_repository.py`, `tests/test_package.py`, `docs/project/architecture.md`, guide pages 06 to 09, [plan.md](plan.md)

### 7. Code review 1 (python-reviewer), 2026-12-13 00:20

- **Outcome:** Verdict ready; no Must-fix, one Should-fix (S1), seven Nice-to-know (N1 to N7).
- **What happened:**
  - Reviewer's checks: `pytest --cov=banking` 311 passed, 100% coverage (527 statements, 102 branches); `ruff check .`, `ruff format --check .`, `mypy` and `mypy --no-incremental` clean on 28 files; `pre-commit run gitleaks --all-files` passed; private-data scan of every changed and new file clean.
  - Every acceptance criterion is implemented and tested; every planned test exists under its planned name; CR 04 follow-ups 3 and 4 (first half) done.
  - The reviewer re-ran mutation B (ledger written first) in a scratch copy: exactly `test_open_account_stores_no_opening_deposit_when_account_write_fails` failed, confirming the developer's report.
  - S1: the guide 07 §4 test snippet, labelled as `tests/test_bank.py`, still showed the old assert-with-action shape (`assert (await bank.get_client(client.id)).id == client.id`) instead of the real test.
  - N1 to N7, teaching points: `_require_uuid` typed `UUID` (and `warn_unreachable`), bare `Final`, `return` inside `async with`, the string-ID test passing a client ID to `get_account`, raising `CrashingAccounts.get` / `update`, `@property` / `@override` order, `Bank` as a plain class.
  - Plan deviations (early `list_clients` / `list_accounts`, extra learner comments, extra fixture docstring paragraph) judged justified.
- **Decisions:** S1 can be fixed before the commit without another review round (reviewer's verdict).
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 8. Review fixes (orchestrator), 2026-12-13 00:20

- **Outcome:** S1 fixed; all checks pass.
- **What happened:**
  - The orchestrator edited `docs/python-guide/07-testing.md` §4: the snippet now has a separate act line (`loaded = await bank.get_client(client.id)`) followed by `id` and `name` asserts, matching the real test.
  - Re-run: `pytest --cov=banking` 311 passed, 100% coverage; `ruff check .` and `ruff format --check .` clean; `mypy --no-incremental` clean on 28 files; release guard passes.
  - Scribe checked `git status` and `git diff --stat`: 10 tracked files changed (111 insertions, 20 deletions), plus untracked `src/banking/bank.py`, `tests/test_bank.py` and the feature folder files; the staged rename of the CR into `request.md`.
- **Decisions:** Doc-only change, so no developer round and no second code-review round.
- **Artifacts:** `docs/python-guide/07-testing.md`, [reviews/code-review-1.md](reviews/code-review-1.md)

### 9. Commit approved (owner), 2026-12-13 00:20

- **Outcome:** Commit approved; status Done.
- **What happened:**
  - Pre-approved under the owner's standing autopilot instruction; no separate per-commit approval.
  - Commit message: `feat: add bank service for clients and accounts (CR-005)` on `feature/005-bank-clients-and-accounts`.
  - The branch is stacked on `32ebef1` (`docs: drop SQLite persistence (CR-016) from version 1.0.0`), which sits on CR 04 (`71283d1`).
  - Summary sections of this file written before the commit.
- **Decisions:** The branch needs a rebase onto `main` once the earlier PRs merge.
- **Artifacts:** this file, [plan.md](plan.md), [reviews/](reviews/)
