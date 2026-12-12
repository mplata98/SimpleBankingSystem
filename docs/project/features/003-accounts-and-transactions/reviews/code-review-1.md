# Code review

> CR-003 Accounts and transactions, code review 1 (python-reviewer, code mode).
> Reviewed: uncommitted working tree vs `HEAD` (`3ea387f`) on `feature/003-accounts-and-transactions`,
> against `request.md`, `plan.md` (revision 2, approved), plan review 2 N1/N2, `CLAUDE.md` and
> python-guide pages 06 to 09.

## Checks (run by the reviewer)

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **199 passed**, coverage **100%** (statements and branches); no missing lines in changed code |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 20 files already formatted |
| `mypy` (strict, `src` + `tests`) | Success: no issues found in 13 source files |
| Secrets / private data scan of changed and new files | Nothing found (no paths, emails, keys; only placeholder names such as "Ann Smith") |

Extra checks in a REPL: `Account.open` with `Decimal("-0")` returns `(account, None)` and the
balance prints as `0.00 USD`; `Money.parse("1000000000000000", ...)` raises
`InvalidAmountError: ... exceeds the maximum of 999999999999999.99`; a deposit/withdraw round trip
prints `... WITHDRAWAL 5.00 USD, balance 0.00 USD (Ann Smith)`.

## Acceptance criteria

| Criterion | Implemented | Tested |
| --- | --- | --- |
| `Account`: uuid4 `id`, `client_id`, `currency`, `AccountStatus`, read-only `balance` | `account.py:117-196` | yes (`test_account.py` construction block, `test_balance_cannot_be_assigned_directly`) |
| `deposit` / `withdraw` return a `Transaction`, no stored history | `account.py:198-245`, `__slots__` | yes, incl. every field of the returned transaction |
| Non-positive amount -> `InvalidAmountError`; other currency -> `CurrencyMismatchError` | `_check_operation` | yes, parametrized over both operations |
| Over balance -> `InsufficientFundsError`, balance unchanged | `withdraw` | yes (one cent over, exact message; balance check) |
| Closed account -> `AccountClosedError` | `_check_operation` | yes, both operations, balance unchanged |
| `Transaction` frozen dataclass with all fields | `transaction.py:43-98` | yes |
| `TransactionType` five members | `transaction.py:26-33` | yes (exact list + `signed_amount` for all five) |
| Opening balance > 0 / 0 / negative | `Account.open` | yes, plus type and currency guards |
| Injectable clock | `Clock`, `utc_now`, `clock=` on every operation | yes (`FIXED_TIME`, default-clock window, naive clock) |
| `__repr__` / `__str__` on both classes | yes | yes (exact strings) |
| Invariant balance == sum of transactions | `signed_amount` | `test_balance_equals_sum_of_transactions` |
| Q8 `MAX_AMOUNT` | `money.py:13, 59-63` | yes, both sides of the boundary, `1E+1000000`, overflow on `+`, overflow on deposit |

Every plan step (1 to 10) is done, every test named in the plan exists with the planned name, and
plan review 2's N1 (`withdraw` lists its own `Raises` in full) and N2 (`open` lists the clock
`ValueError`) are both in the code.

The code itself is very clean. Highlights worth keeping as reference examples for later CRs:
`_record()` as the single writer of `_balance` ("build first, assign last"), `copy_abs()` /
`copy_negate()` for exact sign operations, keyword-only `InsufficientFundsError`, and the
`tzinfo is UTC` check with a test that pins the singleton assumption.

---

## Must fix

None.

---

## Should fix

### S1. `Money.parse` docstring does not list the new bound

- **Location:** `src/banking/money.py:69-72`.
- **What is wrong:** `Money.__post_init__` now rejects amounts above `MAX_AMOUNT`, and `parse`
  calls the constructor, so `Money.parse("1000000000000000", Currency.USD)` raises
  `InvalidAmountError` (verified). The class docstring was updated, but `parse`'s `Raises` still
  says only "not a number, is not finite, or has more than 2 decimal places".
- **Standard:** 06 §13 (docstrings), and the rule this CR itself added there: "**DO** list every
  exception a method can raise in its own docstring ... a docstring is read on its own (`help()`,
  IDE hover)".
- **Fix:**

  ```python
  Raises:
      TypeError: If amount is not a str (Decimal() would silently accept a float).
      InvalidAmountError: If the text is not a number, is not finite, has more than
          2 decimal places, or its absolute value exceeds MAX_AMOUNT.
  ```

