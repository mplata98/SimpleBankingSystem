# Notes for CR-006: Deposits and withdrawals

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add deposits and withdrawals (CR-006)` on `feature/006-deposits-and-withdrawals`, stacked on `feature/005-bank-clients-and-accounts` (`52eaa00`); the hash is in `git log` for this file

`Bank.deposit(account_id, money, *, performed_by)` and `Bank.withdraw(...)` change an account's
balance and append the returned `Transaction` in one unit of work, through one private helper
`_change_balance` that takes the unbound `Account.deposit` / `Account.withdraw` (typed by the
callback Protocol `_BalanceOperation`). A per-account `asyncio.Lock` (a `defaultdict` registry on
the `Bank`) encloses the whole read-check-write, including the commit, so concurrent withdrawals
cannot overdraw an account while operations on different accounts do not wait for each other.

## What changed

| File | Change |
| --- | --- |
| `src/banking/bank.py` | Adds `_BalanceOperation` (callback Protocol), the `_locks` registry, `deposit`, `withdraw`, `_change_balance` and `_lock_for`; lock and unit of work in one parenthesised `async with`, lock first |
| `tests/test_bank.py` | 15 new test functions (27 cases), `opened_account` and `racing_bank` fixtures, the `OPERATIONS` parametrize mark, and the fakes `YieldingUnitOfWork`, `GatedUnitOfWork`, `CrashingAccountUpdates`, `CrashingAccountUpdatesUnitOfWork` |
| `docs/project/architecture.md` | Documents deposit/withdraw, the per-account locks (held across the commit), `performed_by` guard before the lock, and the unknown-ID lock note for CR 10 |
| `docs/python-guide/06-pythonic-practices.md` | §5: callback Protocols with the real `_BalanceOperation` code and the positional-only `/` |
| `docs/python-guide/07-testing.md` | §10: race tests need a yield point (`YieldingUnitOfWork`) |
| `docs/python-guide/08-async.md` | §1, §2, §5 (lock registry, combined `async with` and exit order), §9 (concurrency tests, lost-update example) |
| `docs/project/features/README.md` | Backlog row 006 added and kept current |
| `docs/project/inbox/06-deposits-and-withdrawals.md` → `docs/project/features/006-deposits-and-withdrawals/request.md` | CR moved unchanged |
| `docs/project/features/006-deposits-and-withdrawals/plan.md` | Plan, revision 2 (Approved) |
| `docs/project/features/006-deposits-and-withdrawals/reviews/plan-review-1.md`, `code-review-1.md` | Review reports, verbatim |
| `docs/project/features/006-deposits-and-withdrawals/notes.md` | This record |

## Decisions and deviations from the plan

Decisions (plan, revision 2):

- **`performed_by` keyword-only and required (Q1)**, although the CR writes it positionally:
  two same-typed `UUID` arguments could swap silently. Matches `Bank(*, ...)` and
  `Account.deposit`, and closes CR 05 follow-up 2. Flagged to the owner with the plan and again
  with this commit.
- **One helper for both operations (Q8):** `_change_balance` takes the unbound `Account` method,
  typed by the private callback Protocol `_BalanceOperation` (positional-only `/` so the `self`
  name doesn't have to match).
- **Lock registry (Q3, Q4):** `defaultdict(asyncio.Lock)` on the `Bank`, created on first use,
  never removed. Unknown IDs leave an unused lock behind; left for CR 10.
- **Lock encloses the commit:** after plan review 1 M1, one parenthesised
  `async with (self._lock_for(account_id), self._new_uow() as uow):`. The first manager listed is
  the outer one, so the commit in the unit of work's `__aexit__` runs before the lock is
  released. Nested `async with` was rejected (ruff `SIM117`), and so was `# noqa: SIM117`
  (teaches silencing the linter).
- **Check order (Q5, Q6):** ID type guards (`account_id` and `performed_by` via
  `_require_uuid`), then lock, unit of work, account lookup, client lookup, domain checks. Guards
  run before the lock, so the registry is keyed only by `UUID`s (plan review 1 S2).
