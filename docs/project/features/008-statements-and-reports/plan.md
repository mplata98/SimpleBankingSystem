# Plan for CR-008: Statements and reports

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the two **read models** the requirements ask for ("Transaction History &
Statements" and "display the balance of all clients"):

- **`await bank.statement(account_id, start=None, end=None)`** returns a frozen `Statement` for
  **one** account: the account, the period (`start`, `end`), the opening balance, the account's
  transactions in the period oldest first, total in, total out and the closing balance. Without
  a range it covers the whole history (opening balance zero, closing balance equal to the
  account's current balance). `str(statement)` is a readable text statement, one line per
  transaction.
- **`await bank.balances_report()`** returns every client with their accounts and balances, plus
  one total per currency across the bank. There is no exchange, so there is no single grand
  total.
- Transfers (CR 07) simply appear: a `TRANSFER_IN` counts as money in, a `TRANSFER_OUT` as money
  out. A statement never mixes accounts, so it never mixes currencies.

Both are **sync domain classes** (`statement.py`, `report.py`) built by **async `Bank` methods**
that read everything in one unit of work. Nothing is written, so no lock is taken.

Earlier notes this plan picks up:

- **CR 03 Q11:** `Transaction.signed_amount` exists so statements can add credits and subtract
  debits; `sum(..., start=Money(...))` is the idiom.
- **CR 04 Q6 / follow-up 10:** the ledger query is half-open `[start, end)` with timezone-aware
  bounds; the statement's period uses it as is. The balances report uses `clients.list_all()` +
  `accounts.list_by_client()`.
- **CR 05 note / follow-up 4:** `balances_report()` reads all clients and accounts in **one**
  unit of work, not by calling `list_clients` / `list_accounts` (one block each).
- **CR 06 note:** reads need no lock: a commit is applied with no `await` in between, so a
  reader never sees half an operation.
- **CR 07 note:** a statement shows only its own account's half of a transfer; show the title;
  totals count `TRANSFER_IN` as in and `TRANSFER_OUT` as out.

**CR 16 is out of scope:** the owner dropped it; the app stays in-memory, and nothing here is
planned for a database (Reasoning mentions what a database would need, as a note only).

Out of scope (from the request): PDF/CSV export, pagination. Also not here: the HTTP routes
(CR 10), who may read which statement (CR 11), closing (CR 14).

## Open questions

The owner pre-approved plans on autopilot; each default below is what the plan uses.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | Are `start` / `end` dates or datetimes, inclusive or exclusive? | **Timezone-aware `datetime`s, half-open `[start, end)`**, exactly the ledger query's contract (CR 04 Q6). Any zone is accepted; the `Statement` stores them converted to UTC. Dates are a presentation concern: which time zone a "day" is in depends on the customer, so CR 10 turns `?from=2026-01-01&to=2026-01-31` into `[2026-01-01 00:00, 2026-02-01 00:00)`. |
| Q2 | Positional or keyword-only bounds? | **Keyword-only** (`*`), as the request writes them (`start=None, end=None`) and as `list_by_account` takes them. Two `datetime`s swapped positionally would usually raise "start must not be after end", but reading `statement(id, start=..., end=...)` needs no guess. |
| Q3 | What is "the account" in a `Statement`? | **The `Account` snapshot read in the same unit of work** (a copy, like every read). So `statement.account.balance` is the balance *now*, while `closing_balance` is the balance at the end of the period; the docstring says so. |
| Q4 | How is the opening balance found? | **The sum of the `signed_amount`s of the account's entries before `start`** (a second ledger query, `end=start`), starting from zero. Zero without a `start`. It relies on the invariant "balance == sum of the ledger" (CR 03). |
| Q5 | Are the totals and the closing balance stored fields or computed? | **Computed read-only properties.** The fields are the inputs (account, period, opening balance, transactions); `total_in`, `total_out` and `closing_balance` are derived, so an inconsistent statement can't be built. `closing_balance` is summed from `signed_amount`, **not** computed as `opening + in − out`, so the AC 2 test compares two calculations (see Reasoning for exactly what that can and can't catch). |
| Q6 | How does a statement tell credits from debits? | **A new read-only `Transaction.is_credit` property** (`DEPOSIT`, `TRANSFER_IN`); `signed_amount` uses it, so there is one source of truth. `_CREDIT_TYPES` stays private. `CLOSING_PAYOUT` (CR 14) is a debit, so it will count as out with no change. |
| Q7 | What does one statement line look like? | **`str(transaction)`**, which CR 03 already wrote as "a statement-like line": time, type, amount, balance after, the client-name snapshot, and `: title` for titled transfers. The `transfer_id` is not printed (CR 07 said "perhaps"): it is a machine ID, available on each `Transaction` for CR 10's JSON. |
| Q8 | Text for an empty period, and for the period itself? | **`No transactions in this period`**. The period reads `all history`, `from <start>`, `before <end>` or `from <start>, before <end>` ("before" says honestly that `end` is excluded). Times are printed like `Transaction` does: `2026-01-15 09:30:00 UTC`. |
| Q9 | Where do the report classes live? | **A new module `src/banking/report.py`** with `BalancesReport` (main class) and its small helper `ClientBalances`. The request's scope names `statement.py` and "report method(s) on `Bank`"; a report is not a statement, and "one main class per module" puts it in its own file. `architecture.md`'s layout gets the new line. |
| Q10 | What does the report contain, in which order? | **Every client, in creation order, each with its accounts in opening order**, as `Client` and `Account` snapshots. A client without accounts is included with none (the request says "every client"). Closed clients and accounts (CR 14) will be included too: nothing is ever deleted. |
| Q11 | Which currencies appear in the totals? | **Only currencies the bank holds at least one account in, in `Currency` declaration order** (USD, EUR, PLN), as `dict[Currency, Money]`. An account with balance 0 still makes its currency appear (with 0.00). An empty bank has `{}`. |
| Q12 | Locks for these reads? | **None** (CR 06 note). Each method is one unit of work; see Reasoning for why that is a consistent snapshot here, and what a database would need. |
| Q13 | Exported from `banking`? | **Yes:** `Statement`, `BalancesReport`, `ClientBalances` join `__all__`. |
| Q14 | How much do the read models validate? | **Only what keeps them truthful, and all of it as `ValueError`** (programming errors: only `Bank` builds these objects, from data it computed itself; plan review 1, S2). `Statement` rejects a transaction of another account (this is what makes "no combined statement" structural), an opening balance in another currency, and bounds that are not UTC (so the printed "UTC" is true, like `Transaction`). `ClientBalances` rejects another client's account. Order and range of the transactions are not re-checked: `Bank` gets them from the ledger query, which guarantees both (tested in CR 04's repository tests). |
| Q15 | Can a total exceed `MAX_AMOUNT`? | **It raises `InvalidAmountError` if it does**, accepted for now (see Risks). A balance never exceeds it, so `closing_balance` never does; only `total_in` / `total_out` over a very long history, or a bank-wide total, could. |