- **Why:** `parse` is the entry point CR 09/10 will use for JSON input, so `help(Money.parse)` is
  exactly what the API developer will read. A `Raises` list that is missing an exception is worse
  than none, because readers trust it.

### S2. Broken sentence in guide 07 §7

- **Location:** `docs/python-guide/07-testing.md:214-216`.
- **What is wrong:** "Time is the one you'll hit here, since transactions record a timestamp:"
  ends in a colon that used to introduce the DON'T/DO code block. The new paragraph "The best fix
  is to **pass the clock in**..." was inserted between them, so the colon now leads into an
  unrelated paragraph, and the "DON'T: flaky" block further down is introduced by a different
  sentence.
- **Standard:** CLAUDE.md, "Prefer clear ... over clever"; guide pages are teaching material.
- **Fix:** end the first sentence with a full stop and join it to the new paragraph:

  ```markdown
  Time is the one you'll hit here, since transactions record a timestamp. The best fix is to
  **pass the clock in**. `Account.deposit` and `Account.withdraw` take a ...
  ```

- **Why:** a newcomer reads the colon as "the next thing is the example" and then has to work out
  which example is meant.

---

## Nice to know

### N1. Guide 08 §5: the DON'T comment says "overdraft", but the bug shown is a lost update

- **Location:** `docs/python-guide/08-async.md` §5, DON'T example (`# last save wins: overdraft!`).
- **What happens:** with repositories that hand out copies (CR 04), two concurrent withdrawals of
  60.00 from 100.00 each load their own copy, each pass the check against 100.00, and each save
  40.00. The stored balance ends at **40.00**, not negative; the bug is that 120.00 was paid out
  while only 60.00 was recorded. That is a *lost update*, which is what the deviation note says,
  but the inline comment still says "overdraft".
- **Suggested wording:**

  ```python
  await self._accounts.save(account)  # last save wins: 120.00 paid out, balance says 40.00
  ```

