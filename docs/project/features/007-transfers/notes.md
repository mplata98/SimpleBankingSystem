# Notes for CR-007: Transfers between accounts

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add transfers between accounts (CR-007)` on `feature/007-transfers`, stacked on `feature/006-deposits-and-withdrawals` (`0656c84`); the hash is in `git log` for this file

`Bank.transfer(from_account_id, to_account_id, money, *, performed_by, title=None)` moves money
between two accounts as a double entry: a `TRANSFER_OUT` on the sender and a `TRANSFER_IN` on the
receiver, sharing one `transfer_id`, one timestamp and an optional title (max 140 characters).
The rules live in the sync `Account.transfer_to`, which checks everything before changing either
balance; the service takes both accounts' locks in sorted ID order and writes all four changes in
one unit of work, so a failure stores nothing and opposite transfers cannot deadlock.

## What changed

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | New `SameAccountTransferError` and `InvalidTransferTitleError`; `InsufficientFundsError` docstring covers transfers |
| `src/banking/transaction.py` | `MAX_TITLE_LENGTH: Final = 140` (not exported); `# CR 07` markers replaced by short field descriptions or removed |
| `src/banking/account.py` | `Account.transfer_to` (all checks first, one clock call, one `uuid4()` transfer ID, both balances assigned last); `_record` split into `_record` and a keyword-only `_entry`; `_validated_title` |
| `src/banking/bank.py` | `Bank.transfer`: UUID guards, same-account check before any lock, `sorted` locks and the unit of work in one parenthesised `async with`; returns the `TRANSFER_OUT` only |
| `src/banking/__init__.py` | Exports the two new exceptions |
| `tests/test_account.py` | 15 new test functions for `transfer_to`: double entry, shared ID / timestamp / title, title rules, every rejection leaving both balances unchanged, full receiver |
| `tests/test_bank.py` | 10 new test functions: happy path, invalid input, closed sender / receiver, same account, atomicity over `fail_at` 1 to 4, deadlock, lost updates with deposits; `WriteCounter`, `CountingAccounts`, `CountingLedger`, `CountingUnitOfWork` fakes |
| `tests/test_exceptions.py` | 2 new message tests for the new exceptions |
| `tests/test_package.py` | `__all__` expectation includes the new exceptions |
| `docs/project/architecture.md` | Documents transfers, check order, sorted locks, the same-account check before locking, and the new exception leaves |
| `docs/python-guide/06-pythonic-practices.md` | §2: `transfer_to` as a domain verb and "private means this class, not this instance"; §7: transfers share `InsufficientFundsError` |
| `docs/python-guide/07-testing.md` | §7: "fail write N of the whole operation" with a counter shared across units of work |
| `docs/python-guide/08-async.md` | §5: two locks in a global order, non-reentrant `asyncio.Lock` and the same-account case, fair FIFO lock; §9: the deadlock test |
| `docs/project/features/README.md` | Backlog row 007 added and kept current |
| `docs/project/inbox/07-transfers.md` → `docs/project/features/007-transfers/request.md` | CR moved unchanged |
| `docs/project/features/007-transfers/plan.md` | Plan, revision 2 (Approved) |
| `docs/project/features/007-transfers/reviews/plan-review-1.md`, `code-review-1.md` | Review reports, verbatim |
| `docs/project/features/007-transfers/notes.md` | This record |

## Decisions and deviations from the plan

Decisions (plan, revision 2):

- **`performed_by` and `title` keyword-only (Q1)**, although the CR writes `performed_by`
  positionally; same reasoning as CR 06 Q1 (two same-typed `UUID`s could swap). Reported to the
  owner.
- **Account IDs positional in from, to order (Q2)**; the reviewer accepted this as a reasonable
  exception.
- **Return the `TRANSFER_OUT` only (Q3)**, so the sender doesn't see the receiver's balance or
  name. CR 10's criterion "returns both transactions / the transfer ID (201)" is quoted in the
  plan (plan review S3); the owner decides in CR 10.