- **`open_account` and `rename_client` take no lock (Q7).**
- **Race tests need a yield point (Q9):** the in-memory repositories never suspend, so the plain
  `bank` fixture passes even without a lock. `YieldingUnitOfWork` (`await asyncio.sleep(0)`
  before commit, no `try` / `finally`) lets the race happen; `GatedUnitOfWork` shows another
  account does not wait for a locked one (Q12).
- **`gather(..., return_exceptions=True)`** for the ten withdrawals, five expected to fail;
  `TaskGroup` for the different-accounts test; `asyncio.timeout(1)` as a hang guard (Q10, Q11).
- **Out of scope:** multi-instance safety (CR 16, dropped from 1.0.0); `__repr__` unchanged;
  fakes stay in `tests/test_bank.py` (Q13 to Q15).

Deviations during implementation (all judged justified in code review 1):

- One module-level `OPERATIONS` parametrize mark reused by 8 tests, mirroring
  `tests/test_account.py`, instead of repeating the decorator.
- `opened_account` serves as the first account in the different-accounts test; only the second
  is opened in the test.
- Extra explanatory comments and docstring wording; `GatedUnitOfWork.__aexit__` has the full
  typed signature where the plan sketch had placeholders.

Process: the branch is stacked on `feature/005-bank-clients-and-accounts`, not `main`, under the
owner's autopilot instruction; plan and commit approvals were pre-approved under that
instruction.

## Review outcome

- **Plan review 1** (approved with changes):
  - Must fix 1: nested `async with` fails ruff `SIM117`. Resolved in plan revision 2 with one
    parenthesised `async with`, lock first; mutation C and the guide 08 §5 example updated.
  - Should fix 2: architecture.md must say `performed_by` is guarded and guards run before the
    lock. Resolved in plan revision 2 and implemented.
  - Nice to know N1 to N7 applied in revision 2.
- **Code review 1** (verdict ready): no Must fix, no Should fix. Nice to know N1 to N8 are
  teaching points; N6 (over-maximum message without currency, pre-existing) and N5 (lock registry
  growth) are follow-ups. No fix round was needed.

## Tests

- 338 tests pass (+27 cases from 15 new test functions in `tests/test_bank.py`).
- Coverage 100% overall (547 statements, 102 branches, 0 missed), including `src/banking/bank.py`.
- `ruff check .` and `ruff format --check .` clean; `mypy` and `mypy --no-incremental` clean on
  28 source files.
- Mutation checks by the developer (A, B, C, D, no lock, each guard off) and repeated by the
  reviewer in a scratch copy (no lock, C, D, `performed_by` guard removed): each made the
  intended tests fail.

## Lessons learned

- **Per-account `asyncio.Lock` in a `defaultdict`**, created lazily; since Python 3.10 a lock binds
  to the running loop when first contended (code review N7):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **The lock must enclose the commit**; in a combined `async with (a, b):` the first manager is the
  outer one and exits last, like try-with-resources; ruff `SIM117` prefers this form over nesting:
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **Callback Protocols and the positional-only `/`**, so an unbound method (first parameter
  `self`) matches (code review N4):
  [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol).