## Design

**Layers:** domain (sync: `transaction.py` changed, new `statement.py` and `report.py`) and
service (async: two `Bank` methods). No repository, unit-of-work or API change. **No change to
the architecture:** `Statement` is already planned as a sync read model in
[architecture.md](../../architecture.md); this CR adds `report.py` to its package layout and fills
in the details.

### `src/banking/transaction.py` (modify)

```python
    @property
    def is_credit(self) -> bool:
        """True if this entry adds money to the balance (DEPOSIT, TRANSFER_IN)."""
        return self.type in _CREDIT_TYPES

    @property
    def signed_amount(self) -> Money:
        """The amount as a balance change: positive for credits, negative for debits."""
        if self.is_credit:
            return self.amount
        return Money(self.amount.amount.copy_negate(), self.amount.currency)  # unchanged
```

### `src/banking/statement.py` (new)

```python
"""Statement: one account's transactions over a period, with its totals (a read model)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import override

from banking.account import Account
from banking.money import Money
from banking.transaction import Transaction


@dataclass(frozen=True, slots=True, kw_only=True)
class Statement:
    """One account's transactions in the period ``[start, end)``, oldest first.

    A read model: built by ``Bank.statement()``, never stored. The totals and the closing
    balance are computed from the fields, so they always agree with the transactions.
    ``account`` is a snapshot taken when the statement was built: ``account.balance`` is the
    balance then, while ``closing_balance`` is the balance at the end of the period.

    Raises (on construction):
        ValueError: If a bound is not a UTC datetime, opening_balance is not in the account's
            currency, or a transaction belongs to another account.
    """

    account: Account
    start: datetime | None = None  # None: from the first transaction
    end: datetime | None = None  # None: up to the latest transaction; excluded if given
    opening_balance: Money
    transactions: tuple[Transaction, ...]  # a tuple, not a list: frozen only goes one level deep

    def __post_init__(self) -> None:
        ...  # bounds UTC, then opening currency, then each transaction's account (Q14)
        # e.g. the currency check:
        if self.opening_balance.currency is not self.account.currency:
            raise ValueError(
                f"Statement opening_balance must be in {self.account.currency}, "
                f"got {self.opening_balance.currency}"
            )

    @property
    def total_in(self) -> Money:
        """The sum of the credits (deposits and incoming transfers) in the period."""
        return sum((t.amount for t in self.transactions if t.is_credit), start=self._zero())

    @property
    def total_out(self) -> Money:
        """The sum of the debits (withdrawals, outgoing transfers, payouts) in the period."""
        ...  # same, with `not t.is_credit`

    @property
    def closing_balance(self) -> Money:
        """The balance at the end of the period."""
        # Summed from signed_amount, not opening + in - out, so the invariant test compares two
        # calculations and catches totals that disagree with signed_amount.
        return sum((t.signed_amount for t in self.transactions), start=self.opening_balance)

    @override
    def __str__(self) -> str: ...  # format below

    def _zero(self) -> Money:
        return Money(Decimal("0"), self.account.currency)
```

`kw_only=True` lets the defaulted `start` / `end` sit before the required fields. The
generated `__repr__` is kept (every field, unambiguous). `_utc_text(moment) -> str` and
`_period_text(start, end) -> str` are private module-level functions:

```python
def _period_text(start: datetime | None, end: datetime | None) -> str:
    parts: list[str] = []
    if start is not None:
        parts.append(f"from {_utc_text(start)}")
    if end is not None:
        parts.append(f"before {_utc_text(end)}")
    return ", ".join(parts) or "all history"  # an empty join is "", which is falsy
```

(mypy would infer `list[str]` from the `append` calls, but the annotation is clearer and keeps
working if the `append`s are ever replaced; plan review 1, N1.)

**`str(statement)` format** (lines joined with `"\n"`, no trailing newline; sample IDs in this
plan are made up and unrelated to each other):

```
Statement for USD account 0b9e6c1d-5a3f-4e2b-9c8d-7f6a5b4c3d2e
Period: from 2026-01-15 09:30:00 UTC
Opening balance: 100.00 USD
2026-01-15 09:30:00 UTC DEPOSIT 50.00 USD, balance 150.00 USD (Ann Smith)
2026-01-15 09:30:00 UTC TRANSFER_OUT 10.00 USD, balance 140.00 USD (Ann Smith): Rent
Total in: 50.00 USD
Total out: 10.00 USD
Closing balance: 140.00 USD
```