- **Rules in the sync domain (Q4):** `Account.transfer_to` runs every check (receiver type, same
  account, title, both accounts' `_check_operation`, funds, receiver's new balance against
  `MAX_AMOUNT`) before mutating; both balances are assigned last.
- **Same-account check in both layers (Q5):** in `Bank`, before taking any lock, because
  `asyncio.Lock` is not reentrant; in `Account` for direct domain use.
- **Title rules copy `Client` name rules (Q6):** strip; empty or over 140 raises
  `InvalidTransferTitleError`; non-`str` raises `TypeError`; the message never contains the title.
  A blank title raises rather than becoming `None`.
- **One timestamp, one `transfer_id`, same `performed_by` on both entries (Q9, Q10).**
- **Fixed two-lock `async with (first, second, uow)`, no `AsyncExitStack` (Q11)**; locks in
  `sorted` ID order.
- **`_entry` keyword-only after `self` (plan review S2)**, because `money` and `balance_after` are
  both `Money`.
- **Fakes stay in `tests/test_bank.py` (Q12); `Bank.__repr__` unchanged (Q14).**
- **Shared `WriteCounter` across units of work (plan review S5):** a split `Bank` then fails at
  writes 3 and 4 for the right reason, instead of `DID NOT RAISE`.
- **Bank's same-account check moved to step 9 (plan review S1):** before the locks exist the
  domain check raises the same error, so the test could not go red earlier.

Deviations during implementation (all judged justified in code review 1):

1. The plan predicted the same-account test turns red only once locks are sorted. It also hangs
   with request-order locks: one account named twice takes the same non-reentrant lock twice in
   either order. The code is as planned; the plan's red-step story was wrong (code review N4).
2. The `# CR 07` comments on `transfer_id` / `title` were replaced by short descriptions instead
   of being deleted.
3. Small test choices: a `Clock` type alias import for a parametrize annotation, a module-level
   `naive_clock` instead of a lambda, four fixed transfers (two each way) in the sum test.
4. The `InsufficientFundsError` comment reworded to drop "later".

Corrections after code review:

- The plan's Risks section and the first guide 08 §5 wording said the deterministic deadlock
  holds "since Python 3.12". This was never verified (only 3.14 was available) and is probably
  wrong. Guide 08 now attributes it to CPython's fair FIFO `asyncio.Lock`, reproduced on 3.14
  (code review S1). The plan is left as written.
- Review fixes were applied by the orchestrator, not the developer, because they were doc and
  test-literal changes only; no second code review.

Process: the branch is stacked on `feature/006-deposits-and-withdrawals`, not `main`, under the
owner's autopilot instruction; plan and commit approvals were pre-approved under that instruction.

## Review outcome

- **Plan review 1** (approved with changes; no Must fix):
  - S1: the Bank's same-account check can't fail a test at step 7. Resolved: moved to step 9,
    where sorted locks make the test time out without it.
  - S2: `_entry` parameters keyword-only. Resolved in revision 2 and implemented.
  - S3: quote CR 10's return-value criterion and flag the conflict. Resolved in revision 2;
    reported to the owner.
  - S4: mutation I reworded so it doesn't also double-debit the sender. Resolved in revision 2.
  - S5: corrected reason for the shared `WriteCounter`. Resolved in revision 2.
  - Nice to know N1, N2, N4 to N8 recorded in the plan's revision history.
- **Code review 1** (verdict ready; no Must fix):
  - S1: unverified "since Python 3.12" claim in guide 08 §5. Resolved with the reviewer's exact
    wording (fair FIFO lock, reproduced on 3.14).
  - N1 (`MAX_TITLE_LENGTH + 1` in `tests/test_bank.py`), N2 (re-wrap guide 06 §2) and N3
    (comment on `SameAccountTransferError` in the architecture tree): applied.
  - N4 to N7: teaching notes, no change needed.

## Tests

