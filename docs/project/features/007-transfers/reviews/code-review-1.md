# Code review

> Reviewer: python-reviewer agent, code mode, round 1. Feature: CR 07 Transfers between accounts.
> Checked against [request.md](../request.md) and [plan.md](../plan.md) (revision 2, Approved).
> Scope: the uncommitted working tree on `feature/007-transfers` (`git diff`); files in
> `docs/project/features/` read as context only.

## Summary

The implementation matches revision 2 of the plan almost line for line. Every acceptance
criterion is implemented and tested, and every check passes. The domain/service split is clean:
`Account.transfer_to` holds the rules and "build both, assign both last"; `Bank.transfer` adds
only ID guards, the same-account check before locking, sorted locks and one unit of work. I
found no bugs. One wording issue in guide 08 should be fixed before the commit (the developer
asked about it). The other points are small teaching notes.

## Checks run

All run by the reviewer with the project's `.venv`, on Python 3.14.10 (the only interpreter
installed; `requires-python = ">=3.12"`):

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 383 passed in 0.52 s; coverage **100 %** (609 statements, 118 branches, 0 missed); the 90 % gate is met |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 35 files already formatted |
| `mypy` | Success: no issues found in 28 source files |
| `mypy --no-incremental` | Success: no issues found in 28 source files |

**Independent deadlock check.** I wrote a throwaway script in the session scratchpad (not in the
repo). It subclasses `Bank` with a request-order `transfer` (`async with (lock(from),
lock(to), uow)`) and runs the same 50 + 50 opposite transfers through a yielding unit of work
under `asyncio.timeout(1)`. Request order hit `TimeoutError` in 3 of 3 runs; the real
`Bank.transfer` (sorted) passed in 3 of 3. This confirms that the committed test bites and that
the guide's step-by-step trace is right.

**Private-data rule (hard rule in `CLAUDE.md`).** I grepped the full diff and the feature folder
for local paths, user or host names, email addresses, IP addresses, keys, tokens and passwords.
There are no hits. The only `@` matches are `@balance.setter` and `@pytest...` decorators. The
test names "Ann Smith" / "Ben Jones" are the project's existing fictional placeholders. Nothing
to fix.

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| `await bank.transfer(from_account_id, to_account_id, money, performed_by, title=None)` | `Bank.transfer` in `src/banking/bank.py` (`performed_by` keyword-only, plan Q1) | `test_transfer_moves_money_and_returns_outgoing_entry`, `test_transfer_with_string_id_raises_type_error` |
| `TRANSFER_OUT` + `TRANSFER_IN`, one `transfer_id`, optional `title` (max 140) | `Account.transfer_to`, `_entry`, `_validated_title`, `MAX_TITLE_LENGTH` | `test_transfer_records_double_entry_in_both_ledgers`, `test_transfer_to_moves_money_and_returns_both_entries`, `test_transfer_entries_share_transfer_id_timestamp_and_title`, the four title tests, `test_balance_equals_sum_of_transactions_after_transfers` |
| One unit of work; any failure stores nothing (forced failure during the second write) | Four staged writes in one `async with ... self._new_uow() as uow` | `test_transfer_stores_nothing_when_any_write_fails[first-write ... fourth-write]` (shared `WriteCounter`); domain-side `test_rejected_transfer_leaves_both_balances_unchanged`, `test_transfer_to_full_account_raises_and_leaves_both_balances_unchanged` |
| `CurrencyMismatchError`, `SameAccountTransferError`, `AccountClosedError` (either side), `InsufficientFundsError` | `_check_operation` on both accounts; the same-account check in both layers | `test_transfer_with_invalid_input_raises_and_stores_nothing` (5 cases), `test_transfer_to_same_account_raises_and_stores_nothing`, `test_transfer_with_closed_account_raises_and_stores_nothing[sender/receiver]`, the matching domain tests, the two message tests in `tests/test_exceptions.py` |
| Locks in sorted ID order; A→B and B→A many times without deadlock (timeout) | `first, second = sorted((from_account_id, to_account_id))` | `test_concurrent_opposite_transfers_do_not_deadlock` (through `racing_bank`, `asyncio.timeout(1)`), `test_concurrent_transfers_and_deposits_lose_no_update[sender/receiver]` |