The transaction lines are `[str(t) for t in self.transactions] or ["No transactions in this
period"]`, spliced into the line list with `*`.

### `src/banking/report.py` (new)

```python
"""BalancesReport: every client's accounts and balances, with totals per currency."""

@dataclass(frozen=True, slots=True, kw_only=True)
class ClientBalances:
    """One client and their accounts (snapshots), in the order the accounts were opened.

    Raises (on construction):
        ValueError: If an account belongs to another client.
    """

    client: Client
    accounts: tuple[Account, ...]

    @override
    def __str__(self) -> str: ...  # str(client), then "  " + str(account) per account,
                                   # or "  No accounts"


@dataclass(frozen=True, slots=True, kw_only=True)
class BalancesReport:
    """Every client with their accounts and balances, and the bank's total per currency.

    A read model, built by ``Bank.balances_report()``. There is no grand total: amounts in
    different currencies are never added (no exchange rates).
    """

    clients: tuple[ClientBalances, ...]  # in the order the clients were created

    @property
    def totals(self) -> dict[Currency, Money]:
        """The sum of all balances per currency held, in Currency order (a new dict per call)."""
        sums: defaultdict[Currency, Decimal] = defaultdict(Decimal)  # Decimal() is 0
        for entry in self.clients:
            for account in entry.accounts:
                sums[account.currency] += account.balance.amount
        return {
            currency: Money(sums[currency], currency)
            for currency in Currency
            if currency in sums
        }

    @override
    def __str__(self) -> str: ...
```

**`str(report)` format:**

```
Balances report
Ann Smith (ACTIVE, id 3c7e1f20-...)
  USD account 6f1c4b8a-...: 100.00 USD (OPEN)
  EUR account 9a2d5e71-...: 50.00 EUR (OPEN)
Ben Jones (ACTIVE, id d41f0a6c-...)
  No accounts
Totals: 100.00 USD, 50.00 EUR
```

With no clients the client part is the single line `No clients` and the last line is
`Totals: none`. Each line reuses `str(client)` / `str(account)`.

### `src/banking/bank.py` (modify)

```python
    async def statement(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> Statement:
        """Return the account's statement for ``[start, end)``; the full history by default.

        ``start`` is included and ``end`` is not, so consecutive periods never overlap. Bounds
        may be in any time zone; the statement holds them in UTC. Everything is read in one
        unit of work. The account is looked up before the bounds are checked, so an unknown
        account is reported first.

        Raises:
            TypeError: If account_id is not a UUID, or a bound is not a datetime.
            ValueError: If a bound is naive (no time zone), or start is after end.
            AccountNotFoundError: If no account has this ID.
        """
        _require_uuid(account_id, "account_id")
        async with self._new_uow() as uow:
            account = await uow.accounts.get(account_id)
            # The period first: this call checks both bounds and names the right one in errors.
            transactions = await uow.transactions.list_by_account(account_id, start=start, end=end)
            # [beginning, start) and [start, end) tile the ledger: nothing counted twice or missed.
            earlier = (
                await uow.transactions.list_by_account(account_id, end=start)
                if start is not None
                else []
            )
        opening = sum(
            (t.signed_amount for t in earlier), start=Money(Decimal("0"), account.currency)
        )
        return Statement(
            account=account,
            start=_as_utc(start),
            end=_as_utc(end),
            opening_balance=opening,
            transactions=tuple(transactions),
        )

    async def balances_report(self) -> BalancesReport:
        """Return every client with their accounts and balances, and the totals per currency.

        All clients and accounts are read in one unit of work, so the report is one consistent
        snapshot (no transfer is half in it).
        """
        async with self._new_uow() as uow:
            clients = await uow.clients.list_all()
            # A list comprehension, not tuple(<generator>): a generator expression that awaits
            # is an *async* generator, and tuple() can't consume one.
            entries = [
                ClientBalances(
                    client=client,
                    accounts=tuple(await uow.accounts.list_by_client(client.id)),
                )
                for client in clients
            ]
        return BalancesReport(clients=tuple(entries))


def _as_utc(bound: datetime | None) -> datetime | None:
    """Return the bound converted to UTC; None stays None.

    Only for bounds the ledger has already validated: astimezone() on a naive datetime would
    silently assume the machine's local zone.
    """
    return None if bound is None else bound.astimezone(UTC)
```

(The period query fits on one line at the 100-character limit, so it is written that way; plan
review 1 found that `ruff format` would join it otherwise.)

New imports in `bank.py`: `from datetime import UTC, datetime`, `from decimal import Decimal`,
`BalancesReport`, `ClientBalances`, `Statement`. No import cycle: `statement.py` and `report.py`
import only domain modules.

**Check order for `statement`:** ID guard → unit of work → account lookup
(`AccountNotFoundError`) → bound checks (from the ledger query). Consistent with CR 06: an
unknown account is reported before invalid input. A test pins it (plan review 1, S5).

### `src/banking/__init__.py` (modify)

