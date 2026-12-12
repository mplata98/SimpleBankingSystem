# Code review

> Reviewer: python-reviewer agent, code mode, round 1.
> Scope: uncommitted working tree on `feature/006-deposits-and-withdrawals`, against
> [request.md](../request.md) and [plan.md](../plan.md) (revision 2, Approved).
> Files changed: `src/banking/bank.py`, `tests/test_bank.py`, `docs/project/architecture.md`,
> `docs/project/features/README.md`, `docs/python-guide/06-pythonic-practices.md`,
> `docs/python-guide/07-testing.md`, `docs/python-guide/08-async.md`; new feature records
> (`plan.md`, `notes.md`, `reviews/`).

## Checks (run by the reviewer, with `.venv`)

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 338 passed in 0.42 s; coverage **100%** (547 statements, 102 branches, 0 missed) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 35 files already formatted |
| `mypy` | Success: no issues found in 28 source files |
| `mypy --no-incremental` | Success: no issues found in 28 source files |
| Private-data scan (grep over every changed and new file for local paths, email addresses, names, IPs, token-shaped strings) | No hits |

**Mutation checks repeated by the reviewer** (in a scratch copy of `src/` and `tests/`, not in
the working tree):

| Mutation | Expected | Result |
| --- | --- | --- |
| No lock (`_lock_for` returns a fresh `asyncio.Lock()` each call) | both same-account concurrency tests fail | 2 failed |
| C: unit of work listed first, lock second (commit after release) | both same-account concurrency tests fail | 2 failed |
| D: one shared lock (`self._locks[SYSTEM_USER_ID]`) | different-accounts test fails by timeout | 1 failed (after ~1 s, the `asyncio.timeout(1)` guard) |
| `performed_by` guard removed | both `performed_by` type-error tests fail | 2 failed |

So the tests can fail: they would catch a missing lock, a lock released before the commit, and one global lock.

## Must fix

None.

## Should fix

None. The code follows the approved plan almost line by line, and the standards in guides 06,
07 and 08 hold: `Decimal`-based `Money` throughout; no new exceptions needed (domain errors
propagate unchanged); `Final` attributes; `@override` on every fake override; keyword-only
`performed_by`; `asyncio.Lock`, never `threading.Lock`; one statement inside each
`pytest.raises`; `re.escape` with the full message; no `if`/`for` statements in test bodies;
real domain objects rather than mocks.

## Nice to know

