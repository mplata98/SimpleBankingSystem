# Code review

> Reviewer: python-reviewer agent, code mode, round 1.
> Feature: CR-008 Statements and reports. Compared against [request.md](../request.md) and
> [plan.md](../plan.md) (revision 2, Approved). Scope: the uncommitted working tree on
> `feature/008-statements-and-reports`, including the untracked `src/banking/statement.py`,
> `src/banking/report.py`, `tests/test_statement.py` and `tests/test_report.py`.

## Checks run (from the project `.venv`)

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 430 passed; total coverage **100 %** (708 statements, 140 branches, 0 missed). No untested lines in changed code. |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 39 files already formatted |
| `mypy` | Success: no issues found in 32 source files |
| `mypy --no-incremental` | Success: no issues found in 32 source files |
| Private-data scan (`src`, `tests`, the feature folder, `architecture.md`, `python-guide`) | Nothing found: no local paths, real e-mail addresses, secrets or hostnames. Names are the project's usual placeholders ("Ann Smith", "Ben Jones"); UUIDs in the plan's samples are made up. |
| Spot-check of mutations (on a scratch copy, `PYTHONDONTWRITEBYTECODE=1`) | **B** (`total_in` sums everything), **C** (`end` not converted to UTC) and **E** (`end=start + 1 µs` in the earlier query) each make a test fail, confirming the developer's reported results for those three. |

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| `bank.statement(...)` returns a frozen `Statement` with account, period, opening balance, transactions oldest first, totals, closing balance | `Bank.statement`, `Statement` | `test_statement_returns_account_period_balances_and_transactions_oldest_first` (test_bank); `test_statement_is_frozen`, `test_statement_totals_split_credits_and_debits` (test_statement) |
| Opening + in - out == closing (tested) | `closing_balance` summed independently from `signed_amount` | `test_statement_closing_equals_opening_plus_in_minus_out` in both files (the Bank one with transfers in and out, plus `closing_balance == account.balance`); `test_statement_without_transactions_closes_at_opening_balance` |
| Without a range: full history | `earlier` skipped when `start is None` | `test_statement_without_range_covers_full_history`; contrast tests for ranges |
| `str(statement)` readable, one line per transaction | `Statement.__str__`, `_period_text`, `_utc_text` | exact-text tests, empty statement, the four period forms |
| No combined cross-currency statement | `Statement.__post_init__` rejects another account's entries and a foreign-currency opening balance | `test_statement_contains_only_that_accounts_transactions` (USD + EUR accounts, transfer partner); the two `ValueError` tests |
| `bank.balances_report()`: every client, accounts, balances, total per currency | `Bank.balances_report`, `ClientBalances`, `BalancesReport.totals` | four Bank tests (order, totals, empty bank, one unit of work) and the `test_report.py` suite |

Every criterion is implemented and covered. The plan's extra tests are all there:
check order (unknown account + naive bound), string ID, invalid bounds (parametrized), UTC
storage, one unit of work for both methods.

## Must fix

None.

## Should fix

None. The code follows the plan closely and meets the standards in 06, 07 and 08. The points
below are optional.

## Nice to know

### N1. `_utc_text` is a second copy of `Transaction`'s time format

**Where:** `src/banking/statement.py`, `_utc_text` (`f"{moment:%Y-%m-%d %H:%M:%S} UTC"`), and
`src/banking/transaction.py`, `Transaction.__str__` (same format string, inline).
**What:** the docstring says "the way Transaction does", but nothing enforces it. If one format
changes, a statement's period line and its transaction lines show times differently. The
exact-text test would fail on the transaction lines, but it would not point at `_utc_text`.
**Standard:** 06 §9 / DRY (one format per concept). The plan (Q8) picked "like `Transaction`",
so the current code matches it. This is a possible follow-up, not a defect.
**Option:**

```python
# transaction.py
UTC_TIME_FORMAT: Final = "%Y-%m-%d %H:%M:%S UTC"
...
text = f"{self.timestamp:{UTC_TIME_FORMAT}} {self.type} ..."

# statement.py
from banking.transaction import UTC_TIME_FORMAT, Transaction
def _utc_text(moment: datetime) -> str:
    return f"{moment:{UTC_TIME_FORMAT}}"
```