## Must fix

None.

## Should fix

### S1. Guide 08 §5 credits the lock's fairness to "since Python 3.12", which is unverified and probably wrong

- **Location:** `docs/python-guide/08-async.md`, §5, new paragraph "Two locks: always in the same
  order", the sentence "It happens every time, not by bad luck: since Python 3.12,
  `Lock.acquire` refuses a free lock while a woken waiter is still queued ..."
- **What is wrong:** Nobody has run the claim on 3.12. Both the plan review prototype and the
  developer had only 3.14. Worse, "since 3.12" says this behaviour started in 3.12. The check
  that matters is the fair-scheduling guard at the top of `Lock.acquire`:

  ```python
  # Implement fair scheduling, where thread always waits
  # its turn. Jumping the queue if all are cancelled is an optimization.
  if (not self._locked and (self._waiters is None or
          all(w.cancelled() for w in self._waiters))):
  ```

  It is in the installed 3.14 `asyncio/locks.py`. As far as I know it is much older than 3.12,
  so 3.12 is not where it began. The page then links to the 3.12 source as if that proved the
  date. A learning guide should not state an unchecked version fact as certain.
- **Standard:** `CLAUDE.md` "Prefer clear ... code" and the documentation rules: guide pages
  explain concepts with this repo's real facts. It is also the developer's open question 4.
- **Fix (wording):** tie the claim to what was observed and to the project's supported range,
  without dating the feature:

  ```markdown
  It happens every time, not by bad luck: CPython's `asyncio.Lock` is *fair*. `release` wakes
  the first waiter, and `acquire` refuses a free lock while a woken waiter is still queued, so
  a newcomer can't jump the queue (see `acquire` in CPython's
  [`asyncio/locks.py`](https://github.com/python/cpython/blob/3.12/Lib/asyncio/locks.py), the
  oldest version this project supports). This project's tests reproduce it on Python 3.14.
  ```

  If someone later runs the request-order variant on 3.12, add "and 3.12" to the last sentence.
- **Why:** this is the sentence that explains why the deadlock test is deterministic and not
  flaky, so it is what a reader will remember. Saying "this is fair scheduling" teaches the real
  concept: FIFO hand-off, like Java's `new ReentrantLock(true)`. A version number teaches
  nothing and might be false. The plan's Risks section also says "since 3.12". The plan is a
  committed record and is not rewritten; the scribe can note the correction.

## Nice to know

### N1. `"x" * 141` in `tests/test_bank.py` could use `MAX_TITLE_LENGTH + 1`

- **Location:** `tests/test_bank.py`, `test_transfer_with_invalid_input_raises_and_stores_nothing`,
  case `title-too-long`.
- The domain test uses `"x" * (MAX_TITLE_LENGTH + 1)`, but this test uses a literal `141`. The
  plan's table also wrote `141`, so this is not a deviation. If the limit ever changes, the
  domain test follows it automatically and this one goes red with a misleading message. The
  expected message text keeps its literal "140" on purpose: it pins what users see.

  ```python
  from banking.transaction import MAX_TITLE_LENGTH, SYSTEM_USER_ID, ...
  ...
  "x" * (MAX_TITLE_LENGTH + 1),
  ```

### N2. A reflow leftover in guide 06 §2