Import and add `"BalancesReport"`, `"ClientBalances"`, `"Statement"` to `__all__`.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/transaction.py` | **Modified:** `is_credit` property; `signed_amount` uses it. |
| `src/banking/statement.py` | **New:** `Statement`, `_period_text`, `_utc_text`. |
| `src/banking/report.py` | **New:** `ClientBalances`, `BalancesReport`. |
| `src/banking/bank.py` | **Modified:** `statement()`, `balances_report()`, `_as_utc()`; imports. |
| `src/banking/__init__.py` | **Modified:** three new exports. |
| `tests/test_transaction.py` | **Modified:** `is_credit` test. |
| `tests/test_statement.py` | **New:** sync tests for `Statement`. |
| `tests/test_report.py` | **New:** sync tests for `ClientBalances` / `BalancesReport`. |
| `tests/test_bank.py` | **Modified:** `stepping_clock`, `dated_bank`, `opened_units` and `counting_bank` fixtures; statement and report tests. |
| `tests/test_package.py` | **Modified:** the three new names. |
| `docs/project/architecture.md` | **Modified:** status line (CR 08 implemented); `report.py` in the layout and in the sync-core list; the Statement bullet expanded (Q1, Q3 to Q8, Q14); a Balances report bullet (Q10, Q11); under the `Bank` details, "Reads": one unit of work, no lock, and why that is a consistent snapshot in memory (and what a database would need); two Key design decisions rows (derived totals; opening balance from the ledger). |
| `docs/python-guide/06-pythonic-practices.md` | **Modified:** §3: `frozen=True` is shallow, so `Statement.transactions` is a `tuple`; `functools.cached_property` needs a `__dict__`, so a `slots=True` dataclass uses plain properties; the generated `__eq__` is only a value equality when every field is a value (a `Statement` holds an `Account` entity). §9: point the `sum(..., start=)` example at `Statement.total_in`, add `defaultdict(Decimal)` from `BalancesReport.totals`, a three-line `itertools.groupby` counter-example (it needs a sort by the same key first, or a currency appears twice), and the `[...] or [fallback]` idiom. Use different sample IDs from the statement and report examples. |
| `docs/python-guide/07-testing.md` | **Modified:** §7: a clock that advances per call (`stepping_clock`, a closure) for date-range tests. |
| `docs/python-guide/08-async.md` | **Modified:** §2: `await` inside a list comprehension is fine; inside a generator expression it makes an async generator (the `tuple(...)` trap: mypy `arg-type`, runtime `TypeError`); `[x async for x in agen]` when the source itself is an async iterator ([PEP 530](https://peps.python.org/pep-0530/)); why the report awaits sequentially, not with `gather`, inside one unit of work. |

## Implementation steps

Each step starts with its failing test(s), then the code. Run `pytest`, `ruff check .`,
`ruff format --check .` and `mypy` after each.

1. **`Transaction.is_credit`.** Test `test_is_credit_only_for_deposit_and_transfer_in`,
   parametrized over every `TransactionType` with the expected `bool`. Add the property; make
   `signed_amount` use it (its existing tests stay green).
2. **`Statement` fields and totals.** In `tests/test_statement.py`, a local fixture `ledger`
   builds four real transactions on the conftest `account` (100.00 USD) with `fixed_clock`:
   deposit 50.00, withdraw 30.00, `transfer_to` another client's account 10.00 (title `"Rent"`),
   and a 5.00 transfer back from it (title `"Refund"`). Balances 150, 120, 110, 115. Tests:
   exact totals in / out (55.00 / 40.00), the invariant, the empty statement, frozen. Create the
   class with fields, `_zero`, the three properties.
3. **`Statement.__post_init__`.** Tests for a foreign transaction, a wrong-currency opening
   balance (both `ValueError`) and non-UTC bounds (parametrized: naive,
   `timezone(timedelta(hours=2))`, for both `start` and `end`). Add the checks, bounds first.
4. **`str(statement)`.** Exact-text test with the `ledger` and `start=FIXED_TIME`; the empty
   statement text; `_period_text` parametrized over the four bound combinations. Write the
   expected text as `"\n".join([...literal lines...])` with the IDs in f-strings.
5. **`Bank.statement`, full history.** Tests: AC 1 shape, AC 3 (opening 0.00, every entry,
   closing == `account.balance`), only that account's entries, unknown account, unknown account
   with a naive `start` (check order), string ID, one unit of work. Implement the method without
   `earlier` yet (a full-history statement needs no second query).
6. **`Bank.statement` with a range.** Add the `stepping_clock` helper (call *n* returns
   `FIXED_TIME + n days`, a closure over `itertools.count()`) and the `dated_bank` fixture over
   the same `storage`. Timeline per test: `open_account(100.00)` day 0, `deposit(50.00)` day 1,
   `withdraw(30.00)` day 2, `deposit(20.00)` day 3 (only successful operations call the clock).
   Tests: half-open range, opening balance from earlier entries (with `start` **exactly** on
   day 1, the 50.00 deposit's timestamp, expecting opening 100.00), the invariant with transfers
   (also asserting `closing_balance == account.balance`), bounds in another zone stored as UTC,
   invalid bounds (parametrized). Add the `earlier` query and `_as_utc`.
7. **`ClientBalances` and `BalancesReport.totals`.** In `tests/test_report.py`, real `Client`
   and `Account.open` objects (sync). Tests: totals per currency across clients, currency order
   and absent currencies, empty report, foreign account rejected. Implement.
8. **`str(report)`.** Exact-text tests (clients with and without accounts; empty report).
9. **`Bank.balances_report`.** Tests: AC 6 shape and order, totals across clients, empty bank,
   one unit of work (arranged through `bank` with at least two clients, one with an account;
   only the call under test goes through `counting_bank`). Implement.
10. **Exports.** Extend `test_public_names_are_importable_from_package` first, then
    `__init__.py`.
11. **Mutation checks** (on a scratch copy; revert each, report results for the scribe). Run
    every mutation with **`PYTHONDONTWRITEBYTECODE=1`** (or delete `__pycache__` before each
    run): Python decides whether a cached `.pyc` is stale from the source's mtime in whole
    seconds plus its size ([PEP 552](https://peps.python.org/pep-0552/)), so a same-size edit
    within one second can run the previous code and give a false pass or failure (plan review
    1, S6).
    - **A:** run the `earlier` query before the period query →
      `test_statement_with_invalid_bounds_raises` fails for a naive `start` and for a `date`
      (the message names `end`). Proves the ordering comment.
    - **B:** make `total_in` sum every transaction →
      `test_statement_closing_equals_opening_plus_in_minus_out` fails (in both files), as do the
      totals and exact-text tests.
    - **C:** drop `_as_utc` → `test_statement_stores_bounds_in_utc` fails with the `Statement`
      `ValueError`.
    - **D:** build the report through `self.list_clients()` / `self.list_accounts()` →
      `test_balances_report_reads_in_one_unit_of_work` fails. Needs the setup in step 9: with an
      empty bank, `list_clients()` alone opens exactly one unit of work.
    - **E:** use `end=start` → `end=start + timedelta(microseconds=1)` in the `earlier` query →
      `test_statement_opening_balance_sums_entries_before_start` fails (an entry counted twice).
      Needs `start` exactly on an entry's timestamp (step 6).
    - **F (expected to pass the invariant tests):** make `is_credit` miss `TRANSFER_IN` → the
      invariant tests stay green (both sides use `is_credit`), while the `is_credit` test, the
      exact totals test and the `closing_balance == account.balance` assertion fail. Record this
      as evidence for the Reasoning's claim.
12. **Docs** as in Changes by file.
13. **Final checks:** `pytest --cov=banking` (expect 100 % on the new modules), `ruff check .`,
    `ruff format --check .`, `mypy`, and `mypy --no-incremental`.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `bank.statement(...)` returns a frozen `Statement` with account, period, opening balance, transactions oldest first, total in, total out, closing balance | `test_statement_returns_account_period_balances_and_transactions_oldest_first` in `tests/test_bank.py` (dated bank, entries on days 0 to 3, `start` day 1); `test_statement_is_frozen`, `test_statement_totals_split_credits_and_debits` in `tests/test_statement.py` |
| Opening + total in − total out == closing (tested) | `test_statement_closing_equals_opening_plus_in_minus_out` in `tests/test_statement.py` (the four-entry ledger) and in `tests/test_bank.py` (range with a transfer in and out; also asserts `closing_balance == account.balance`); `test_statement_without_transactions_closes_at_opening_balance` in `tests/test_statement.py` |
| Without a date range the statement covers the full history | `test_statement_without_range_covers_full_history` in `tests/test_bank.py` (opening 0.00, every entry, closing == `account.balance`); `test_statement_with_range_includes_start_and_excludes_end`, `test_statement_opening_balance_sums_entries_before_start` in `tests/test_bank.py` (the contrast) |
| `str(statement)` prints a readable text statement (one line per transaction) | `test_str_statement_shows_header_period_opening_one_line_per_transaction_and_totals`, `test_str_statement_without_transactions_says_so`, `test_str_statement_describes_period` (parametrized: all history / from / before / both) in `tests/test_statement.py` |
| No combined cross-currency statement; each account has its own | `test_statement_contains_only_that_accounts_transactions` in `tests/test_bank.py` (a client with a USD and an EUR account, plus a transfer partner); `test_statement_with_another_accounts_transaction_raises_value_error`, `test_statement_with_opening_balance_in_other_currency_raises_value_error` in `tests/test_statement.py` |
| `bank.balances_report()` returns every client with accounts and balances, plus a total per currency | `test_balances_report_lists_every_client_with_accounts_in_order` (includes a client without accounts), `test_balances_report_totals_balances_per_currency`, `test_balances_report_of_empty_bank_is_empty`, `test_balances_report_reads_in_one_unit_of_work` in `tests/test_bank.py`; `test_totals_sum_balances_per_currency_across_clients`, `test_totals_list_held_currencies_in_currency_order`, `test_totals_of_empty_report_is_empty`, `test_client_balances_with_another_clients_account_raises_value_error`, `test_str_report_lists_clients_accounts_and_totals`, `test_str_empty_report_says_no_clients` in `tests/test_report.py` |

Further tests (error paths and design decisions): `test_is_credit_only_for_deposit_and_transfer_in`
(`tests/test_transaction.py`); `test_statement_with_non_utc_bound_raises_value_error`
(parametrized) in `tests/test_statement.py`; `test_statement_of_unknown_account_raises_account_not_found`,
`test_statement_of_unknown_account_with_naive_bound_raises_account_not_found` (check order:
`await bank.statement(uuid4(), start=datetime(2026, 1, 1))`, naive on purpose),
`test_statement_with_string_account_id_raises_type_error`,
`test_statement_with_invalid_bounds_raises` (parametrized: naive `start` → `ValueError` naming
`start`; a `date` → `TypeError`; `start > end` → `ValueError`),
`test_statement_stores_bounds_in_utc` (bounds in UTC+2 → same instants, `tzinfo is UTC`),
`test_statement_reads_in_one_unit_of_work` in `tests/test_bank.py`; the package export test.

**Setups that make the mutation checks meaningful (plan review 1, S4):**
`test_statement_opening_balance_sums_entries_before_start` uses `start=day 1`, the exact
timestamp of the 50.00 deposit, and expects opening 100.00. The "one unit of work" tests arrange
through `bank` / `dated_bank` over the same `storage` and only act through `counting_bank`. The
report test has at least two clients, one of them with an account.

**Not tested here on purpose:** "oldest first" and the stable order of equal timestamps are the
repository's contract, tested in CR 04's repository tests. Through `Bank`, entries are always
appended in time order, so a `Bank` test of sorting could never fail; the AC 1 test only checks
the IDs come back in the order they were made.

**Test-writing notes (lessons from CR 01 to 07):** one statement inside `pytest.raises`
(ruff `PT012`); `match=re.escape(...)` with the full message; compare entities by `id` (reads
return copies), e.g. `[t.id for t in statement.transactions] == [...]`; no `if` / `for`
statements in test bodies; `# type: ignore[arg-type]  # runtime guard` on deliberate wrong
types and `# type: ignore[misc]  # frozen dataclass` on the frozen test. The "one unit of work"
tests use a `counting_bank` fixture whose factory is a small local function that appends each
new `InMemoryUnitOfWork` to an `opened_units: list[InMemoryUnitOfWork]` fixture, then
`assert len(opened_units) == 1`.