- 383 tests pass (+45 from CR 06's 338): 15 new test functions in `tests/test_account.py`, 10 in
  `tests/test_bank.py`, 2 in `tests/test_exceptions.py`, plus the updated `__all__` test.
- Coverage 100 % overall (609 statements, 118 branches, 0 missed), including `account.py`,
  `bank.py`, `exceptions.py` and `transaction.py`.
- `ruff check .` and `ruff format --check .` clean; `mypy` and `mypy --no-incremental` clean on 28
  source files; release guard passes. `pip-audit` not run (no dependency change).
- Mutation checks by the developer: A (two units of work), C (unit of work before the locks), F /
  G (drop one lock), I (debit the sender early), no locks, request-order locks, no Bank
  same-account check; each made the intended tests fail. Request-order deadlock reproduced 5 of 5
  (plan reviewer), 5 of 5 (developer) and 3 of 3 (code reviewer), all on Python 3.14.

## Lessons learned

- **Deadlock avoidance with a global lock order**: two transfers in opposite directions each hold
  one lock and wait for the other; `sorted` UUIDs fix it:
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **`asyncio.Lock` is not reentrant**, so the same account named twice would wait for itself;
  check before locking (unlike Java's `ReentrantLock`):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **A fair (FIFO) lock makes the deadlock test deterministic**, not flaky; and don't state an
  unverified version fact in a guide (code review S1):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **Three managers in one parenthesised `async with`** are entered left to right and exited right
  to left, so the commit runs while both locks are held (code review N6):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks),
  [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **Testing for deadlocks** with `asyncio.timeout` and a yielding unit of work:
  [08 §9](../../../python-guide/08-async.md#9-testing-async-code).
- **Check everything, then mutate**: atomicity inside the domain object, before the unit of work
  makes it atomic in storage:
  [06 §2](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property).
- **Private means "this class", not "this instance"**: `transfer_to` writes `receiver._balance`;
  name mangling of `__x` is also per class (code review N5):
  [06 §2](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property). Name
  mangling is not in the guide yet (see follow-ups).
- **Keyword-only arguments** against swapping two same-typed values (`_entry`'s `Money`
  arguments, `performed_by`):
  [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **Fail write N of the whole operation** with a counter shared across units of work:
  [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **Dict lookups instead of `if` in tests, `re.escape` for full messages, named functions over
  lambdas** (code review N7): [07 §6](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste),
  [07 §5](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises).
- **AI workflow:** when a plan predicts which test goes red, check the prediction against every
  variant it passes through (code review N4); three independent agents reproduced the deadlock;
  small doc-only review fixes applied by the orchestrator without a developer round:
  [Claude guide 05 flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [orchestration](../../../claude-guide/05-feature-workflow.md#the-orchestration-model).

## Follow-ups

1. **Branching:** after the earlier feature branches merge into `main`, rebase
   `feature/007-transfers` onto `main` before opening its PR.
2. **Owner decision Q1:** confirm keyword-only `performed_by` for `transfer` (the CR writes it
   positionally); if the owner prefers positional, raise a CR to change the signatures of
   `deposit`, `withdraw` and `transfer` together.
3. **Owner decision Q3, in CR 10:** decide whether the transfer endpoint returns both
   transactions, the `TRANSFER_OUT` only, or the transfer ID; returning both would show the
   sender the receiver's balance and name.
4. **CR 10:** the lock registry grows with unknown account IDs (carried from CR 06); decide
   whether to check existence before taking locks.
5. **CR 11:** decide whether closed-receiver and currency-mismatch errors reveal too much about
   another client's account (plan review Nice to know).
6. **Verify on Python 3.12:** run the request-order deadlock variant on 3.12; if it reproduces,
   add "and 3.12" to the last sentence of the fair-lock paragraph in guide 08 §5.
7. **CR 14:** a variable number of locks will need `contextlib.AsyncExitStack` (code review N6).
8. **Guide update:** explain name mangling (`__balance` becomes `_Account__balance`, still
   class-scoped) in [06 §2](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property)
   or [06 §10 traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
9. **Test helpers:** the fakes in `tests/test_bank.py` keep growing (`YieldingUnitOfWork`,
   `GatedUnitOfWork`, `Counting*`); move them to a shared test helper if another test file needs
   them.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner, via `/implement-cr`), 2026-12-13 00:45

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/007-transfers` created from `feature/006-deposits-and-withdrawals` at `0656c84` (`feat: add deposits and withdrawals (CR-006)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/07-transfers.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
  - `request.md` does not mention CR 16 (SQLite persistence, dropped by the owner); it depends only on CR 06.
- **Decisions:** Owner's autopilot instruction: each CR is stacked on the previous feature branch, because CR 07 depends on CR 06 (Deposits and withdrawals), not merged into `main` yet. All agent steps still run. The branch will need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 00:57

- **Outcome:** `plan.md` revision 1 written, status Draft; ready for plan review.
- **What happened:**
  - Domain: new sync `Account.transfer_to(receiver, money, *, client, receiver_client, performed_by, title=None, clock=utc_now)` returns `(outgoing, incoming)`. It runs every check (receiver type, same account, title, the sender's and receiver's `_check_operation`, funds, receiver's new balance against `MAX_AMOUNT`) before mutating, calls the clock once and creates one `transfer_id` with `uuid4()`, builds both entries, then assigns both balances. `_record` is split into `_record` (assigns) and a new `_entry` (only builds a `Transaction`); `_record` keeps its signature.
  - Service: `Bank.transfer(from_account_id, to_account_id, money, *, performed_by, title=None)` guards the three IDs with `_require_uuid`, raises `SameAccountTransferError` before taking any lock (`asyncio.Lock` is not reentrant), then takes `first, second = sorted(...)` locks and the unit of work in one parenthesised `async with (lock, lock, uow)`. It returns only the sender's `TRANSFER_OUT`.
  - New exceptions `SameAccountTransferError` and `InvalidTransferTitleError`, both exported in `banking.__all__`; `MAX_TITLE_LENGTH: Final = 140` in `transaction.py` (not exported). Title rules copy the `Client` name rules: strip, empty or longer than 140 raises, non-`str` raises `TypeError`; the message never contains the title.
  - Tests: atomicity via a `WriteCounter` shared across units of work by `CountingAccounts`, `CountingLedger` and `CountingUnitOfWork` in `tests/test_bank.py`, parametrized `fail_at` 1 to 4 ("fail each write in turn"). Deadlock test: 50 A→B plus 50 B→A transfers in one `asyncio.gather` through `racing_bank` (`YieldingUnitOfWork`) under `asyncio.timeout(1)`; plus a lost-update test mixing transfers and deposits.
  - Mutation checks planned: A (split the transfer over two units of work), C (unit of work before the locks), F / G (drop the receiver's / sender's lock), H (remove the same-account check in `Bank`), I (debit the sender before the receiver checks). Step 9 also has the developer first run locks in request order and watch the deadlock test fail with `TimeoutError` before sorting.
- **Decisions:** Q1 to Q14 use the architect's defaults, pre-approved by the owner on autopilot. Key ones: Q1 `performed_by` and `title` keyword-only (flagged to the owner again, since the request writes `performed_by` positionally; same as CR 06 Q1); Q2 account IDs positional in from, to order; Q3 return `TRANSFER_OUT` only so the receiver's balance and name don't leak; Q4 rules in the sync domain; Q5 same-account check in both `Bank` and `Account`; Q6 blank title raises rather than becoming `None`; Q9 one timestamp and one `transfer_id`; Q10 same `performed_by` on both entries; Q11 fixed two-lock `async with`, no `AsyncExitStack`; Q12 fakes stay in `tests/test_bank.py`; Q14 `Bank.__repr__` unchanged. Main risk: the request-order deadlock is deterministic only through `asyncio.Lock`'s FIFO first-waiter hand-off; if it doesn't time out, the fallback is a deterministic variant using `GatedUnitOfWork` to hold the receiver's lock. CR 16 (dropped) is out of scope.
- **Artifacts:** [plan.md](plan.md). Planned changes: `src/banking/exceptions.py`, `transaction.py`, `account.py`, `bank.py`, `__init__.py`; `tests/test_exceptions.py`, `test_account.py`, `test_bank.py` (and the `__all__` test); `docs/project/architecture.md`, `docs/python-guide/06`, `07`, `08`. No code changed yet (`git status`: only feature docs).

### 3. Plan review 1 (python-reviewer), 2026-12-13 01:03

- **Outcome:** Approved with changes; no Must-fix, five Should-fix, eight Nice-to-know. Architect to revise `plan.md` to revision 2.
- **What happened:**
  - Reviewer built a throwaway prototype (the plan's designs, fakes and key tests) in the session scratchpad. All 337 existing tests stayed green with the `_record` / `_entry` split; ruff and mypy strict clean; with the prototype tests the suite reached 352 tests, 99 % coverage.
  - Deadlock test: with request-order locks it failed with `TimeoutError` after about 1.09 s in 5 of 5 runs; with `sorted(...)` it passes in milliseconds. Only Python 3.14 was available, so 3.12 / 3.13 were not run by hand.
  - Mutations C, F, G and H fail as predicted; F and G also break the deadlock test (opposite transfers race on the unlocked account). Mutation A (split into two units of work) is caught by the shared `WriteCounter` (`third-write` and `fourth-write` fail).
  - Two claims not confirmed: the Bank's same-account guard can't fail a test at step 7 (see S1), and a per-unit-of-work counter does not pass a split `Bank` (see S5).
- **Decisions:** Should-fix items for revision 2:
  - S1: move the `Bank` same-account check to step 9. Before the locks exist, `Account.transfer_to`'s own check raises the same error, so the test passes with or without the Bank line; it only fails (with `TimeoutError`, one lock taken twice) once sorted locks are in.
  - S2: make every `_entry` parameter after `self` keyword-only, because `money` and `balance_after` are both `Money` and a swap would type-check.
  - S3: quote CR 10's criterion "returns both transactions / the transfer ID (201)" in Q3 and the CR 10 note, and state the conflict for the owner: returning only `TRANSFER_OUT` satisfies the transfer-ID reading; returning both would show the sender the receiver's balance and name.
  - S4: reword mutation I as "move `self._balance = sender_after` up to right after computing it", so it does not also double-debit the sender and break the happy path.
  - S5: correct the reason for sharing the counter: a per-unit-of-work counter fails a split `Bank` with `DID NOT RAISE`, not by passing; the shared counter fails it for the right reason (the sender's half already committed).
  - Nice-to-know points left to the architect, including: full message in the full-receiver test `match=`; optionally run the request-order variant on 3.12; Q2 positional from / to IDs are a reasonable exception; CR 11 should decide whether closed-receiver and currency-mismatch errors reveal too much.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1). `git status`: only feature docs changed; no code.

### 4. Plan revision 2 (architect), 2026-12-13 01:07

- **Outcome:** `plan.md` revision 2 written; all five Should-fix items and all Nice-to-know items addressed; design unchanged.
- **What happened:**
  - S1: the `Bank` same-account check moves from step 7 to step 9, where sorting the locks turns `test_transfer_to_same_account_raises_and_stores_nothing` red with `TimeoutError`. This red step replaces mutation H.
  - S2: every `_entry` parameter after `self` is keyword-only; `transfer_to` and `_record` call it by keyword.
  - S3: CR 10's "returns both transactions / the transfer ID (201)" criterion is quoted, with a "For the owner" note. `Bank.transfer` still returns only `TRANSFER_OUT`, so the sender doesn't see the receiver's balance or name; the owner can decide otherwise in CR 10.
  - S4: mutation I reworded (move `self._balance = sender_after` up to right after computing it). S5: the reason for the shared `WriteCounter` corrected (a per-unit-of-work counter fails a split `Bank` only through `DID NOT RAISE`).
  - Prototype facts from the review recorded (mutations F and G also fail the deadlock test; the deadlock test must use `racing_bank`; request-order deadlock reproduced 5 of 5 on 3.14), plus Nice-to-know items N1, N2, N4 to N8 in the plan's revision history.
- **Decisions:** No second plan review round: there was no Must-fix, and every Should-fix was applied as the reviewer proposed. New Alternatives rows record the rejected revision 1 choices (positional `_entry`, Bank check in step 7).
- **Artifacts:** [plan.md](plan.md) (revision 2, see its Revision history), [reviews/plan-review-1.md](reviews/plan-review-1.md). `git status`: only feature docs changed; no code.

### 5. Plan approved (owner), 2026-12-13 01:07

- **Outcome:** Plan revision 2 approved; status set to Approved; feature moves to In progress.
- **What happened:**
  - The plan was pre-approved under the owner's autopilot instruction; the orchestrator set the plan status to Approved.
  - Two items are flagged to the owner in the thread for a later look: Q1 (`performed_by` is keyword-only, although the request writes it positionally) and Q3 / S3 (`Bank.transfer` returns `TRANSFER_OUT` only, versus CR 10's "both transactions / the transfer ID").
- **Decisions:** Approve revision 2 as written, under autopilot. Q1 and Q3 / S3 stay as planned unless the owner overrides them.
- **Artifacts:** [plan.md](plan.md)

### 6. Implementation (developer), 2026-12-13 01:13

- **Outcome:** All 10 plan steps done test-first; 383 tests pass (+45), 100 % coverage; ready for code review.
- **What happened:**
  - Source: `SameAccountTransferError` and `InvalidTransferTitleError` (exported in `banking.__all__`), `MAX_TITLE_LENGTH`, `Account.transfer_to`, the `_record` / `_entry` split with keyword-only `_entry` arguments, `_validated_title`, and `Bank.transfer`.
  - Tests: new fixtures plus `WriteCounter`, `CountingAccounts`, `CountingLedger` and `CountingUnitOfWork` in `tests/test_bank.py`. Docs updated: `architecture.md`, guide 08 §5 and §9, 07 §7, 06 §2 and §7.
  - Red steps and mutations, all as predicted: mutation I failed exactly 2 tests; mutation A failed `third-write` and `fourth-write` for the right reason; with no locks all 3 concurrency cases failed; with request-order locks the deadlock test hit `TimeoutError` in 5 of 5 runs on Python 3.14.10; sorted locks without the `Bank` same-account check gave `TimeoutError` on the same-account test, and adding the check made everything green; mutation C failed all 3 cases; mutations F and G each failed exactly 2 tests.
  - Checks: `pytest --cov=banking` 383 passed, 100 % (609 statements, 118 branches); `ruff check`, `ruff format --check`, `mypy` and `mypy --no-incremental` clean on 28 files. `pip-audit` not run (no dependency change).
  - `git diff --stat` (tracked files): 14 files, 1217 insertions, 38 deletions; `request.md` staged as a rename from the inbox; `notes.md`, `plan.md`, `reviews/` untracked.
- **Decisions:** Deviations from the plan:
  1. Correction to the plan's red-step prediction (S1): the same-account test also hangs with request-order locks, not only with sorted ones, because one account named twice takes the same `asyncio.Lock` twice. The code is exactly as planned and the guide 08 wording already matches.
  2. The `# CR 07` comments on `transfer_id` / `title` were replaced by short descriptions instead of being deleted.
  3. Small test-code choices: a `Clock` type alias, a module-level `naive_clock`, and four fixed transfers in the sum test.
  4. The `InsufficientFundsError` comment was reworded.
  - Open: Python 3.12 not available, so "deterministic since 3.12" (the request-order deadlock) is not verified on 3.12. Carried to CR 10: lock registry growth and the return-value reading (Q3 / S3).
- **Artifacts:** [plan.md](plan.md); changed `src/banking/__init__.py`, `account.py`, `bank.py`, `exceptions.py`, `transaction.py`; `tests/test_account.py`, `test_bank.py`, `test_exceptions.py`, `test_package.py`; `docs/project/architecture.md`, `docs/python-guide/06-pythonic-practices.md`, `07-testing.md`, `08-async.md`.

### 7. Code review 1 (python-reviewer), 2026-12-13 05:03

- **Outcome:** Verdict ready; no Must-fix, one Should-fix (S1), seven Nice-to-know (N1 to N7).
- **What happened:**
  - Reviewer re-ran every check on Python 3.14.10: 383 passed, coverage 100 % (609 statements, 118 branches, 0 missed); `ruff check`, `ruff format --check`, `mypy` and `mypy --no-incremental` clean on 28 source files.
  - Independent deadlock check in the session scratchpad: a `Bank` subclass with request-order locks hit `TimeoutError` in 3 of 3 runs; the real sorted `Bank.transfer` passed 3 of 3.
  - Private-data grep over the diff and the feature folder: no hits.
  - S1: guide 08 §5 says the deterministic deadlock holds "since Python 3.12". That is unverified (only 3.14 was available) and probably wrong, since the fair-scheduling guard in `Lock.acquire` is older than 3.12. Fix: describe CPython's fair (FIFO) `asyncio.Lock` instead, link the 3.12 source as the oldest supported version, and say the tests reproduce it on 3.14.
  - N1: use `"x" * (MAX_TITLE_LENGTH + 1)` in `tests/test_bank.py` instead of a literal 141. N2: one unwrapped 122-character line in guide 06 §2. N3: add a comment to `SameAccountTransferError` in the `architecture.md` exceptions tree. N4 to N7: teaching notes (why the same-account test also hangs with request-order locks; class-scoped privacy and name mangling; the exit order of a three-manager `async with`; the tests' shape).
  - All four implementation deviations judged justified. The plan's Risks section also says "since 3.12"; the plan is not rewritten, so the correction is recorded here.
- **Decisions:** Apply S1 before the commit; N1 to N3 optional touch-ups in the same pass.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md). `git diff --stat HEAD`: 15 files, 1221 insertions, 41 deletions (including the staged `request.md` rename); `notes.md`, `plan.md`, `reviews/` untracked.

### 8. Review fixes (orchestrator), 2026-12-13 05:03

- **Outcome:** S1, N1, N2 and N3 applied; all checks green.
- **What happened:**
  - S1: guide 08 §5 now uses the reviewer's exact wording: CPython's `asyncio.Lock` is *fair*, linked to `asyncio/locks.py` on the 3.12 branch, reproduced on Python 3.14.
  - N1: `tests/test_bank.py` imports `MAX_TITLE_LENGTH` and uses `"x" * (MAX_TITLE_LENGTH + 1)` in the `title-too-long` case.
  - N2: the guide 06 §2 paragraph re-wrapped. N3: `├── SameAccountTransferError   # transfer from an account to itself` in the `architecture.md` tree.
  - Re-run: 383 passed, 100 % coverage; `ruff check` and `ruff format --check` clean; `mypy --no-incremental` clean; release guard passes.
- **Decisions:** The orchestrator made the fixes itself: they are doc and test-literal changes only, so there was no developer round and no second code review.
- **Artifacts:** `docs/python-guide/08-async.md`, `docs/python-guide/06-pythonic-practices.md`, `docs/project/architecture.md`, `tests/test_bank.py`.

### 9. Commit approved (owner), 2026-12-13 05:03

- **Outcome:** Commit approved; status Done.
- **What happened:**
  - Pre-approved under the owner's autopilot instruction.
  - Commit message: `feat: add transfers between accounts (CR-007)` on `feature/007-transfers`, stacked on `feature/006-deposits-and-withdrawals` (`0656c84`).
  - Q1 (keyword-only `performed_by`) and Q3 (`Bank.transfer` returns `TRANSFER_OUT` only; CR 10 decides) are reported to the owner.
- **Decisions:** Commit as is; Q1 and Q3 stay as planned unless the owner overrides them.
- **Artifacts:** All files listed under "What changed".