**Why:** an f-string format spec can itself contain a replacement field (`{x:{fmt}}`), so a
format can be shared through a named constant
([format spec docs](https://docs.python.org/3/library/string.html#format-specification-mini-language)).
In Java you would share one `DateTimeFormatter` constant in the same way.

### N2. Two "naive datetime" constants in two test files

**Where:** `tests/test_bank.py` `NAIVE_TIME` and `tests/test_statement.py` `NAIVE`, both
`datetime(2026, 1, 15, 9, 30)`.
**What:** these are the same test datum under two names. `tests/helpers.py` exists for this kind
of shared constant (it already holds `FIXED_TIME`).
**Standard:** 07 (shared setup in `helpers.py` / `conftest.py`). This is minor: each file reads
fine on its own.
**Option:** `NAIVE_FIXED_TIME: Final = FIXED_TIME.replace(tzinfo=None)  # naive on purpose` in
`helpers.py`. Deriving it from `FIXED_TIME` makes the relation explicit.

### N3. One unwrapped line in `architecture.md`

**Where:** `docs/project/architecture.md` line 238 (the "Domain classes are synchronous" bullet),
163 characters. The edit wrapped the first line but appended the old continuation.
**Option:** wrap it after "arithmetic." like the rest of the paragraph. Markdown renders it the
same either way, so this only affects diffs and readability. (The page has other long lines from
earlier CRs, so this is not a new pattern.)

### N4. Why the `kw_only=True` trick works, and what it costs

`start` / `end` have defaults but come before the required `opening_balance` and
`transactions`. Without `kw_only=True`, the dataclass decorator raises
`TypeError: non-default argument 'opening_balance' follows default argument`, the same rule as
for a plain `def`. Making every field keyword-only removes the rule, because keyword arguments
have no position. The cost is that `Statement(account, None, None, ...)` is impossible. For a
five-field record with two `Money`-like and two `datetime`-like fields, that is a benefit
([dataclasses docs, kw_only](https://docs.python.org/3/library/dataclasses.html#dataclasses.KW_ONLY)).

### N5. The tests narrow `datetime | None` without a cast

In `test_statement_stores_bounds_in_utc`, `statement.start.tzinfo` type-checks under strict
mypy because the earlier line `assert statement.start == day(1)` narrows `start` to `datetime`
(mypy narrows `Optional` on `==` with a non-optional value). If that assertion is ever removed,
mypy reports `union-attr` on the next line. That is the type checker acting as an extra test.
In Java the code would compile and fail at runtime with a `NullPointerException`.

### N6. The parametrized opening-balance test does more than the plan asked

The `day_3` case (opening 120.00) is a second edge: the period starts exactly on the last
entry, so `earlier` holds three entries, including a withdrawal. Together with `day_1` it shows
that the half-open tiling holds with credits and debits on both sides of `start`. This kind of
parametrization adds a meaningful case. Copy-paste would only repeat one.

## Plan deviations

| # | Deviation | Assessment |
| --- | --- | --- |
| 1 | A shared `dated_account` fixture builds the day 0 to 3 timeline once, instead of each test arranging it. | **Justified.** This is the plan's timeline, written once (07: shared setup in fixtures). It also keeps the "one unit of work" test's arrange step (through `dated_bank`) separate from its act step (through `counting_bank`) over the same `storage`, as S4 required. |
| 2 | `stepping_clock` is a fixture that returns a closure, not a module-level helper. | **Justified.** A fixture gives each test a fresh `itertools.count()`. A module-level clock would share the counter between tests and make them order-dependent. The `day(n)` helper mirrors it for expectations. |
| 3 | The non-UTC bound test lists four explicit `(start, end)` cases instead of `replace(**{field: bound})`. | **Justified.** mypy's dataclass plugin checks `replace()` keyword by keyword, and a `dict[str, datetime]` unpacked into it fails type-checking. Explicit cases also read better in the test IDs. |
| 4 | The opening-balance test is parametrized (day 1 and day 3). | **Justified.** Day 1 is the case the plan pinned for mutation E, and day 3 adds a second edge (N6). |
| 5 | `ruff format` joined the `totals` comprehension onto one line (the plan had split it for E501). | **Justified.** The line fits in 100 characters, so the formatter decides. The plan's Risks line was slightly off, and the formatter takes precedence. |
| 6 | Extra test `test_totals_include_currency_of_account_with_zero_balance`. | **Justified.** It pins Q11 ("an account with balance 0 still makes its currency appear"), which the plan stated but did not map to a test. |

All six are improvements or neutral. None changes the design, the public API or an acceptance
criterion. The plan's mutation checks (step 11) were run and recorded in `notes.md`, and the
spot-check above reproduces B, C and E.

## Verdict

**ready**