- **Functions and unbound methods as values**: a template method without inheritance, where Java
  would use an abstract method or a `BiFunction` (code review N8):
  [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **Keyword-only arguments** to prevent swapping two same-typed values (Q1):
  [06 §7](../../../python-guide/06-pythonic-practices.md#7-exceptions),
  [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **A race test needs a yield point**: fakes that never suspend hide a missing lock; the
  lost-update example (balance 80.00 with 11 ledger entries):
  [08 §9](../../../python-guide/08-async.md#9-testing-async-code),
  [07 §10](../../../python-guide/07-testing.md#10-async-tests).
- **`gather(..., return_exceptions=True)` vs `TaskGroup`** when failures are expected, and
  `asyncio.timeout` as a hang guard:
  [08 §3](../../../python-guide/08-async.md#3-running-things-concurrently),
  [08 §4](../../../python-guide/08-async.md#4-timeouts-and-cancellation),
  [08 §9](../../../python-guide/08-async.md#9-testing-async-code).
- **Structured concurrency**: a failing `TaskGroup` test cancels its stuck child, so it can't hang
  (code review N1); cancellation inside a fake must not commit (no `try` / `finally` around
  `sleep(0)`): [08 §3](../../../python-guide/08-async.md#3-running-things-concurrently),
  [08 §4](../../../python-guide/08-async.md#4-timeouts-and-cancellation).
- **`StopIteration` inside a coroutine becomes `RuntimeError`** (PEP 479; code review N2): not in
  the guide yet (see follow-ups).
- **A shared parametrize mark** (`OPERATIONS`) instead of copying the decorator:
  [07 §6](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Fail each write in turn** with failing fakes to prove atomicity:
  [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **AI workflow:** the plan reviewer prototyped the design in a scratchpad and caught a lint
  failure (`SIM117`) before any code was written; developer and reviewer both ran mutation
  checks to prove the tests can fail; the feature ran on autopilot, stacked on the previous
  feature branch: [Claude guide 05 flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [branches](../../../claude-guide/05-feature-workflow.md#branches-and-pull-requests).

## Follow-ups

1. **Branching:** after the earlier feature branches (CR 01 to CR 05 and the CR 16 drop commit)
   merge into `main`, rebase `feature/006-deposits-and-withdrawals` onto `main` before opening its
   PR.
2. **Owner decision Q1:** confirm keyword-only `performed_by` for `deposit` / `withdraw` (the CR
   writes it positionally); if the owner prefers positional, raise a CR to change the signature
   and guide 08 §9.
3. **Consistent over-maximum message (code review N6):** make `Money.__post_init__`
   (`src/banking/money.py`) raise `InvalidAmountError` with the `Money`, so the message includes
   the currency like the other `InvalidAmountError` messages; update the pinned message in
   `tests/test_bank.py` and the CR 01 tests.
4. **CR 10:** `deposit` / `withdraw` with an unknown account ID leave an unused lock in `_locks`
   (plan Q4, code review N5); decide whether to check existence before taking the lock, since
   HTTP callers can send random IDs.
5. **CR 12:** open question from the plan: a per-key lock in the idempotency layer, or the
   idempotency key passed into `Bank`.
6. **CR 07:** a transfer takes both accounts' locks in sorted ID order; reuse `YieldingUnitOfWork`
   / `GatedUnitOfWork` and the mutation-check approach; move the fakes to a shared test helper
   if another test file needs them.
7. **Guide update:** explain PEP 479 (`StopIteration` raised inside a coroutine or generator
   becomes `RuntimeError`) in [08 §9](../../../python-guide/08-async.md#9-testing-async-code) or
   [06 §10 traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
8. **Optional tidy (code review N3):** shorten the "Fakes for the concurrency tests" section
   comment in `tests/test_bank.py` to one line, since the `YieldingUnitOfWork` docstring says the
   same.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner, via `/implement-cr`), 2026-12-13 00:22

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/006-deposits-and-withdrawals` created from `feature/005-bank-clients-and-accounts` at `52eaa00` (`feat: add bank service for clients and accounts (CR-005)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/06-deposits-and-withdrawals.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
  - `request.md` still mentions CR 16 (SQLite persistence), which the owner has dropped; the CR text is not rewritten, per the transparent-process rule.
- **Decisions:** Owner's autopilot instruction ("Run every cr staggered on the old branch"): each CR is stacked on the previous feature branch, because CR 06 depends on CR 05 (Bank service), not merged into `main` yet. All agent steps (plan, plan review, implementation, code review, scribe) still run. The branch will need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 00:29

- **Outcome:** `plan.md` revision 1 written, status Draft; 15 open questions (Q1 to Q15) answered with defaults, pre-approved under the owner's autopilot instruction.
- **What happened:**
  - Design: `Bank.deposit(account_id, money, *, performed_by)` and `Bank.withdraw(...)` return the `Transaction`. Both go through one private helper `_change_balance`, which takes the unbound `Account.deposit` / `Account.withdraw`, typed by a private callback `Protocol` `_BalanceOperation` (Q8).
  - Concurrency: a per-account `asyncio.Lock` in `collections.defaultdict(asyncio.Lock)` on the `Bank` (`_lock_for(account_id)`), created on first use and never removed (Q3, Q4). The lock is held around the whole unit-of-work block, including the commit in `__aexit__` (CR 04 Q15).
  - Key finding (Q9): the in-memory repositories never yield, so ten "concurrent" withdrawals through the plain `bank` fixture pass even without a lock. The plan adds a `YieldingUnitOfWork` fake (`await asyncio.sleep(0)` before commit) so the race can happen and the test can fail. A second fake, `GatedUnitOfWork` (events in `__aexit__`), shows that an operation on another account does not wait for a locked account (Q12).
  - Mutation checks for the developer to run and report: A (update and append in separate units of work: ledger-crash test fails), B (the reverse: account-crash test fails), C (lock inside the unit of work, so commit after release: both race tests fail), D (one shared lock: the different-accounts test times out).
  - Docs to update: `architecture.md`, python-guide pages 08 (§2, §5, §9), 07 (§10) and 06 (§5, callback protocols).
- **Decisions:**
  - Q1 (flagged for the owner): `performed_by` is keyword-only and required, while the CR writes it positionally. Two same-typed `UUID` arguments could swap silently; this matches `Bank(*, ...)` and `Account.deposit`, and closes CR 05 follow-up 2 (one `performed_by` style for the whole API).
  - Q5 and Q6: `performed_by` and `account_id` guarded with `_require_uuid`; check order is ID guards, lock, unit of work, account lookup, client lookup, domain checks.
  - Q7: `open_account` and `rename_client` take no lock.
  - Q10 and Q11: `asyncio.gather(..., return_exceptions=True)` for the ten withdrawals (five are expected to fail), `TaskGroup` for the other test; `asyncio.timeout(1)` as a hang guard.
  - Q13 to Q15: tests close an account through `new_uow`; the fakes stay in `tests/test_bank.py`; `__repr__` unchanged.
  - The request's note that multi-instance safety comes with CR 16 is out of scope, because CR 16 (SQLite) was dropped from 1.0.0.
  - Q4 follow-up for CR 10: unknown IDs leave unused locks in the registry; an existence check before taking the lock is suggested there.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 00:34

- **Outcome:** Approved with changes: 1 Must fix, 1 Should fix, 8 Nice to know. The reviewer says no second round is needed if only these change.
- **What happened:**
  - The reviewer checked revision 1 with a throwaway prototype in the session scratchpad (copy of `src/` and `tests/` plus the plan's design and tests), under mypy strict, pytest and ruff: 333 tests passed.
  - Confirmed: `Account.deposit` / `Account.withdraw` type-check as the `_BalanceOperation` callback Protocol; without the lock the plain `bank` fixture still passes; `YieldingUnitOfWork` makes both race tests fail without the lock (withdrawals: balance 80.00 with 11 ledger entries; deposits: 110.00 instead of 200.00); mutation C is caught; `GatedUnitOfWork` with `asyncio.timeout(1)` turns mutation D into a `TimeoutError` after about 1 s; `gather(..., return_exceptions=True)` types as `list[Transaction | BaseException]`; every error message in the plan's table matches.
  - Must fix 1: the nested `async with` (lock, then unit of work) in `_change_balance` fails ruff `SIM117`. Fix: one parenthesised `async with (self._lock_for(account_id), self._new_uow() as uow):`; managers exit right to left, so the commit still happens inside the lock. Step 1, mutation C (now "swap the two managers"), the guide 08 §5 example and the Reasoning wording must match.
  - Should fix 2: the architecture.md "ID type guards" bullet must say `performed_by` is guarded too and that guards run before the lock, so the lock registry is keyed only by `UUID`s.
  - Nice to know: `ruff format` joins `withdraw`'s signature onto one line; do not wrap `YieldingUnitOfWork`'s `sleep(0)` in `try/finally` (a cancelled operation would commit); `Iterator` import only if `units` is annotated (else F401); `gated_bank` must serve both operations, since a second `Bank` has its own locks; say "concurrently", not "in parallel", in architecture.md; rephrase the CR 12 note as an open question (per-key lock in the idempotency layer vs. key passed into `Bank`); mention the 11-entry ledger in guide 08 §9; a list of things the plan gets right.
- **Decisions:** Reviewer rejected `# noqa: SIM117` as the fix, because it would teach silencing the linter where the idiomatic form says the same thing. Next step: the architect revises the plan to revision 2.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md)

### 4. Plan revision 2 (architect), 2026-12-13 00:37

- **Outcome:** `plan.md` revised to revision 2, addressing M1, S2 and N1 to N7 from plan review 1; design otherwise unchanged.
- **What happened:**
  - M1: `_change_balance` now uses one parenthesised `async with (self._lock_for(account_id), self._new_uow() as uow):`, lock listed first. Managers exit right to left, so the commit (unit of work `__aexit__`) still happens inside the lock. Step 1 starts with a plain `async with self._new_uow() as uow:`; step 5 adds the lock as the first manager. Mutation C is now "swap the two managers". The guide 08 §5 update shows the combined form plus the "first listed is outer" sentence. The Alternatives table gains two rows: nested `async with` (fails ruff `SIM117`) and nested with `# noqa: SIM117` (teaches silencing the linter).
  - S2: the architecture.md row now extends the CR 05 "ID type guards" bullet: `performed_by` is guarded too, and the guards run before the lock, so the lock registry is keyed only by `UUID`s.
  - N1 to N7 applied: one-line `withdraw` signature (N1); a comment in `YieldingUnitOfWork` explaining why there is no `try` / `finally` (N2); `Iterator` import dropped, `units` inferred (N3); `gated_bank` serves both operations (N4); "concurrently", not "in parallel", in architecture.md (N5); the CR 12 note rephrased as an open question (N6); the concrete lost-update example (balance 80.00, 11 ledger entries) in step 5 and guide 08 §9 (N7).
  - Revision history row 2 added in `plan.md`.
- **Decisions:** No second plan review round, because the reviewer said none is needed if only these items change.
- **Artifacts:** [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan approved (owner), 2026-12-13 00:37

- **Outcome:** Plan revision 2 approved; status set to Approved by the orchestrator.
- **What happened:**
  - Pre-approved under the owner's autopilot instruction ("Run every cr staggered on the old branch. Bypass permissions"); no separate owner message for this plan.
  - Q1 (`performed_by` keyword-only and required, where the CR writes it positionally) is flagged to the owner in the thread.
- **Decisions:** Implementation may start on `feature/006-deposits-and-withdrawals`. Q1 stays as planned unless the owner objects.
- **Artifacts:** [plan.md](plan.md)

### 6. Implementation (developer), 2026-12-13 00:41

- **Outcome:** All 8 plan steps done test-first; 338 tests pass (+27), 100% coverage; ruff and mypy clean. Status stays In progress, pending code review.
- **What happened:**
  - `src/banking/bank.py`: adds the private callback Protocol `_BalanceOperation`, `_locks` (`Final[defaultdict[UUID, asyncio.Lock]]`), `deposit` and `withdraw` (both `(account_id, money, *, performed_by) -> Transaction`), `_change_balance` and `_lock_for`. The lock and the unit of work share one parenthesised `async with`, lock listed first, so the commit happens inside the lock.
  - `tests/test_bank.py`: 15 new test functions (27 cases with parametrize), the `opened_account` and `racing_bank` fixtures, and four fakes: `YieldingUnitOfWork`, `GatedUnitOfWork`, `CrashingAccountUpdates` and `CrashingAccountUpdatesUnitOfWork`.
  - Docs updated: `docs/project/architecture.md`, python-guide 08 §1, §2, §5 and §9, 07 §10, 06 §5.
  - Mutation checks, all reverted: A (update and append in separate units of work) failed the 2 ledger-crash cases; B (the reverse) failed the 2 account-crash cases; C (managers swapped) failed both concurrency tests; D (one shared lock) failed the different-accounts test with a `TimeoutError` after about 1 s. With no lock at all, the plain `bank` fixture still passes, while `racing_bank` fails (withdrawals: 80.00 with 11 ledger entries; deposits: 110.00). Turning off each guard failed its tests.
  - Final checks: `pytest --cov=banking` 338 passed, 100% coverage (547 statements, 102 branches); `ruff check .` and `ruff format --check .` clean; `mypy` and `mypy --no-incremental` clean on 28 files.
  - `git diff --stat` (tracked files): 7 files, 695 insertions, 56 deletions (`bank.py` +107, `test_bank.py` +418, `08-async.md` 136 lines changed, `architecture.md` 52, `06-pythonic-practices.md` +29, `07-testing.md` 8, features `README.md` 1).
- **Decisions:** Deviations from the plan, all minor:
  - One shared `OPERATIONS` parametrize mark for the deposit/withdraw cases, following the existing convention in `tests/test_account.py`.
  - `opened_account` serves as the "first" account in the different-accounts test, instead of opening a separate one.
  - Small added comments and docstring wording beyond the plan text.
- **Artifacts:** [plan.md](plan.md), `src/banking/bank.py`, `tests/test_bank.py`, `docs/project/architecture.md`, `docs/python-guide/06-pythonic-practices.md`, `docs/python-guide/07-testing.md`, `docs/python-guide/08-async.md`

### 7. Code review 1 (python-reviewer), 2026-12-13 00:43

- **Outcome:** Verdict ready: no Must fix, no Should fix, 8 Nice to know.
- **What happened:**
  - Reviewer's checks: `pytest --cov=banking` 338 passed, 100% coverage (547 statements, 102 branches); `ruff check .`, `ruff format --check .`, `mypy` and `mypy --no-incremental` clean on 28 files; private-data scan of changed and new files found nothing.
  - Mutation checks repeated by the reviewer in a scratch copy (not the working tree): no lock (2 failed), C managers swapped (2 failed), D one shared lock (1 failed by the 1 s timeout), `performed_by` guard removed (2 failed).
  - All CR acceptance criteria mapped to tests; the four plan deviations (shared `OPERATIONS` mark, `opened_account` as first account, extra comments, full `__aexit__` signature) judged justified.
  - Nice to know N1 to N8 are teaching points: TaskGroup cancels a stuck child so the test can't hang (N1); `next(units)` and PEP 479 (N2); duplicated fake comment (N3); why `_BalanceOperation` needs `/` (N4); lock registry growth for unknown IDs, still open for CR 10 (N5); `asyncio.Lock` binding to the loop (N7); comparison with Java's template method (N8).
  - N6: the over-maximum `InvalidAmountError` message has no currency, because `Money.__post_init__` (`src/banking/money.py`, CR 01) raises with the `Decimal`; the test pins today's message. Possible follow-up CR.
  - `git status` / `git diff --stat` unchanged from implementation: 7 tracked files, 695 insertions, 56 deletions, plus the staged CR rename and untracked feature records.
- **Decisions:** No fix round needed.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 8. Commit approved (owner), 2026-12-13 00:43

- **Outcome:** Commit approved; status Done.
- **What happened:**
  - Pre-approved under the owner's autopilot instruction; no separate owner message.
  - Commit message: `feat: add deposits and withdrawals (CR-006)`, on `feature/006-deposits-and-withdrawals`, stacked on `feature/005-bank-clients-and-accounts` (`52eaa00`).
  - No review fixes were needed, so there was no fix round.
  - Q1 (keyword-only `performed_by`) is reported to the owner with this commit.
- **Decisions:** Summary sections written before the commit so the record is committed with the code.
- **Artifacts:** [notes.md](notes.md), [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md), [reviews/code-review-1.md](reviews/code-review-1.md)