- **Location:** `docs/python-guide/06-pythonic-practices.md` around line 114. The edited
  paragraph has one 122-character line ("balance change leaves a record. Returning
  `self._balance` directly is safe ...") between re-wrapped lines. Markdown renders it the
  same, but it shows that only part of the paragraph was re-wrapped. Re-wrap the whole
  paragraph to about 100 columns, like its neighbours.

### N3. The exceptions tree in `architecture.md` has no comment on `SameAccountTransferError`

- Every other leaf in the `BankingError` tree has a `# ...` comment. Now that the error exists,
  a short one keeps the tree consistent, for example
  `├── SameAccountTransferError   # transfer from an account to itself`.

### N4. Why the same-account test also hangs with request-order locks (developer's deviation 1)

- Plan step 9 predicted that the same-account test would turn red only once the locks are
  *sorted*. The developer saw it hang with request-order locks as well. The reason is simple:
  with `from_account_id == to_account_id`, request order means `lock(a)` then `lock(a)`, exactly
  like `sorted((a, a))`. Both orders take one non-reentrant lock twice. The plan's mistake was
  in the red-step story, not in the design. The guide already says it correctly ("both versions
  above take the same lock twice"), so no change is needed. The lesson: when a plan predicts
  *which* test goes red, check the prediction against every variant it will pass through.

### N5. `receiver._balance` and class-scoped privacy

- `transfer_to` writes `receiver._balance` and calls `receiver._entry(...)` /
  `receiver._check_operation(...)`. That is idiomatic: the underscore is a convention meaning
  "internal to this class or module", and ruff's `SLF` rules (which would flag access from
  *outside* the class) are not enabled. The new guide 06 §2 paragraph explains this well. One
  related point for later: if the project ever uses `__balance` (two underscores), Python
  *name-mangles* it to `_Account__balance`. `receiver.__balance` inside the class would still
  work, because mangling is per class, not per instance. So even "stronger" privacy in Python
  stays class-scoped, as in Java.

### N6. Three context managers in one parenthesised `async with`

- `async with (lock1, lock2, uow):` is entered left to right and exited right to left. That is
  why the commit (the unit of work's `__aexit__`) runs while both locks are still held. The
  parenthesised form is official syntax since Python 3.10
  ([What's New 3.10](https://docs.python.org/3/whatsnew/3.10.html#parenthesized-context-managers)).
  In Java the closest thing is try-with-resources, which also closes resources in reverse order.
  This pattern will come back in CR 14 with `contextlib.AsyncExitStack` for a variable number of
  locks.

### N7. The tests are well shaped

- The dict lookups (`{"sender": ..., "receiver": ...}[side]`) keep `if` out of test bodies, as
  07 §6 asks. `Callable[..., ...]` views avoid `type: ignore` when passing deliberately wrong
  types. Full messages are matched with `re.escape` everywhere. The shared `WriteCounter` makes
  the atomicity test fail for the right reason. The developer's small choices (deviation 3: the
  `Clock` import for a parametrize annotation, the module-level `naive_clock` instead of a
  lambda, and four fixed transfers in the sum test) all fit the standard. A named function
  gives a readable name in tracebacks, unlike a lambda.

## Plan deviations

| # | Deviation | Verdict |
| --- | --- | --- |
| 1 | The same-account test also hangs (`TimeoutError`) with request-order locks, not only after sorting, as plan step 9 predicted. Code is as planned. | **Justified.** The plan's prediction was wrong, not the code; see N4. The scribe should record the corrected red-step sequence. |
| 2 | The `# CR 07` comments on `transfer_id` / `title` were replaced by short descriptions ("shared by a transfer's two entries", "a transfer's title") instead of being deleted; on the two `TransactionType` members they were deleted as planned. | **Justified.** The plan's goal was to drop stale CR markers. A comment that says what the field means is more useful than none. |
| 3 | Small test-code choices: `Clock` imported for a parametrize annotation, a module-level `naive_clock` instead of `lambda: datetime(2026, 1, 15)`, four fixed transfers in the sum test (the plan said "two each way"; this is exactly two each way). | **Justified.** These are equivalent or clearer, and still have no logic in test bodies. |
| 4 | The `InsufficientFundsError` comment was reworded ("withdrawals and transfers raise the same error"). | **Justified.** It removes a future-tense reference that is now done. |
| 5 | The 3.12 determinism claim in guide 08 is unverified (only 3.14 available). | **Not a code deviation, but the wording must hedge it:** see S1. |

## Verdict

**ready.** Nothing blocks the commit: no Must fix, and all checks are green with 100 % coverage.
Apply S1 (a one-sentence wording change in guide 08 §5) before the commit. N1 to N3 are optional
touch-ups the developer can do in the same pass.