- **Why:** the lock example's own test (`test_concurrent_withdrawals_cannot_overdraw`) asserts a
  final balance of 40.00, so a reader who thinks "overdraft = negative balance" will not see why
  that test would fail without the lock. Naming the bug class precisely ("lost update", see
  [Wikipedia: write-write conflict](https://en.wikipedia.org/wiki/Write%E2%80%93write_conflict))
  makes the lesson transfer to databases in CR 16.

### N2. Guide 04: `...` inside a parameter list is not valid Python

- **Location:** `docs/python-guide/04-dev-tools.md:43`
  (`def deposit(self, money: Money, *, client: Client, performed_by: UUID, ...) -> Transaction: ...`).
- **What:** `...` (Ellipsis) is an expression, not a parameter, so pasting this into a file gives
  `SyntaxError`. The other trimmed snippets in this CR use full signatures.
- **Alternative:** write the real signature,
  `def deposit(self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now) -> Transaction: ...`,
  or put the elision in a comment.
- **Why:** learners copy guide snippets into a REPL; a snippet that cannot be parsed teaches the
  wrong syntax.

### N3. Guide code lines longer than the project's 100-character limit

- **Location:** `docs/python-guide/07-testing.md:180, 193, 230` (107, 103, 101 characters): the
  two one-line `@pytest.mark.parametrize(...)` decorators and `tx = account.deposit(...)`.
- **What:** ruff does not format Markdown, so nothing fails, but the real `tests/test_account.py`
  has these same lines split the way `ruff format` splits them (`line-length = 100` in
  `pyproject.toml`).
- **Why:** guide snippets are the house style a newcomer copies; it helps if they look exactly
  like formatter output. Low priority.

### N4. Guide 09 still builds `Bank(InMemoryClientRepository())`

- **Location:** `docs/python-guide/09-fastapi.md:128` (lifespan) and `:188` (test fixture).
- **What:** pages 07 and 08 now write `Bank(...)  # repositories, unit of work and clock (CR 05)`,
  because the `Bank` constructor is CR 05's decision; page 09 still shows the old one-repository
  constructor, and `InMemoryClientRepository` is not a name in `architecture.md`. The plan did not
  list these two lines, so leaving them is within scope (see Plan deviations), and the page is now
  labelled "illustrative until CR 09".
- **Suggestion:** either make the same two-line change now so the three pages agree, or have the
  scribe record a follow-up for CR 05 ("update `Bank(...)` in guide 09 §5 and §7").

### N5. `pytest.raises(BankingError)` in `test_rejected_operation_leaves_balance_unchanged`

- **Location:** `tests/test_account.py:265`.
- **What:** guide 07 §5 says to raise and catch the most specific type. Here the test's point is
  the side effect (balance unchanged), and the specific types are pinned by
  `test_operation_non_positive_amount_raises_invalid_amount` and
  `test_operation_in_other_currency_raises_currency_mismatch`, so the base class is acceptable.
  To make it fully specific, parametrize the expected type alongside the money:
  `[(ZERO_USD, InvalidAmountError), (euros, CurrencyMismatchError)]`.
- **Why:** with the base class, if a zero amount ever started raising the *wrong* `BankingError`,
  this test would still pass. The other test would catch it, so this is a choice, not a bug.

### N6. Teaching point: parametrizing over unbound methods and what mypy sees

- **Location:** `tests/test_account.py:216-218`, `operation: Callable[..., Transaction]`.
- **What:** `Account.deposit` accessed on the class is a plain function whose first parameter is
  `self`, which is why `operation(account, money, ...)` works (Java has no equivalent: there an
  instance method can't be called with the receiver as an argument without reflection or a method
  reference like `Account::deposit`). The `...` in `Callable[..., Transaction]` tells mypy to skip
  argument checking for these calls, so a misspelt keyword (`perfomed_by=`) would only fail at
  runtime. Here that is fine, because every parametrized test runs. If you want mypy to check the
  keywords too, a `Protocol` with a `__call__` method describes the exact signature
  ([typing docs: callback protocols](https://typing.python.org/en/latest/spec/protocol.html#callback-protocols)).

### N7. Teaching point: why `open()` handles `Decimal("-0")` correctly without special code

- `Decimal("-0") < 0` and `Decimal("-0") > 0` are both `False`, so `Account.open` with `-0` takes
  the "zero" path: no transaction, and the balance stays the `Money(Decimal("0"), ...)` built in
  `__init__` (verified: `0.00 USD`). Because the opening amount is never *added* in that case, a
  signed zero cannot leak into the balance. It is a nice side effect of "only `_record()` writes
  the balance".

---

## Plan deviations

| # | Deviation (as reported by the developer, checked by the reviewer) | Verdict |
| --- | --- | --- |
| 1 | The `account` fixture was built differently before step 8 (before `Account.open` existed). The final fixture is exactly the planned one (`Account.open(...)[0]`, 100.00 USD, `fixed_clock`). | **Justified.** A temporary state during test-first work; the result matches the plan. |
| 2 | Extra parametrized cases beyond the plan (for example `uuid_as_str` for `client_id`, `None` for currency and for `initial_balance`, ids on every parametrize). | **Justified.** They test the real failure modes (a UUID that arrives as JSON text is the likely bug) at no cost in readability. |
| 3 | No `Args:` sections in the new docstrings; guide 06 §13 was reworded: the example is now the real `withdraw` docstring, plus "Add `Args:` and `Returns:` sections when the summary line and the signature don't already make them clear" and "list every exception in its own docstring". | **Justified, but it changes the coding standard**, so the scribe should record it as a decision. It matches existing practice (no module in `src/` has `Args:` sections, since CR 01) and the [Google style guide](https://google.github.io/styleguide/pyguide.html#383-functions-and-methods), which allows omitting sections when the signature says it all. |
| 4 | Guide 08 §5 DON'T example reworded from "check-then-act with an audit-log await" to a lost update between two loaded copies. | **Justified.** With a synchronous `Account.withdraw`, the old example's race no longer existed as written; the new one shows the real risk once CR 04 hands out copies. Wording nit in N1. |
| 5 | Guide 07 §4 shows the fixtures as living in `tests/test_account.py` instead of `tests/conftest.py`. | **Justified.** Matches the plan ("no `conftest.py` yet") and 07 §4's own rule (fixtures for one file stay in that file); the `bank` fixture stays in a labelled `conftest.py` example. |
| 6 | Guide 09 §5 and §7 keep `Bank(InMemoryClientRepository())`. | **Justified** (not in the plan's list for page 09). It does leave pages 07/08 and 09 inconsistent; see N4. |

No other deviations found: file list, public API (`__all__`), names, messages, check order,
docstrings and tests all match `plan.md` revision 2.

## Verdict

**ready**: no Must-fix items. S1 and S2 are small documentation fixes, best done before the commit
so the standard this CR introduces (06 §13) holds in the same commit.