1. **`tests/test_bank.py`, `test_operation_on_another_account_does_not_wait_for_a_locked_account`:
   why this test can't hang, even when it fails.** If the `asyncio.timeout(1)` fires or
   `assert not paused.done()` fails, the exception leaves the body of `async with
   asyncio.TaskGroup()`. The TaskGroup then **cancels** its remaining child (the withdrawal stuck
   in `GatedUnitOfWork.__aexit__` on `release.wait()`) and waits for it. That child gets
   `CancelledError` inside `__aexit__` before `super().__aexit__` runs, so nothing commits. This
   is the structured-concurrency guarantee of `TaskGroup` (guide 08 §3): no task outlives its
   block. With a bare `asyncio.create_task`, a failing test would leave a task stuck forever and
   pytest-asyncio would warn about it at loop shutdown. See the
   [TaskGroup docs](https://docs.python.org/3/library/asyncio-task.html#task-groups).

2. **Same test: `lambda: next(units)` relies on "exactly two units of work".** If a later change
   made one `Bank` operation open a second unit of work, `next()` would raise `StopIteration`
   inside a coroutine, and Python turns that into `RuntimeError: coroutine raised StopIteration`
   ([PEP 479](https://peps.python.org/pep-0479/)). The comment above `units` already states the
   assumption, which is the right fix for a test. Just know what that error means if it
   appears.

3. **`tests/test_bank.py`, the "Fakes for the concurrency tests" comment and the
   `YieldingUnitOfWork` docstring say almost the same thing** ("the in-memory repositories never
   suspend ... a database round trip would pause here"). That is harmless. If you want to trim
   it, keep the docstring, because that is what `help()` and IDEs show, and shorten the section
   comment to one line:

   ```python
   # Fakes for the concurrency tests: each pauses just before the commit.
   ```

4. **`bank.py`, `_BalanceOperation`: why the `/` is needed.** Without the positional-only marker,
   mypy would also match parameter *names*, and `Account.deposit`'s first parameter is called
   `self`, not `account`. That would be a type error. The `/` says "callers pass these
   positionally, so the names don't matter". Since PEP 570, plain Python functions can use the
   same marker ([PEP 570](https://peps.python.org/pep-0570/)). Guide 06 §5 now explains this
   with the real code.

5. **Lock registry growth for unknown IDs (plan Q4) is still open, as planned.**
   `_change_balance` takes the lock before `uow.accounts.get`, so `deposit(uuid4(), ...)` leaves
   an `asyncio.Lock` in `_locks` after raising `AccountNotFoundError`. This is harmless today.
   `architecture.md` records it for CR 10, where HTTP callers could send random IDs. Keep it on
   CR 10's checklist.

6. **`deposit-above-maximum` message format (pre-existing, CR 01).** The expected message is
   `Invalid amount 1000000000000099.99: exceeds the maximum of 999999999999999.99`, with no
   currency, while the other `InvalidAmountError` messages read `Invalid amount 0.00 USD: ...`.
   The cause is that `Money.__post_init__` (`src/banking/money.py:63`) raises with `self.amount`
   (a `Decimal`), not the `Money`. The test correctly pins today's message, which is what
   "propagate unchanged" requires. If the owner wants consistent messages, that is a small
   follow-up CR on `money.py`, not part of CR 06.

7. **`asyncio.Lock` and event loops (architecture.md, "Locks live in the Bank").** Since Python
   3.10 an `asyncio.Lock` no longer takes a `loop` argument. It binds to the running loop the
   first time it has to wait, which is why creating locks lazily through `defaultdict` works,
   even from `__init__` code that runs outside a loop. The doc wording ("tied to the loop it is
   first contended in") is accurate.

8. **Comparison with Java.** `_change_balance` is roughly a template method without
   inheritance. Java would use an abstract `doOperation()` or a `BiFunction`. Here the varying
   step is a plain function value, the unbound `Account.deposit`. Python makes functions and
   unbound methods first-class values, so you rarely need a class hierarchy for a strategy.

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| `deposit` / `withdraw` update the balance and append the returned `Transaction` in one unit of work; both return it | `Bank.deposit`, `Bank.withdraw`, `_change_balance` | `test_deposit_returns_transaction_and_increases_balance`, `test_withdraw_returns_transaction_and_decreases_balance`, `test_withdraw_entire_balance_leaves_zero`, `test_operation_appends_returned_transaction_to_ledger`, `test_deposit_records_clients_current_name`, `test_operation_stores_nothing_when_ledger_write_fails`, `test_operation_stores_no_ledger_entry_when_account_write_fails` |
| All CR 03 domain errors propagate unchanged; nothing stored on error | no `try` in `Bank`; the unit of work discards on exception | `test_operation_with_invalid_money_raises_and_stores_nothing` (6 cases, full messages), `test_operation_on_closed_account_raises_and_stores_nothing`, `test_operation_on_unknown_account_raises_account_not_found` |
| Per-account `asyncio.Lock` around the whole read-check-write | `_locks` (`defaultdict(asyncio.Lock)`), `_lock_for`, lock listed first in the combined `async with` | both same-account concurrency tests; mutations "no lock" and C confirmed |
| 10 concurrent withdrawals, 5 affordable: 5 succeed, 5 `InsufficientFundsError`, balance 0 | as above | `test_concurrent_withdrawals_on_one_account_cannot_overdraw` (also checks the ledger) |
| Different accounts don't wait for each other | per-account keys | `test_operation_on_another_account_does_not_wait_for_a_locked_account`; mutation D confirmed |

The request writes `performed_by` positionally. The approved plan (Q1) makes it keyword-only
and required, and the code does the same. That is a deliberate interface choice, flagged to the
owner in the plan, not a gap.

## Plan deviations

| Deviation | Justified? |
| --- | --- |
| A module-level `OPERATIONS = pytest.mark.parametrize("operation", [Bank.deposit, Bank.withdraw], ids=[...])` mark reused by 8 tests, instead of repeating the decorator. The plan only said "both operations means `@pytest.mark.parametrize(...)`" | **Justified.** It mirrors `OPERATIONS` in `tests/test_account.py:193` (consistency across test files), removes eight copies of the same decorator (guide 07 §6, "parametrize instead of copy-paste"), and a comment explains it. |
| `opened_account` serves as the first account in the different-accounts test, with only `second` opened in the test, instead of opening two new accounts | **Justified.** Same behaviour with less arrangement. Both accounts belong to the same client, as the plan specified. |
| Small comment additions (section comments before the concurrency fakes and tests, a `super().accounts` comment in `CrashingAccountUpdatesUnitOfWork`, a comment explaining why the `str` tests need no `type: ignore`, inline comments on the assertions) | **Justified.** They explain *why*, which suits a teaching repo. Only Nice-to-know 3 flags a small overlap. |
| `GatedUnitOfWork.__aexit__` has the full typed signature, where the plan sketch had `...` placeholders | **Justified.** The plan's test-writing notes asked for the full signature; the sketch was shorthand. |

No other differences. `bank.py` matches the plan's Design section; every doc change in
"Changes by file" was made, and the guide snippets match the formatted code.

## Verdict

**ready**