## Standards that apply

- [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  frozen, slotted, `kw_only` read models; `__str__` written by hand, `__repr__` generated.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): built-in
  `ValueError` for programming errors, domain errors for bad input (Q14).
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `tuple[T, ...]`
  fields, `@override`, return concrete `dict[Currency, Money]`.
- [06 §9 idioms](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony):
  `sum(..., start=Money(...))`, comprehensions, truthiness (`or` fallbacks), a plain nested
  `for` where a comprehension would be crammed.
- [06 §10 traps](../../../python-guide/06-pythonic-practices.md#10-common-traps): aware
  datetimes, `tzinfo is UTC`; returning internal mutable state (`totals` builds a new dict).
- [07 §5–8](../../../python-guide/07-testing.md): `pytest.raises` with one statement,
  parametrize, real domain objects, injected clock, tests that can actually fail.
- [08 §2 and §8](../../../python-guide/08-async.md): await in comprehensions; sync core, async
  shell.

## Reasoning: why this approach

**Read models are snapshots, so they are frozen dataclasses.** A `Statement` is a snapshot of
facts, not an entity with a lifecycle. In Java this would be a `record`. `frozen=True` gives
immutability and a generated `__eq__` / `__hash__`; `kw_only=True` keeps the five-field
constructor readable (three of them hold money or time). Two caveats a Java developer should
know (both also hold for Java records):

- `frozen` is **shallow**: a `list` field could still be appended to. That is why
  `transactions` is a `tuple[Transaction, ...]` and `Transaction` is itself frozen. The `account`
  field is a mutable `Account`, but it is a private copy from the repository that nobody else
  holds, and `Account` has no public way to change it without a `Client` and a clock; the
  docstring calls it a snapshot.
- The generated `__eq__` compares fields, and `Account` / `Client` are entities with identity
  equality. Every read returns new copies, so two `bank.statement(same_id)` calls give
  **unequal** statements, and the hash includes the account's identity. That is harmless
  (nothing compares statements or reports), but it means "value equality" really holds only for
  `Money` and `Transaction`, not for these read models (plan review 1, N3). `eq=False` would say
  so in code; the default is kept because it costs nothing and the guide explains it.

**Derived values are properties, not fields.** If the totals were fields, a caller (or a bug in
`Bank`) could build a statement whose closing balance disagrees with its transactions. As
properties they are always consistent with the data: "make the wrong state unrepresentable". The
cost is recomputing a small sum on each access. `functools.cached_property` would cache it, but
it stores the value in the instance's `__dict__`, and a `slots=True` dataclass has none
([functools docs](https://docs.python.org/3/library/functools.html#functools.cached_property)).
Statements are small, so plain properties are the honest choice.

**What the invariant test can and can't catch (revised after plan review 1, S1).** `total_in`
and `total_out` split on `is_credit`; `closing_balance` adds `signed_amount`s onto the opening
balance. If `closing_balance` were `opening + total_in - total_out`, the AC 2 test would check
an identity and could never fail. This way it fails if the totals and `signed_amount` disagree,
for example a wrong filter in `total_in` (mutation B). It cannot catch a type that is classified
wrongly everywhere, because both sides use `is_credit` (mutation F). Three tests catch that
instead: the parametrized `is_credit` test, the exact totals in
`test_statement_totals_split_credits_and_debits`, and `closing_balance == account.balance` in the
Bank tests, where `Account` computes the balance on its own. Sharing `is_credit` is still the
right design (one source of truth for "which types add money"); it only narrows what the
invariant test proves, and the plan says so instead of overclaiming.

**The opening balance comes from the ledger, not from `balance_after`.** The architecture's
invariant is "balance == sum of the account's ledger entries", so the balance at `start` is the
sum of the entries before it. Because the ledger query is half-open, `[beginning, start)` and
`[start, end)` tile the history with no gap and no overlap: no entry is counted twice even when
one sits exactly at `start` (mutation E). Reading `balance_after` of the last earlier entry
would also work, and is O(1) for a database, but needs the same query, special-cases "no
earlier entry", and trusts one stored field instead of the invariant the project already
tests.

**Bounds: the ledger's contract, plus UTC in the result.** The repository already validates
bounds (type, awareness, order), so `Bank` doesn't repeat it; it only calls the period query
**first**, so a bad `start` is reported as `start` and not as the second query's `end`
(mutation A). After validation, `_as_utc` converts the bounds, so `Statement` can insist on
`tzinfo is UTC` like `Transaction` does and print a truthful "UTC". The conversion must come
after validation: `datetime.astimezone()` on a naive value silently assumes the machine's local
zone ([datetime docs](https://docs.python.org/3/library/datetime.html#datetime.datetime.astimezone)).
Dates (and "which day, in whose time zone") are left to CR 10, where the HTTP query parameters
are. Bad bounds raise built-in `TypeError` / `ValueError`, not a `BankingError`: at the `Bank`
level a naive datetime is a caller's bug; for HTTP users CR 10 validates at the edge (see Notes
for later CRs).

**Built-in errors for the read models' own checks (plan review 1, S2).** Only `Bank` builds a
`Statement` or `ClientBalances`, from data it computed or loaded itself, so a wrong currency or
a foreign account there is a bug in our code. The project's rule (`Account._check_operation`:
"a bug in the caller, not bad user input, so a ValueError") applies. `CurrencyMismatchError`
would be wrong in a second way: CR 10 maps it to 422 "your input was invalid", so our bug would
be blamed on the client instead of becoming a 500.

**One unit of work, no lock, and why that is a consistent snapshot here.** Each method opens
one block and only reads, so its commit is a no-op. A reader can't see half a transfer, because
a commit is three `dict.update` calls with no `await`. Note that the in-memory unit of work
reads committed data *live* (a `ChainMap` over the shared dicts), so strictly it gives "read
committed", not a snapshot: a commit that ran *between* two reads of one block would be seen by
the second read only. That cannot happen in memory, because none of the repositories' `await`s
ever suspends, so the whole block runs without another task in between. A database adapter
(not planned) would need snapshot isolation (for example `REPEATABLE READ`) for the same
guarantee. Taking every account's lock instead would stop all money movement while an admin
reads a report, for no gain here. CR 05's note still matters: calling `list_clients()` and then
`list_accounts()` per client would be N+1 separate blocks, and that *would* break the snapshot
as soon as anything suspends (mutation D pins the one-block shape).

**Sequential awaits in a list comprehension.** `balances_report` awaits `list_by_client` once
per client inside a list comprehension, which Python allows in an `async def`
([PEP 530](https://peps.python.org/pep-0530/)). The same expression as a generator inside
`tuple(...)` would be an *asynchronous* generator expression
([language reference](https://docs.python.org/3/reference/expressions.html#generator-expressions)),
which `tuple()` cannot iterate; plan review 1 confirmed both mypy (`arg-type`) and the runtime
(`TypeError: 'async_generator' object is not iterable`) reject it. `asyncio.gather` is
deliberately not used: the in-memory calls never wait, and a real database session (one
connection) does not allow concurrent queries on it anyway. A database would use one join
instead of N queries; that is the adapter's business, behind the same `Bank` method.

**`defaultdict(Decimal)` for the totals.** The learning goal names `defaultdict` and
`itertools.groupby`. `defaultdict(Decimal)` works like Java's `map.merge(key, value,
BigDecimal::add)`: `Decimal()` is `Decimal("0")`, so a missing currency starts at zero.
`Money` can't be the default, because the factory gets no key and doesn't know the currency.
Summing `Decimal` amounts with at most two places is exact (CR 03's `MAX_AMOUNT` reasoning), and
each total becomes `Money` again at the end, in `Currency` order so the output is stable whatever
order accounts were opened in. `groupby` would need the accounts sorted by currency first, a
classic trap: it groups only *consecutive* equal keys, so unsorted input makes USD appear twice
(the guide shows this as a counter-example; see Alternatives).

**`str()` reuses the pieces that already exist.** `Transaction.__str__` was written in CR 03
as "a statement-like line", and `Client` / `Account` have readable `__str__`s. Reusing them keeps
one format per object, and a statement line looks exactly like a transaction printed anywhere
else. The `[...] or ["No transactions in this period"]` idiom uses truthiness (an empty list is
falsy) instead of an `if len(...) == 0` branch.

**`report.py` as its own module.** "One main class per module" (architecture.md) and a report
is not a statement. `ClientBalances` is the report's row type and lives next to it, like an
`Enum` next to its class.

**Proportionality.** No new repository method (`list_all` + `list_by_client` are enough), no
exception classes (only programming errors and existing domain errors), no API, no pagination.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Totals and closing balance as stored fields, computed by `Bank` | Values visible in `repr`; no recomputation | An inconsistent statement can be built; logic in the service | Derived properties (Q5) |
| `closing_balance = opening + total_in - total_out` | One line | Makes the AC 2 test a tautology (plan review 1, mutation B+G) | Independent `signed_amount` sum |
| `signed_amount` keeps its own type check instead of using `is_credit` | The invariant test would also catch a consistent misclassification | Two lists of credit types that can drift apart | One source of truth; other tests catch misclassification (Reasoning) |
| `functools.cached_property` for the totals | Computed once | Needs `__dict__`; fails on a `slots=True` dataclass | Plain properties; statements are small |
| `transactions: list[Transaction]` | Natural from the repository | Mutable inside a "frozen" object; unhashable | `tuple[Transaction, ...]` |
| `CurrencyMismatchError` for a wrong-currency opening balance (revision 1) | Names the problem precisely | A domain error (422 in CR 10) for what is our bug | `ValueError` (Q14, plan review 1 S2) |
| `start` / `end` as `date`s, inclusive | Friendlier for people | Needs a time zone to define a "day"; differs from the ledger contract | Aware datetimes, half-open (Q1); CR 10 converts |
| Opening balance from the last earlier entry's `balance_after` | O(1) with an index | Same query; special case for "none"; trusts one field over the invariant | Sum of earlier `signed_amount`s (Q4) |
| A `Statement.from_ledger(...)` classmethod that sums the earlier entries | All arithmetic in the domain | A second construction path for one `sum()` line; the caller still has to fetch the entries | `Bank` sums the opening balance; `Statement` derives the rest |
| Statement with only `account_id` and `currency` instead of the `Account` | Fully immutable; real value equality | The request asks for "the account"; CR 10 / 14 want its status too | `Account` snapshot (Q3) |
| Report built from `list_clients()` + `list_accounts()` | Reuses public methods | N+1 units of work: not one snapshot (CR 05 note) | One unit of work |
| A new `AccountRepository.list_all()` | One query for the report | Protocol change for a convenience | `list_all` + `list_by_client` (CR 04 note) |
| `itertools.groupby` for the totals | Named in the learning goals | Groups consecutive keys only: needs a sort by currency first, easy to get wrong | `defaultdict(Decimal)`; `groupby` shown as a counter-example in the guide |
| Totals for all three currencies, zero when absent | Stable keys | `defaultdict` pointless; shows currencies the bank doesn't hold | Held currencies only, in `Currency` order (Q11) |
| A per-account lock (or all locks) for reads | Consistent even with a suspending store | Blocks money movement; not needed in memory | No lock (Q12); a database would use snapshot isolation |
| Own aligned column format for statement lines | Neater columns | A second format for a transaction | `str(transaction)` (Q7) |
| Statement and report in one `statement.py` | Matches the request's scope list literally | Two unrelated main classes in one module | `report.py` (Q9) |

## Risks

- **Totals above `MAX_AMOUNT`.** `total_in` / `total_out` over a very long history, or a
  bank-wide total, above 999 999 999 999 999.99 raise `InvalidAmountError`. Unrealistic here;
  balances themselves can't exceed it, so `closing_balance` and `opening_balance` can't. A
  follow-up could give read models a wider amount type if it ever matters.
- **Snapshot consistency depends on a non-suspending store** (Reasoning). Documented in
  `architecture.md` so a future database adapter knows it needs snapshot isolation. No test can
  prove a negative here; mutation D pins the one-block shape that makes it possible.
- **The stepping clock depends on how often operations call the clock** (once per successful
  deposit, withdrawal, transfer or opening deposit; `create_client` never). If a later CR adds
  a clock call, the date tests shift by a day and fail loudly, not silently.
- **mypy and `sum()` with `Money`.** Confirmed by plan review 1's prototype:
  `sum(..., start=Money(...))` is typed `Money` under strict mode. The `totals` comprehension is
  split over several lines to stay under the 100-character limit (E501).
- **Stale bytecode during mutation checks** can fake a result; step 11 disables it (S6).
- **Privacy.** A statement prints the client-name snapshots and transfer titles of its own
  account only: never the other side of a transfer (CR 07 kept the `TRANSFER_IN` out of the
  sender's view, and `Statement` rejects another account's entries). The report prints every
  client's name, so CR 11 must make it admin-only. The generated `repr` of a `Statement` prints
  every transaction, client names included (as `Transaction`'s own repr does): large in a log
  line, and relevant for CR 15.

### Notes for later CRs (not acted on here)

- **CR 10 (API):** `GET /accounts/{id}/statement?from=&to=`: decide whether the parameters are
  dates (convert `to` to the next day's midnight, in UTC or the customer's zone) or datetimes;
  money fields as strings; the transaction list can include `transfer_id`. The bounds'
  `TypeError` / `ValueError` are programming errors at the `Bank` level, so the query schema
  must reject naive datetimes (Pydantic `AwareDatetime`) and `from > to` (a model validator)
  with 422 before `Bank` is called; otherwise they become 500s. CR 08's only domain error is
  `AccountNotFoundError` (404), and the check-order test guarantees an unknown account gives 404
  even with bad bounds. `GET /admin/balances`: totals as a JSON object keyed by currency,
  amounts as strings.
- **CR 11:** statements for the owner or an admin only (another customer's account is a 404);
  `balances_report` admin only.
- **CR 14:** closed clients and accounts stay in the report and keep their statements;
  `CLOSING_PAYOUT` already counts as money out through `is_credit`.
- **CR 15:** statements print the ledger's `client_name` snapshots, and so do the generated
  `repr`s of `Statement` and `Transaction`; anonymising (CR 04 follow-up 13) must decide what old
  statements and log output show.
- **For the owner (not a CR):** `CLAUDE.md`'s Async conventions list the sync classes as
  "`Money`, `Client`, `Account`, `Transaction` and exceptions". `architecture.md` will name
  `Statement` and `BalancesReport` too; adding them to `CLAUDE.md` is the owner's choice (plan
  review 1, N7). This plan does not edit `CLAUDE.md`.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying CR 03 Q11 (`signed_amount`, `sum(start=)`), CR 04 Q6 / follow-up 10 (half-open aware bounds; `list_all` + `list_by_client`), CR 05 follow-up 4 (report in one unit of work), CR 06's "reads need no lock" and CR 07's statement notes (own half of a transfer, title shown, transfer types as in / out). CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must fix) | **S1:** Reasoning and the `closing_balance` comment now say the invariant test catches totals that disagree with `signed_amount` (mutation B), not a type misclassified everywhere (mutation F), and name the three tests that do; the Bank transfer invariant test also asserts `closing_balance == account.balance`; new mutation F records it; an Alternatives row. **S2:** a wrong-currency opening balance raises `ValueError` (Q14, docstring, snippet, step 3, test renamed `..._raises_value_error`, `CurrencyMismatchError` import dropped), with a Reasoning paragraph and an Alternatives row. **S3:** CR 10 note: reject naive datetimes (`AwareDatetime`) and `from > to` with 422 in the schema; CR 08's only domain error is `AccountNotFoundError`. **S4:** test-plan paragraph and steps 6 / 9 / 11 pin the setups for mutations D and E. **S5:** new test `test_statement_of_unknown_account_with_naive_bound_raises_account_not_found` (step 5, test plan). **S6:** step 11 runs mutations with `PYTHONDONTWRITEBYTECODE=1` (PEP 552), plus a Risks line. **Nice to know:** N1 annotation described as "clearer", not required; N2 `[x async for x in agen]` and the confirmed errors in the 08 §2 change; N3 Reasoning no longer claims value equality for the read models; N4 `repr` in the Privacy risk and the CR 15 note; N5 "oldest first" is the repository's contract, noted in the test plan; N6 `groupby` counter-example in the 06 §9 change; N7 `CLAUDE.md` flagged for the owner, distinct sample IDs. Formatting: the `totals` comprehension split (E501), the period query on one line, `_as_utc` docstring with a one-line summary. Design otherwise unchanged. |
