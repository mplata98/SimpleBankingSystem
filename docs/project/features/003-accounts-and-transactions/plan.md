# Plan for CR-003: Accounts and transactions

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the two domain classes that move money, both **synchronous** like `Money` and
`Client` ([architecture.md, sync core](../../architecture.md#sync-core-async-shell)):

- **`Account`** (`src/banking/account.py`): one currency, owned by one client (referenced by
  `client_id`), with a `uuid4` ID, a status `AccountStatus` (`OPEN`, `CLOSED`) and a balance that
  can only be **read** from outside (`@property`, no setter). Money moves only through
  `deposit()` and `withdraw()`, and each call **returns** the `Transaction` it produced. The
  account keeps no history: storing transactions is the ledger's job (CR 04).
- **`Transaction`** (`src/banking/transaction.py`): an immutable record (frozen dataclass) of one
  balance change, with a `TransactionType` (`DEPOSIT`, `WITHDRAWAL`, `TRANSFER_IN`,
  `TRANSFER_OUT`, `CLOSING_PAYOUT`; only the first two are produced in this CR). It snapshots the
  client's name at that moment, records who performed it, and has a timezone-aware UTC timestamp
  taken from an **injectable clock** (`Callable[[], datetime]`).

Rules: zero or negative amounts raise `InvalidAmountError` (amounts with more than 2 decimals
can't even be built as `Money`, CR 01); another currency raises `CurrencyMismatchError`;
withdrawing more than the balance raises the new `InsufficientFundsError` and leaves the balance
unchanged; any operation on a `CLOSED` account raises the new `AccountClosedError`. Opening an
account with an initial balance > 0 produces an opening `DEPOSIT`; 0 produces no transaction; a
negative one raises `InvalidAmountError`.

The invariant to prove: **balance == sum of the account's transactions** (credits minus debits).
Until auth exists (CR 11), callers pass a fixed "system" user ID as `performed_by`.

This CR also lands earlier follow-ups:

- **Guide examples** (CR 02 follow-up 1, CR 02 code review 1 S1): move the remaining
  `client.balance` / `Client.deposit` examples in guide 04 (mypy example), 06 §7/§9,
  `07-testing.md`, `08-async.md` and `09-fastapi.md` to the real `Account`, and replace the
  illustrative `Account` snippet in 06 §2 with the real one. Guide 06 §3's `Transaction` example
  and §4's non-existent `Client.from_dict` (CR 02 follow-up 2) are fixed on the way, because both
  are about this CR's classes.
- **Money upper bound** (CR 01 follow-up 2, plan review 2 N3, code review 1 N2): `Decimal`'s
  default context keeps 28 significant digits, so `1E+30 + 0.01` silently loses the cent, and
  `Money.parse("1E+1000000", ...)` is accepted. `Account` is the first code that adds amounts
  repeatedly (balance + deposit), so the bound lands here (Q8).

Out of scope: storage and the ledger (CR 04), `Bank` and locks (CR 05/06), transfers (CR 07),
closing (CR 14), users (CR 11).

## Open questions

The owner has pre-approved plans; each default below is what the plan uses.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | Where does the clock live: on the `Account`, or passed to each operation? | **Passed to each operation** as a keyword-only `clock: Clock = utc_now`. The `Bank` (CR 05) owns the clock and passes `clock=self._clock`. An entity should not carry a function around: repositories copy accounts (CR 04) and SQLite rebuilds them (CR 16), and neither can store a callable. The default `utc_now` keeps the class usable in a REPL. |
| Q2 | `Transaction.client_name` is a snapshot, but `Account` only knows `client_id`. Where does the name come from? | **The caller passes the owning `Client`** (`client=` keyword). The account checks `client.id == self.client_id` and raises `ValueError` otherwise (a programming error in the caller, not user input), and `TypeError` if `client` is not a `Client`. Passing a bare `client_name: str` would let a wrong name be recorded silently. |
| Q3 | How is "opening with an initial balance" expressed, given `deposit()` returns a transaction and `__init__` can't? | **`Account(client_id, currency)`** creates an empty, open account (balance 0, no transaction, so the invariant holds). The alternative constructor **`Account.open(client, currency, initial_balance, *, performed_by, clock=utc_now)`** returns `(account, opening_transaction_or_None)`. |
| Q4 | What type is `performed_by`, and what is the "system" user ID? | **`UUID`**, like every other ID (architecture: IDs are `uuid4`; CR 11 users will have UUIDs). `SYSTEM_USER_ID: Final = UUID(int=0)` (the nil UUID, `00000000-0000-0000-0000-000000000000`) is defined in `transaction.py`. It is not re-exported from `banking`, because it disappears from normal use when auth arrives (CR 11). |
| Q5 | Is `Account.status` a plain attribute or a read-only property? | **A plain attribute**, exactly like `Client.status` (CR 02 Q5). Nothing in this CR closes an account; CR 14 adds `close()` (only at balance 0) and can turn `status` into a read-only property then without changing any reader. Tests set `account.status = AccountStatus.CLOSED` directly. |
| Q6 | In which order are the checks made when several fail at once? | (1) programming-error guards: `money` is a `Money`, `client` is the owning `Client` (`TypeError` / `ValueError`); (2) `AccountClosedError` (a closed account rejects *every* operation); (3) `CurrencyMismatchError`; (4) `InvalidAmountError` (not positive); (5) withdraw only: `InsufficientFundsError` (needs a valid amount to compare). The order is documented in the docstrings; only the "every failure leaves the balance unchanged" rule is tested, not the precedence between domain errors. |
| Q7 | May a withdrawal take the balance to exactly zero? | **Yes.** `money > balance` is rejected; `money == balance` leaves 0. Boundary tests: exactly the balance, and one cent over. |
| Q8 | Should the Money upper bound land in this CR, and how? | **Yes, in `Money` itself:** `MAX_AMOUNT: Final = Decimal("999999999999999.99")` (just under 10^15, 17 significant digits). `Money.__post_init__` rejects `abs(amount) > MAX_AMOUNT` with `InvalidAmountError(amount, "exceeds the maximum of 999999999999999.99")`. Because every `Money` is below 10^15, the exact sum or difference of two has at most 18 digits, which fits the default 28-digit context, so `+` and `-` can **never round**; a result above the bound raises instead. A deposit that would push the balance over the bound raises `InvalidAmountError` and leaves the balance unchanged. See Reasoning. |
| Q9 | What does `Transaction` validate itself? | **Only the timestamp:** its `tzinfo` must be the `datetime.UTC` object (`timestamp.tzinfo is not UTC` raises `ValueError`). This rejects naive datetimes (`tzinfo is None`), other zones, and zero-offset zones that are not UTC (`ZoneInfo("Europe/London")` in winter, `timezone(timedelta(0), "GMT")`), whose offset is only *sometimes* zero or whose name would make `__str__`'s literal `UTC` misleading. It guards the one input that comes from injected, external code (the clock). Everything else is built by `Account`, which already enforces the rules; a `Transaction` is a record, not a second validator. See Reasoning (revision 2, plan review 1 S2). |
| Q10 | `__repr__` / `__str__` formats? | `Account`: hand-written `repr` `Account(id=UUID('…'), client_id=UUID('…'), currency=Currency.USD, balance=Money(Decimal('100.00'), Currency.USD), status=AccountStatus.OPEN)`; `str` `USD account 1b4e…: 100.00 USD (OPEN)`. `Transaction`: the **dataclass-generated** `repr` (all fields with names, unambiguous); hand-written `str` `2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith)`, with `: <title>` appended when a title is set. |
| Q11 | How does the invariant test add credits and subtract debits without logic in the test? | A read-only **`Transaction.signed_amount`** property: `+amount` for `DEPOSIT` and `TRANSFER_IN`, `-amount` for `WITHDRAWAL`, `TRANSFER_OUT`, `CLOSING_PAYOUT`. The test then reads `sum((t.signed_amount for t in txs), start=Money(Decimal("0"), Currency.USD))`. CR 08 (statements: totals in and out) reuses it. |
| Q12 | Re-export from `banking`? | **Yes:** `Account`, `AccountStatus`, `Transaction`, `TransactionType`, `InsufficientFundsError`, `AccountClosedError`; the exact `__all__` test is extended. `Clock`, `utc_now`, `SYSTEM_USER_ID` and `MAX_AMOUNT` stay importable from their modules only (like `DECIMAL_PLACES`). |
| Q13 | Do the new error messages include the amounts? | `InsufficientFundsError(*, balance, requested)` (keyword-only): `Insufficient funds: requested 100.01 USD, balance is 100.00 USD`, with `balance` and `requested` attributes. The wording names no operation, because CR 07 transfers raise the same error and from CR 10 the text reaches API clients (plan review 1 S1). `AccountClosedError(account_id)`: `Account <uuid> is closed`. Neither contains personal data (no name). The account owner sees these in API responses later; that is intended. |
| Q14 | Equality? | `Account` is an **entity**: identity equality inherited from `object`, like `Client`. `Transaction` keeps the dataclass-generated value equality and hash (frozen); two different transactions always differ in `id` anyway. |

## Design

**Layer:** domain core only (sync). `account.py` and `transaction.py` import only the standard
library and `banking` modules. No repository, service or API changes. No architecture change: the
plan fills in details that `architecture.md` leaves open (Q1 to Q3), and records them there.

Module dependencies (no cycles): `exceptions` ← `money` ← `transaction` ← `account` → `client`.

### `src/banking/money.py` (modified, Q8)

```python
MAX_AMOUNT: Final = Decimal("999999999999999.99")
"""Largest absolute amount. Keeps every sum of two amounts exact in Decimal's 28-digit context."""
```

In `Money.__post_init__`, **after** the finite check (comparing a NaN raises
`decimal.InvalidOperation`), next to the decimal-places check:

```python
if self.amount.copy_abs() > MAX_AMOUNT:
    raise InvalidAmountError(self.amount, f"exceeds the maximum of {MAX_AMOUNT}")
```

`copy_abs()` rather than `abs()`: `abs()` rounds to the context precision, `copy_abs()` is exact.
Update the class docstring's `Raises` section.

### `src/banking/exceptions.py` (add, and one docstring change)

```python
from uuid import UUID

if TYPE_CHECKING:
    from banking.money import Currency, Money


class InvalidAmountError(BankingError):
    """An amount is not acceptable: unparseable, not finite, >2 decimals, not positive,
    or above the maximum."""          # docstring only; __init__ unchanged (plan review 1 S5)


class InsufficientFundsError(BankingError):
    """A debit (withdrawal, later a transfer) is larger than the account balance."""

    def __init__(self, *, balance: "Money", requested: "Money") -> None:
        super().__init__(f"Insufficient funds: requested {requested}, balance is {balance}")
        self.balance = balance
        self.requested = requested


class AccountClosedError(BankingError):
    """An operation was attempted on a closed account."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Account {account_id} is closed")
        self.account_id = account_id
```

- **Neutral message** (plan review 1 S1): an exception type is shared by every operation that
  raises it, so its message must not name one. The caller already knows what it called.
- **Keyword-only arguments** (plan review 1 N4): `balance` and `requested` are both `Money`, so
  swapping them positionally would type-check and silently produce a wrong message. The bare `*`
  forces `InsufficientFundsError(balance=..., requested=...)`, the same reason `Transaction` is
  `kw_only`. It also frees the message order (requested first) from the parameter order.

### `src/banking/transaction.py` (new)

```python
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final, override
from uuid import UUID, uuid4

from banking.money import Money

type Clock = Callable[[], datetime]
"""A function returning the current time; injected so tests can use a fixed time."""

SYSTEM_USER_ID: Final = UUID(int=0)
"""performed_by for operations until authentication exists (CR 11): the nil UUID."""


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime (the default clock)."""
    return datetime.now(UTC)


class TransactionType(StrEnum):
    """What kind of balance change a transaction records."""

    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    TRANSFER_IN = "TRANSFER_IN"        # CR 07
    TRANSFER_OUT = "TRANSFER_OUT"      # CR 07
    CLOSING_PAYOUT = "CLOSING_PAYOUT"  # CR 14


_CREDIT_TYPES: Final = frozenset({TransactionType.DEPOSIT, TransactionType.TRANSFER_IN})


@dataclass(frozen=True, slots=True, kw_only=True)
class Transaction:
    """An immutable record of one balance change on one account (a ledger entry).

    Raises (on construction):
        ValueError: If timestamp's tzinfo is not datetime.UTC (naive, another zone, or a
            zero-offset zone other than UTC, such as GMT or Europe/London in winter).
    """

    account_id: UUID
    client_id: UUID
    client_name: str            # snapshot at this moment; kept after a rename
    type: TransactionType
    amount: Money               # always positive; the type gives the direction
    timestamp: datetime         # timezone-aware UTC, from the injected clock
    balance_after: Money
    performed_by: UUID          # user ID; SYSTEM_USER_ID until CR 11
    id: UUID = field(default_factory=uuid4)
    transfer_id: UUID | None = None  # CR 07
    title: str | None = None         # CR 07

    def __post_init__(self) -> None:
        # `is UTC`, not "offset is zero": Europe/London has offset 0 only in winter.
        if self.timestamp.tzinfo is not UTC:
            raise ValueError(
                f"Transaction timestamp must be timezone-aware UTC, got {self.timestamp!r}"
            )

    @property
    def signed_amount(self) -> Money:
        """The amount as a balance change: positive for credits, negative for debits."""

    @override
    def __str__(self) -> str: ...  # 2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith)
```

- `kw_only=True`: with 11 fields, positional construction would be unreadable and easy to get
  wrong; every caller writes `Transaction(account_id=..., type=..., ...)`. It also lets fields
  with defaults (`id`) sit anywhere in the class body. This is Python's built-in answer to the
  Java builder pattern.
- `id` uses `field(default_factory=uuid4)`, so a new transaction gets a fresh ID, and CR 16 can
  still pass a stored one. There is deliberately **no default for `timestamp`**
  (`default_factory=datetime.now` would hide the clock and make tests depend on real time).
- `signed_amount`: `self.amount if self.type in _CREDIT_TYPES else Money(self.amount.amount.copy_negate(), self.amount.currency)`.
  `copy_negate()` rather than unary `-`, for the same reason as `copy_abs()` in `Money`: unary
  minus is an arithmetic operation that rounds to the context precision, `copy_negate()` only
  flips the sign and is always exact (plan review 1 N1). With `MAX_AMOUNT` in place `-` could
  never round either, but one consistent rule is easier to teach than "it's fine here because…".
- `__str__`: `f"{self.timestamp:%Y-%m-%d %H:%M:%S} UTC {self.type} {self.amount}, balance {self.balance_after} ({self.client_name})"`,
  plus `f": {self.title}"` when `self.title is not None`. The literal `UTC` is truthful because
  `__post_init__` guarantees the zone.

### `src/banking/account.py` (new)

```python
from decimal import Decimal
from enum import StrEnum
from typing import Final, Self, override
from uuid import UUID, uuid4

from banking.client import Client
from banking.exceptions import (
    AccountClosedError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
)
from banking.money import Currency, Money, require_positive
from banking.transaction import Clock, Transaction, TransactionType, utc_now


class AccountStatus(StrEnum):
    """Lifecycle status of an account. CR 14 adds closing."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"


class Account:
    """A client's account in one currency. The balance changes only through deposit/withdraw.

    Raises (on construction):
        TypeError: If client_id is not a UUID or currency is not a Currency.
    """

    __slots__ = ("_balance", "client_id", "currency", "id", "status")

    def __init__(self, client_id: UUID, currency: Currency) -> None:
        # type guards first (TypeError), then:
        self.id: Final[UUID] = uuid4()
        self.client_id: Final[UUID] = client_id
        self.currency: Final[Currency] = currency
        self.status = AccountStatus.OPEN           # plain attribute until CR 14 (Q5)
        self._balance = Money(Decimal("0"), currency)

    @classmethod
    def open(
        cls,
        client: Client,
        currency: Currency,
        initial_balance: Money,
        *,
        performed_by: UUID,
        clock: Clock = utc_now,
    ) -> tuple[Self, Transaction | None]:
        """Create an account for ``client``; record an opening DEPOSIT if initial_balance > 0.

        Raises:
            TypeError: If client, currency or initial_balance has the wrong type.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """

    @property
    def balance(self) -> Money:
        """Current balance. Changes only through deposit() and withdraw()."""
        return self._balance

    def deposit(
        self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction:
        """Add money and return the DEPOSIT transaction. The account does not store it.

        Raises:
            TypeError: If money is not Money or client is not a Client.
            ValueError: If client does not own this account, or the clock does not return a
                UTC datetime.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is in another currency.
            InvalidAmountError: If money is zero or negative, or the new balance would exceed
                MAX_AMOUNT.
        """

    def withdraw(
        self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction:
        """Take money out and return the WITHDRAWAL transaction.

        Raises: as deposit(), plus
            InsufficientFundsError: If money is larger than the balance. The balance is unchanged.
        """

    @override
    def __repr__(self) -> str: ...

    @override
    def __str__(self) -> str: ...
```

**Behaviour:**

- `__init__` guards: `isinstance(client_id, UUID)` and `isinstance(currency, Currency)`, else
  `TypeError(f"Account client_id must be a UUID, not {type(client_id).__name__}")` /
  `TypeError(f"Account currency must be a Currency, not {type(currency).__name__}")`. `Money`
  would reject a plain `"USD"` too (`Money(Decimal("0"), currency)` is built in `__init__`), but
  its message talks about `Money`, which the caller never mentioned; the guard names the real
  culprit, and it runs before any attribute is set (plan review 1 S3).
- A private module function `_require_client(client: Client) -> None` raises
  `TypeError(f"client must be a Client, not {type(client).__name__}")`. It is shared by `open`
  and the operation checks.
- One private method runs checks 1 to 4 of Q6 for both operations,
  `_check_operation(self, money: Money, client: Client) -> None`:
  - `if not isinstance(money, Money)`: `TypeError(f"Account operations take Money, not {type(money).__name__}")`;
  - `_require_client(client)`;
  - `if client.id != self.client_id`: `ValueError(f"Client {client.id} does not own account {self.id}")`;
  - `if self.status is AccountStatus.CLOSED`: `AccountClosedError(self.id)`;
  - `if money.currency is not self.currency`: `CurrencyMismatchError(self.currency, money.currency)`;
  - `require_positive(money)` (CR 01's guard).
- A second private method builds the record and only then changes state:
  `_record(self, transaction_type: TransactionType, money: Money, new_balance: Money, client: Client, performed_by: UUID, clock: Clock) -> Transaction`.
  It constructs the `Transaction` (calling `clock()` once) **before** assigning
  `self._balance = new_balance`. If the clock returns a bad datetime, `Transaction` raises and
  the balance is untouched. CR 07 can add `transfer_id` / `title` parameters to it, and CR 14 a
  `CLOSING_PAYOUT` operation, without touching the checks.
- `deposit`: `_check_operation`, then `new_balance = self._balance + money` (may raise
  `InvalidAmountError` above `MAX_AMOUNT`, before any change), then `_record(DEPOSIT, ...)`.
- `withdraw`: `_check_operation`, then
  `if money > self._balance: raise InsufficientFundsError(balance=self._balance, requested=money)`,
  then `_record(WITHDRAWAL, money, self._balance - money, ...)`.
- `open`, in this order: (1) `_require_client(client)` (a clear `TypeError` instead of an
  `AttributeError` on `client.id`); (2) `account = cls(client.id, currency)`, whose `__init__`
  guards the currency type with a message naming `Account`; (3)
  `if not isinstance(initial_balance, Money)`: `TypeError`; (4)
  `if initial_balance.currency is not currency`: `CurrencyMismatchError(currency, initial_balance.currency)`;
  (5) `if initial_balance.amount < 0`: `InvalidAmountError(str(initial_balance), "opening balance must not be negative")`;
  (6) if `initial_balance.amount > 0`, `opening = account.deposit(initial_balance, client=client, performed_by=performed_by, clock=clock)`,
  else `opening = None`; return `(account, opening)`. An account built in step 2 and then
  rejected is simply discarded; nothing has been stored anywhere. Steps (1) and (2) are each
  pinned by their own test (step 8), so moving the client guard below `cls(client.id, ...)`
  would fail a test (plan review 1 S4).
- `__repr__`: `f"Account(id={self.id!r}, client_id={self.client_id!r}, currency=Currency.{self.currency.name}, balance={self.balance!r}, status=AccountStatus.{self.status.name})"`
  (enum members are written by hand, as in `Client`, because an enum's own `repr` is
  `<AccountStatus.OPEN: 'OPEN'>`).
- `__str__`: `f"{self.currency} account {self.id}: {self.balance} ({self.status})"`.
- No `transactions` attribute: `__slots__` makes "the account stores no history" structural.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/money.py` | **Modified.** `MAX_AMOUNT` and the bound check in `__post_init__` (Q8); docstring `Raises` updated. |
| `src/banking/exceptions.py` | **Modified.** `InsufficientFundsError(*, balance, requested)` with the neutral message, `AccountClosedError(account_id)`; `Money` added to the `TYPE_CHECKING` import; `from uuid import UUID`. `InvalidAmountError` docstring adds "or above the maximum". |
| `src/banking/transaction.py` | **New.** `Clock`, `SYSTEM_USER_ID`, `utc_now`, `TransactionType`, `Transaction`. |
| `src/banking/account.py` | **New.** `AccountStatus`, `Account` (with `open`, `balance`, `deposit`, `withdraw`, private helpers). |
| `src/banking/__init__.py` | **Modified.** Re-export `Account`, `AccountClosedError`, `AccountStatus`, `InsufficientFundsError`, `Transaction`, `TransactionType`; extend `__all__` alphabetically. |
| `tests/test_money.py` | **Modified.** Bound tests (step 1). Existing tests unchanged. |
| `tests/test_exceptions.py` | **Modified.** Two new classes in the hierarchy parametrization; two message tests. |
| `tests/test_transaction.py` | **New.** See Test plan. |
| `tests/test_account.py` | **New.** See Test plan. |
| `tests/test_package.py` | **Modified.** Import the six new names; extend the exact `__all__` set. |
| `docs/project/architecture.md` | **Modified.** Status line (CR 01 to 03 implemented). **Money** bullet: the `MAX_AMOUNT` bound and why (exact sums). **Account** bullet: details settled here (Q1 to Q7: plain class with `__slots__`, `Final` IDs and currency, `status` plain until CR 14, `open()` returning `(account, opening_tx \| None)`, the owning `Client` passed per operation for the name snapshot, check order). **Transaction** bullet: frozen, slotted, `kw_only`; `signed_amount`; `tzinfo is UTC` check. **Time** bullet: the clock is passed per operation; `Bank` owns it. Exception tree: the `InvalidAmountError` comment adds "above the maximum". |
| `docs/python-guide/04-dev-tools.md` | **Modified** (plan review 1 S5). The mypy example near line 44 (`client.deposit("100")`, `expected "Decimal"`) becomes `def deposit(self, money: Money, ...) -> Transaction: ...` and `account.deposit("100", ...)  # mypy: Argument 1 ... has incompatible type "str"; expected "Money"`. Existing page, no footer change. |
| `docs/python-guide/06-pythonic-practices.md` | **Modified.** §2: replace the "illustrative" `Account` snippet with the real one (link `account.py`), kept short (`__init__` setting `_balance`, the `balance` property, the `deposit` signature returning `Transaction`). §3: replace the `Transaction` example with a trimmed copy of the real one (`StrEnum`, `kw_only=True`, `id` with `default_factory=uuid4`, `amount: Money`, `timestamp` **without** a default) and one sentence on why the timestamp comes from an injected clock instead of `default_factory=datetime.now`; point the "don't use a dataclass for protected state" bullet at the real `Account`. §4: replace `Client.from_dict(...)` with `Account.open(...)` as the real alternative-constructor example (CR 02 follow-up 2). §7: the `InsufficientFundsError` example becomes the real one (keyword-only `Money` arguments, neutral message); the `except` examples call `account.withdraw(money, client=client, performed_by=SYSTEM_USER_ID)`. §9: idioms over `accounts` instead of `clients` (`[a.balance for a in accounts]`, a dict comprehension filtering USD accounts above `Money(Decimal("1000"), Currency.USD)`, `sum((a.balance for a in usd_accounts), start=Money(Decimal("0"), Currency.USD))` with one line on why `sum` needs `start` for non-numbers, `f"{client.name}: {account.balance}"`, `if not transactions:`). §10: one line under timezone-aware datetimes: check `tzinfo is UTC`, not "offset is zero" (the Europe/London example). §13: the docstring example becomes the real `withdraw` docstring (`money: Money`, all `Raises`). |
| `docs/python-guide/07-testing.md` | **Modified.** §3 AAA, §4 fixtures, §5 `pytest.raises`, §6 parametrize: rewrite with `Account` and `Money` (an `account` fixture holding 100.00 USD; the "no side effects" example checks the balance only, since the account has no history). §4 and §10 async examples use the CR 05 API `await bank.create_client("Ann")`, marked "(`Bank` arrives in CR 05)". §7 clock: show the real pattern (a `FIXED_TIME` constant and `clock=lambda: FIXED_TIME`), plus the `before <= tx.timestamp <= after` check for the default clock; the text names `Account.deposit`'s `clock` parameter. Existing page, no footer change. |
| `docs/python-guide/08-async.md` | **Modified.** §2: `bank.deposit(account_id, money, performed_by)`. §5: both `withdraw` examples become account-based (`account_id: UUID`, `money: Money`, `self._lock_for(account_id)`, load the account and its client, `account.withdraw(money, client=client, performed_by=performed_by, clock=self._clock)`), marked "(`Bank.withdraw` arrives in CR 06)"; "`Client.withdraw`" → "`Account.withdraw`". §7: `stream_transactions(account_id: UUID)`. §8: "`Client.deposit()`" → "`Account.deposit()`"; the Protocol example uses `client_id: UUID`. §9 tests: `bank.create_client`, `bank.open_account(client.id, Currency.USD, Money(...))`, `bank.withdraw(account.id, Money(...), SYSTEM_USER_ID)`, final balance via `bank.get_account(account.id)` compared with `Money`; marked "(CR 05/06)". Generic intro examples (`fetch_balance`) stay. |
| `docs/python-guide/09-fastapi.md` | **Modified.** §3: `ClientCreate` has only `name`; `ClientOut` has `id: UUID` and `name` (clients hold no money); the route calls `bank.create_client(body.name)`; path parameter `client_id: UUID`. The "Decimal serialised as a string" bullet becomes a note that money is sent as a string (`"100.50"`, see architecture), with account schemas in CR 10. §7 tests: assert `response.json()["name"] == "Ann"` (the ID is random), and the 422 example posts an empty name. Mark the examples "(illustrative until CR 09)". |

## Implementation steps

Each step: write the named tests, watch them fail, implement, run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` at least after steps 3, 6 and 9. Read the test-writing notes
below before step 1.

1. **Money upper bound (Q8).** Tests in `tests/test_money.py`:
   `test_money_at_maximum_amount_is_accepted` (parametrized `"999999999999999.99"`,
   `"-999999999999999.99"`), `test_money_above_maximum_amount_raises_invalid_amount`
   (parametrized `"1000000000000000.00"`, `"-1000000000000000"`, `"1E+1000000"`;
   `match=re.escape("exceeds the maximum of 999999999999999.99")`),
   `test_add_result_above_maximum_raises_invalid_amount` (`999999999999999.99 + 0.01`). Implement
   in `money.py` (and the `InvalidAmountError` docstring). Confirm every existing CR 01 test still
   passes.
2. **Exceptions.** Extend `test_banking_errors_derive_from_banking_error` with
   `InsufficientFundsError` and `AccountClosedError` (with ids); add
   `test_insufficient_funds_error_message_names_requested_amount_and_balance` (built with
   `InsufficientFundsError(balance=..., requested=...)`; asserts the full message
   `"Insufficient funds: requested 100.01 USD, balance is 100.00 USD"` and both attributes) and
   `test_account_closed_error_message_names_account_id`. Implement.
3. **`TransactionType`, clock, `Transaction`.** Tests in `tests/test_transaction.py`:
   `test_transaction_type_has_exactly_five_types`, `test_utc_now_returns_timezone_aware_utc_time`
   (asserts `tzinfo is UTC`), `test_transaction_gets_uuid4_id_by_default`,
   `test_transaction_transfer_id_and_title_default_to_none`, `test_transaction_is_frozen`,
   `test_transaction_naive_timestamp_raises_value_error`,
   `test_transaction_non_utc_timestamp_raises_value_error` (parametrized over
   `timezone(timedelta(hours=1))` and `timezone(timedelta(0), "GMT")`, ids `plus-one-hour` /
   `gmt-zero-offset`; standard library only, no tzdata needed, so it is portable),
   `test_transaction_utc_equivalent_timestamps_are_accepted` (parametrized over
   `datetime(2026, 1, 15, 9, 30, tzinfo=timezone(timedelta(0)))` and
   `datetime.fromisoformat("2026-01-15T09:30:00+00:00")`, ids `zero-offset-timezone` /
   `fromisoformat`; both produce the `UTC` singleton, which is what CR 16 will read back),
   `test_signed_amount_is_positive_for_credits_and_negative_for_debits` (parametrized over all
   five types), `test_repr_shows_field_names_and_values`,
   `test_str_shows_time_type_amount_balance_and_client_name`, `test_str_appends_title_when_present`.
   Create `transaction.py`.
4. **`AccountStatus` and construction.** Tests in `tests/test_account.py`:
   `test_account_status_has_exactly_open_and_closed`, `test_new_account_has_uuid4_id_client_id_and_currency`,
   `test_new_account_is_open_with_zero_balance`, `test_two_accounts_get_different_ids`,
   `test_client_can_have_several_accounts_in_same_currency`, `test_balance_cannot_be_assigned_directly`,
   `test_account_non_uuid_client_id_raises_type_error`, `test_account_non_currency_raises_type_error`
   (includes the plain string `"USD"`; `match=re.escape("Account currency must be a Currency")`).
   Create `account.py` with `__init__` and `balance`.
5. **Deposit, happy path.** `test_deposit_increases_balance`,
   `test_deposit_returns_deposit_transaction` (checks every field: `account_id`, `client_id`,
   `client_name`, `type`, `amount`, `timestamp == FIXED_TIME`, `balance_after`, `performed_by`,
   `transfer_id is None`, `title is None`), `test_deposit_without_clock_uses_current_utc_time`,
   `test_transaction_keeps_client_name_after_rename`. Implement `deposit` and `_record`.
6. **Withdraw.** `test_withdraw_reduces_balance`, `test_withdraw_returns_withdrawal_transaction`,
   `test_withdraw_entire_balance_leaves_zero`, `test_withdraw_more_than_balance_raises_insufficient_funds`
   (one cent over; `match=re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD")`),
   `test_failed_withdrawal_leaves_balance_unchanged`. Implement `withdraw`.
7. **Shared validation** (each parametrized over `[Account.deposit, Account.withdraw]`, ids
   `deposit` / `withdraw`): `test_operation_non_positive_amount_raises_invalid_amount` (stacked
   with amounts `0`, `-0.01`), `test_operation_in_other_currency_raises_currency_mismatch`,
   `test_operation_on_closed_account_raises_account_closed` (also asserts the balance is
   unchanged), `test_rejected_operation_leaves_balance_unchanged` (zero amount, EUR money),
   `test_operation_non_money_raises_type_error` (`Decimal("10")`, `"10"`, `10.5`),
   `test_operation_with_non_client_raises_type_error`,
   `test_operation_with_other_clients_object_raises_value_error`,
   `test_operation_with_naive_clock_raises_value_error_and_keeps_balance`; plus
   `test_deposit_beyond_maximum_balance_raises_invalid_amount_and_keeps_balance`. Implement
   `_require_client` and `_check_operation`.
8. **Opening.** `test_open_with_positive_initial_balance_records_opening_deposit` (returns an
   open account with that balance and a `DEPOSIT` whose `amount` and `balance_after` equal it),
   `test_open_with_zero_initial_balance_records_no_transaction`,
   `test_open_with_negative_initial_balance_raises_invalid_amount`
   (`match=re.escape("opening balance must not be negative")`),
   `test_open_with_initial_balance_in_other_currency_raises_currency_mismatch`,
   `test_open_with_non_money_initial_balance_raises_type_error`,
   `test_open_with_non_client_raises_type_error` (plan review 1 S4):

   ```python
   @pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
   def test_open_with_non_client_raises_type_error(value: object) -> None:
       with pytest.raises(TypeError, match=re.escape("client must be a Client")):
           Account.open(value, Currency.USD, ZERO_USD, performed_by=SYSTEM_USER_ID)  # type: ignore[arg-type]  # runtime guard
   ```

   and `test_open_with_plain_string_currency_raises_type_error` (`"USD"` through `open`;
   `match=re.escape("Account currency must be a Currency")`). Implement `open`.
9. **Invariant, `repr`/`str`, public API.** `test_balance_equals_sum_of_transactions` (open with
   100.00, deposit 50.00, withdraw 30.00, withdraw 120.00 to reach 0; the sum of `signed_amount`
   equals `account.balance`), `test_repr_shows_id_client_currency_balance_and_status`,
   `test_str_shows_currency_id_balance_and_status`; then extend
   `test_public_names_are_importable_from_package` and update `__init__.py`.
10. **Docs.** `architecture.md`, then guide pages 04, 06, 07, 08, 09 as in Changes by file. Keep
    every snippet consistent with the real signatures. Examples about `Bank` stay labelled with
    the CR that adds it. Final run: `pytest --cov=banking`, `ruff check .`,
    `ruff format --check .`, `mypy`.

**Test-writing notes for the developer (lessons from CR 01 and CR 02 reviews):**

- **mypy strict checks `tests/`.** Wrong-type tests annotate the parameter as `value: object` and
  use a **narrow** ignore with a reason, never a bare one:
  `Account(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard against untyped callers`;
  `account.balance = ...  # type: ignore[misc]  # read-only property`;
  `tx.amount = ...  # type: ignore[misc]  # frozen dataclass`. `warn_unused_ignores` (strict)
  fails on a wrong or stale code, so mypy checks the ignores for you (plan review 1 N7: both
  read-only cases are `[misc]` because mypy has no dedicated code for them).
- **Parametrizing over methods:** annotate as `operation: Callable[..., Transaction]` and call
  `operation(account, money, client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)`.
  No ignore is needed for valid calls.
- **`match=` is a regex:** wrap literal text in `re.escape(...)` (CR 01 code review 1 N4), and
  make it specific (CR 02 plan review 1 S3).
- **Fixed time:** a module constant `FIXED_TIME = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)` and a
  module function `def fixed_clock() -> datetime: return FIXED_TIME` in `tests/test_account.py`.
  Assert `tx.timestamp == FIXED_TIME`; never assert against `datetime.now()`. For the default
  clock use `before <= tx.timestamp <= after` and `tx.timestamp.tzinfo is UTC`.
- **Fixtures, local to `tests/test_account.py`:** `client` (`Client("Ann Smith")`) and `account`
  (an account of that client holding 100.00 USD, built with `Account.open(...)[0]`); a module
  constant `ZERO_USD = Money(Decimal("0"), Currency.USD)`. No `conftest.py` yet, because nothing
  is shared across files (07 §4). `tests/test_transaction.py` builds `Transaction(...)` with
  keyword arguments in a small local fixture.
- **Closed accounts in tests:** `account.status = AccountStatus.CLOSED` (Q5).
- **The invariant test** may narrow the opening transaction with `assert opening is not None`
  before building the list; that is type narrowing for mypy, not test logic.
- **Use literals from the CR** in assertions (`"100.00 USD"`, `"999999999999999.99"`), not
  `MAX_AMOUNT`, so a changed constant makes a test fail.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `Account` has a `uuid4` ID, `client_id`, `currency`, `AccountStatus` (`OPEN`, `CLOSED`) and a read-only `balance` `@property` (`Money`), no setter | `test_account_status_has_exactly_open_and_closed`, `test_new_account_has_uuid4_id_client_id_and_currency`, `test_new_account_is_open_with_zero_balance`, `test_two_accounts_get_different_ids`, `test_client_can_have_several_accounts_in_same_currency`, `test_balance_cannot_be_assigned_directly`, `test_account_non_uuid_client_id_raises_type_error`, `test_account_non_currency_raises_type_error` (all `tests/test_account.py`) |
| `deposit()` / `withdraw()` change the balance and return a `Transaction`; no stored history | `test_deposit_increases_balance`, `test_deposit_returns_deposit_transaction`, `test_withdraw_reduces_balance`, `test_withdraw_returns_withdrawal_transaction`, `test_withdraw_entire_balance_leaves_zero`; "no history" is structural (`__slots__` has no history attribute), and `test_balance_equals_sum_of_transactions` collects the returned transactions in the test |
| Zero/negative or over-2-decimal amounts raise `InvalidAmountError`; another currency raises `CurrencyMismatchError` | `test_operation_non_positive_amount_raises_invalid_amount`, `test_operation_in_other_currency_raises_currency_mismatch`, `test_rejected_operation_leaves_balance_unchanged`, `test_operation_non_money_raises_type_error`; over-2-decimal amounts can't become `Money`: existing `test_money_more_than_two_decimals_raises_invalid_amount` and `test_parse_more_than_two_decimals_raises_invalid_amount` in `tests/test_money.py` |
| Withdrawing more than the balance raises `InsufficientFundsError`; balance unchanged | `test_withdraw_more_than_balance_raises_insufficient_funds`, `test_failed_withdrawal_leaves_balance_unchanged`, `test_insufficient_funds_error_message_names_requested_amount_and_balance` (`tests/test_exceptions.py`) |
| Operations on a `CLOSED` account raise `AccountClosedError` | `test_operation_on_closed_account_raises_account_closed`, `test_account_closed_error_message_names_account_id` (`tests/test_exceptions.py`) |
| `Transaction` is a frozen dataclass with all listed fields | `test_transaction_is_frozen`, `test_transaction_gets_uuid4_id_by_default`, `test_transaction_transfer_id_and_title_default_to_none`, `test_deposit_returns_deposit_transaction` (every field), `test_transaction_keeps_client_name_after_rename` (snapshot), `test_transaction_naive_timestamp_raises_value_error`, `test_transaction_non_utc_timestamp_raises_value_error` (incl. zero-offset GMT), `test_transaction_utc_equivalent_timestamps_are_accepted` |
| `TransactionType` has the five members | `test_transaction_type_has_exactly_five_types`, `test_signed_amount_is_positive_for_credits_and_negative_for_debits` |
| Opening: > 0 gives an opening `DEPOSIT`, 0 gives none, negative raises `InvalidAmountError` | `test_open_with_positive_initial_balance_records_opening_deposit`, `test_open_with_zero_initial_balance_records_no_transaction`, `test_open_with_negative_initial_balance_raises_invalid_amount`, `test_open_with_initial_balance_in_other_currency_raises_currency_mismatch`, `test_open_with_non_money_initial_balance_raises_type_error`, `test_open_with_non_client_raises_type_error`, `test_open_with_plain_string_currency_raises_type_error` |
| Timestamp from an injectable clock; tests use a fixed time | `test_deposit_returns_deposit_transaction` (`timestamp == FIXED_TIME`), `test_deposit_without_clock_uses_current_utc_time`, `test_utc_now_returns_timezone_aware_utc_time`, `test_operation_with_naive_clock_raises_value_error_and_keeps_balance` |
| `__repr__` and `__str__` on `Account` and `Transaction` | `test_repr_shows_id_client_currency_balance_and_status`, `test_str_shows_currency_id_balance_and_status` (`tests/test_account.py`); `test_repr_shows_field_names_and_values`, `test_str_shows_time_type_amount_balance_and_client_name`, `test_str_appends_title_when_present` (`tests/test_transaction.py`) |
| (Notes) Invariant: balance == sum of the account's transactions | `test_balance_equals_sum_of_transactions` |
| (Q2) Only the owning client can be passed | `test_operation_with_non_client_raises_type_error`, `test_operation_with_other_clients_object_raises_value_error`, `test_open_with_non_client_raises_type_error` |
| (Q8) Money upper bound; no silent rounding | `test_money_at_maximum_amount_is_accepted`, `test_money_above_maximum_amount_raises_invalid_amount`, `test_add_result_above_maximum_raises_invalid_amount` (`tests/test_money.py`), `test_deposit_beyond_maximum_balance_raises_invalid_amount_and_keeps_balance` |
| (Q12) Public names re-exported | `test_public_names_are_importable_from_package` (`tests/test_package.py`) |

## Standards that apply

- [06 §2 `@property`](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  read-only `balance`, domain verbs instead of a setter, plain `status` until it has rules.
- [06 §3 Data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  `Transaction` is a frozen, slotted value record; `Account` is a plain class (behaviour with
  protected state, an entity).
- [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  `@classmethod open` as an alternative constructor; `utc_now` is a module function, not a
  `Clock` class.
- [06 §5](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  the clock is a plain `Callable`, not an interface with one implementation.
- [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): new errors under
  `BankingError` with messages true for every operation that raises them; `TypeError` /
  `ValueError` for programming errors; `Raises:` docstrings.
- [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing): `type Clock = ...`
  (PEP 695), `Final`, `Self`, `@override`, `StrEnum`.
- [06 §10 Traps](../../../python-guide/06-pythonic-practices.md#10-common-traps): money as
  `Decimal` (exact `copy_abs` / `copy_negate`); timezone-aware datetimes; no internal mutable
  state handed out (`Money` is immutable).
- [07 §5 to §7](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises): exact
  `match=`, no side effects after failures, parametrize with ids, a passed-in clock instead of
  patching time.
- [07 §8](../../../python-guide/07-testing.md): test the behaviour you promise (where a guard
  runs), not just line coverage.
- [08 §8](../../../python-guide/08-async.md#8-designing-with-async-where-it-goes): domain objects
  stay synchronous.

## Reasoning: why this approach

**`Account` is an entity, `Transaction` a value record.** As with `Client` vs `Money` (CR 02):
an account keeps its identity while its balance changes, so it is a plain class with `__slots__`
and identity equality. A transaction never changes once written; a frozen dataclass gives it
immutability, value equality and a hash for free. In Java terms: `Account` is a class with
private state and methods, `Transaction` is a `record`.

**The balance is read-only, and the only writer creates a record.** `balance` is a `@property`
over `_balance` with no setter. The only code that assigns `_balance` (after `__init__`) is
`_record()`, which first builds the `Transaction`. So "every balance change produces a
transaction" is not a convention but the shape of the code, and that is what keeps the invariant
`balance == sum of transactions` true. The requirement "Client balances should be managed using
properties" is met here, since clients hold money through their accounts. Returning
`self._balance` directly is safe because `Money` is immutable, so no defensive copy is needed.

**Build first, assign last.** Every check, and building the `Transaction` (including calling the
clock), happens before `self._balance` changes. Any exception therefore leaves the account
exactly as it was, with no rollback code. The tests prove it for each failure path. This is the
in-memory version of what the Unit of Work does for storage in CR 04. It is a *per-account*
guarantee; see Risks for what it means for two-account transfers (CR 07).

**The clock is a function, passed per operation (Q1).** Java would define a `Clock` interface (or
use `java.time.Clock`) and inject an implementation. In Python a function *is* an object, so the
dependency is just `Callable[[], datetime]`, named with a `type Clock = ...` alias (PEP 695;
enabled by default since mypy 1.12, see the [mypy changelog](https://mypy.readthedocs.io/en/latest/changelog.html);
we require mypy ≥ 1.13). Tests pass `fixed_clock`; production passes `utc_now`. No mocking, no
patching of `datetime` (07 §7). Passing it per call rather than storing it on the account keeps
`Account` pure data plus rules: CR 04's repositories copy accounts and CR 16 rebuilds them from
SQLite, and neither should have to know about a stored function. The `Bank` (CR 05) owns one
clock and passes it to every call, which matches the architecture's "Bank: ... clock".

**The owning `Client` is passed in (Q2).** The transaction must snapshot the client's *current*
name, but `Account` refers to its client only by ID (clients and accounts are stored separately
from CR 04 on, and referencing another aggregate by ID is what keeps them independently
storable). So the caller supplies the client. Passing the `Client` object rather than a
`client_name: str` lets the account verify ownership (`client.id == self.client_id`); with a bare
string, a bug in `Bank` could write someone else's name into the permanent ledger. A wrong client
is a programming error, so it raises `ValueError`, not a domain error.

**`open()` returns a tuple (Q3).** Opening with money must produce a transaction, but `__init__`
can't return one, and storing it on the account (`account.opening_transaction`) would be the
history the CR forbids. A `@classmethod` alternative constructor (06 §4) returns
`(account, opening)`, which callers unpack: `account, opening = Account.open(...)`. Java would
need a result class for this; Python's tuple unpacking makes it a one-liner. Because `id`,
`client_id` and `currency` are `Final`, they must be set in `__init__` (CR 02 plan review 1 S2),
so `open` calls `cls(...)` and then `deposit`; it never assigns those attributes itself. The
opening rule (negative rejected, zero records nothing) lives in the domain, not in `Bank`, so
CR 05 only stores what `open` returns.

**Runtime type guards at the entry points.** Type hints are not checked at runtime, and amounts
and currencies will come from outside (JSON in CR 09/10, a REPL). Each public entry point that
takes such input checks it (CR 01 code review 2 N1): `Account.__init__` (currency, client ID),
`deposit`/`withdraw` (money, client), `open` (client, initial balance). The guards are about
**clear messages**, not about catching something that would otherwise slip through: `Money`
would reject a plain `"USD"` as well, but with an error about `Money`, which the caller of
`Account(...)` never mentioned; the guard names the real culprit and runs before any attribute
is set. (Revision 1 claimed the error would otherwise be "cannot combine USD with USD"; plan
review 1 S3 showed that `Money.__post_init__` already stops it first, so the claim is gone.)
Values that only our own code produces (`performed_by`, the `Transaction` fields) get no guard;
mypy covers them. Each guard has its own test, because coverage measures lines, not promises: the
`_require_client` line in `open` is also executed by the deposit tests, so only a dedicated test
notices if it moves below `cls(client.id, ...)` (plan review 1 S4).

**`Transaction` validates only its timestamp, and checks the zone, not the offset (Q9).** The
timestamp is the one field that comes from injected code. Revision 1 checked
`utcoffset() != timedelta(0)`; plan review 1 S2 showed that this tests the *offset*, which for a
real zone depends on the date: `ZoneInfo("Europe/London")` has offset 0 in January and +1 in July.
A misconfigured clock such as `lambda: datetime.now(ZoneInfo("Europe/London"))` would pass every
test written in winter and start raising on the last Sunday of March, and `__str__` would print
`UTC` for a London time. A rule whose result depends on the calendar is exactly the bug a fixed
test clock cannot catch. So the check is `timestamp.tzinfo is not UTC`, which is what the CR asks
for ("timezone-aware UTC") and is independent of the date. It also rejects naive datetimes
(`tzinfo is None`) in the same comparison.

Why an **identity** check (`is`) is safe here, when the guide usually warns against `is` for
values: `datetime.UTC` is the same object as `datetime.timezone.utc`, and CPython hands out that
one singleton whenever a zero-offset `timezone` has no name: `timezone(timedelta(0))`,
`datetime.now(UTC)`, `datetime.fromisoformat("...+00:00")` and `"...Z"` (what CR 16 will read
back from SQLite), and `copy.deepcopy` / `pickle` of such a datetime (CR 04 copies) all yield it.
Objects that are *not* that singleton, such as `ZoneInfo("UTC")` or
`timezone(timedelta(0), "GMT")`, are rejected; a caller with one converts first with
`.astimezone(UTC)`, which sets `tzinfo` to exactly the object passed. The test parametrizes over
`timezone(timedelta(hours=1))` and the zero-offset `timezone(timedelta(0), "GMT")` (standard
library only, so it runs without tzdata on any platform), plus a positive test for the
UTC-equivalent inputs above, so the singleton assumption is itself pinned by a test.

Naive datetimes are a classic trap (06 §10): comparing a naive and an aware datetime raises
`TypeError`, which would surface far away, in a statement's date filter (CR 08).

**`signed_amount` instead of signs in the test (Q11).** The CR asks for an invariant test, and the
sign of each type is a domain rule, so it belongs in the domain, next to `TransactionType`. The
test then has no `if`, and CR 08's totals in/out reuse the property. `sum(..., start=Money(...))`
works because `Money` defines `__add__`; `sum` needs `start` because its default start is the
integer 0, and `0 + Money` raises `TypeError`. The negation uses `Decimal.copy_negate()`, which is
exact, like `copy_abs()` in the bound check (plan review 1 N1).

**The Money bound belongs in `Money` (Q8).** The silent-rounding risk comes from `Decimal`'s
default context of 28 significant digits: `Decimal("1E+30") + Decimal("0.01")` rounds the cent
away without any error. There are three ways to close it: trap `Inexact` in a local decimal
context inside every operator, bound the values, or bound only account balances. A bound on
`Money` is the simplest complete one: if both operands are below 10^15 with at most 2 decimals,
their exact sum has at most 18 digits, so no `+` or `-` can ever round, and a result above the
bound fails when the result `Money` is built. It also rejects absurd input such as `1E+1000000`
(a million-character `str`). 999,999,999,999,999.99 is far beyond any realistic balance in USD,
EUR or PLN, and leaves room for bank-wide totals (CR 08). It is a small, backwards-compatible
change to CR 01 (no existing test uses an amount of 10^15 or more).

**Error messages and arguments (Q13).** `InsufficientFundsError` says "requested", not
"cannot withdraw", because CR 07's transfers raise it too and from CR 10 its text is the
`detail` of a 409 response; one wording that is true for every debit avoids changing the message
and its tests again in CR 07 (plan review 1 S1). Its two `Money` arguments are keyword-only for
the same reason `Transaction` is `kw_only`: two parameters of the same type are easy to swap and
mypy would not notice (plan review 1 N4).

**Check order (Q6).** Programming errors first (they mean the caller is broken), then the account
state (a closed account rejects everything, which is what the CR says), then the amount, and the
balance comparison last, because it needs a valid amount in the right currency. The HTTP layer
(CR 09/10) validates input shape before the domain runs anyway, so the order matters little in
practice; it is documented, not tested.

**Proportionality.** No `close()` (CR 14), no transfer methods (CR 07), no history on `Account`
(CR 04), no rehydration path (CR 16), no `conftest.py` (nothing shared yet). The private
`_record` helper is the seam CR 07 and CR 14 extend.

**Guide pages move to the real classes now.** The python-guide teaches with this repo's code.
After this CR `Account` exists, so the guide can stop inventing one: the examples are copied from
(or trimmed down from) the real signatures. Examples about `Bank` remain illustrative but use the
signatures fixed in the CR 05 and 06 requests (`create_client`, `open_account`,
`deposit(account_id, money, performed_by)`), and say which CR adds them. Page 04 is included
because its mypy example still calls `client.deposit("100")` (plan review 1 S5).

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Clock stored on the account (`Account(client_id, currency, clock=...)`) | Shorter calls | An entity carrying a function; copies (CR 04) and rebuilt rows (CR 16) need it too; two accounts in one transfer could have different clocks | Q1: the `Bank` owns the clock and passes it |
| Pass `timestamp: datetime` instead of a clock | Simplest; one timestamp shared by both legs of a transfer | Not what the CR asks for (the learning goal is passing a function); every caller must remember to read the time | CR 07 can pass one fixed clock (`clock=lambda: now`) to both legs |
| `clock` without a default (required) | `Bank` can never forget it | Noisy in tests and the REPL; guide 07 §7 recommends a default | CR 05/06 tests with a fixed clock would catch a forgotten clock |
| `Clock` as a `Protocol` with `now()` | Familiar to Java developers | An interface with one method and one implementation (06 §5) | A `Callable` is the Python idiom |
| `client_name: str` parameter instead of the `Client` | Fewer imports; simpler | Can't verify ownership; a wrong name goes into the permanent ledger silently | Q2 |
| `Account` holds a reference to its `Client` | No extra parameter | Couples two separately stored objects; copies and SQLite rebuilds would need the client loaded too | Reference by ID, as the architecture says |
| Opening balance in `__init__`, with the opening transaction stored on the account | One call | Stores history on the account (the CR forbids it) | `open()` returns `(account, opening)` |
| `Bank` applies the opening rule (create, then deposit) | `Account` stays smaller | A domain rule (negative rejected, zero records nothing) leaks into the service | The domain rule stays in the domain |
| `Account` as a dataclass | Generated `__init__`/`__repr__` | Generated `__eq__` is wrong for an entity; a private `_balance` with a public property is awkward in a dataclass (CR 02 reasoning) | Plain class with `__slots__` |
| Drop the `Account` currency guard and let `Money` raise | One guard fewer | The `TypeError` names `Money`, which the caller never used | Keep the guard for the clearer message (S3) |
| `Transaction` as a `NamedTuple` | Immutable, light | Tuple semantics (indexable, iterable, equal to a plain tuple); no `__post_init__` | Frozen dataclass |
| Positional fields on `Transaction` | Shorter construction | 11 fields, several of the same type (`UUID`, `Money`); swapping two is a silent bug | `kw_only=True` |
| Hand-written `Transaction.__repr__` | Eval-able enum (`TransactionType.DEPOSIT`) | 11 fields to keep in sync by hand | The generated `repr` is unambiguous, and generating it is the point of a dataclass |
| Timestamp check `utcoffset() == timedelta(0)` (revision 1) | Accepts every zero-offset zone, including `ZoneInfo("UTC")` | Result depends on the date for real zones (Europe/London passes in winter only); `__str__` would print `UTC` for a GMT/London time | `tzinfo is UTC` (S2); callers with another UTC object convert with `.astimezone(UTC)` |
| Timestamp check `tzinfo in (UTC, ZoneInfo("UTC"))` | Also accepts the IANA UTC zone | Imports `zoneinfo` (needs tzdata on some platforms) for a case no code in this repo produces | YAGNI; add it if a real adapter ever produces `ZoneInfo("UTC")` |
| Signed `amount` on `Transaction` (negative for debits) | No `signed_amount` property | Every reader must remember the sign convention; statements show debits as positive anyway | Positive `amount` + `signed_amount` |
| Unary `-` in `signed_amount` | Shorter | Arithmetic, so it rounds to the context precision in principle; inconsistent with `copy_abs()` | `copy_negate()` (N1) |
| `InsufficientFundsError(balance, requested)` positional, "cannot withdraw" wording (revision 1) | Shorter call | Two `Money` arguments easy to swap; wording wrong for CR 07 transfers | Keyword-only, neutral wording (S1, N4) |
| `account.close()` now | Tests wouldn't set `status` directly | The closing rule (balance must be 0, payout) is CR 14's | Q5 |
| Trap `decimal.Inexact` in the `Money` operators | No arbitrary maximum | A local context in every operation; still accepts `1E+1000000`; harder to explain | Q8 |
| Maximum balance only on `Account` | Leaves `Money` unchanged | Other sums (statement totals, CR 08) could still round | Q8 |
| Defer the bound to CR 09 | Smaller CR | `Account` is the first code that sums repeatedly; the risk is live from now on | Q8 |

## Risks

- **Changing CR 01's `Money`.** The bound adds a new rejection. Mitigation: all CR 01 tests must
  still pass unchanged (step 1), and the boundary is pinned by tests on both sides.
- **Verbose calls.** Every operation needs `client=`, `performed_by=` and (in `Bank`) `clock=`.
  Accepted: all three are real inputs to the ledger record, and only `Bank` calls these methods
  in production. CR 06 must load the client for each operation (one extra in-memory read).
- **`Bank` forgets to pass its clock.** The default `utc_now` would be used silently. CR 05/06
  tests that assert `timestamp == FIXED_TIME` would fail; their plans should name this.
- **Strict UTC identity check.** A future adapter that produces a different UTC object
  (`ZoneInfo("UTC")`, or a third-party tzinfo class) will be rejected with a clear `ValueError`.
  That is the intended failure mode (loud, at the boundary); the fix is `.astimezone(UTC)` in the
  adapter. CR 16's plan should normalise timestamps read from SQLite this way.
- **`status` is writable by anyone until CR 14**, as with `Client.status`. Only tests write it.
- **Names `id`, `type` and `open` shadow builtins.** Only as attributes (`tx.type`) or as a class
  attribute (`Account.open`, like `dict.fromkeys`), which is safe; the CR names them. Inside
  methods, `type(...)` and `open(...)` still mean the builtins, because method bodies don't see
  class-body names. ruff's `A` (builtins) rules are not enabled.
- **mypy codes for deliberate wrong-type tests.** `[arg-type]` and `[misc]` (read-only property,
  frozen dataclass field) are expected; if mypy reports a different code, use that one. A wrong
  code fails `warn_unused_ignores`, so nothing slips through.
- **Guide drift.** Five guide pages change; examples about `Bank` remain illustrative until CR 05,
  06 and 09. Each is labelled with its CR, so those CRs can find and update them.
- **Transfers will want one timestamp for both legs** (CR 07). Passing one fixed clock function to
  both calls solves it without changing `Account`; noted for CR 07's plan.

### Notes for later CRs (from plan review 1; not acted on here)

- **CR 04 / CR 07: a transfer's two legs are two separate mutations** (N2). "Build first, assign
  last" is per account: the sender's debit succeeds and mutates the sender *before* the receiver
  leg runs. If the receiver leg then fails (closed receiver, or a balance pushed over
  `MAX_AMOUNT`), the in-memory sender has already changed. This is safe only if CR 04's
  repositories hand out copies that the Unit of Work discards on error, or if CR 07 validates
  both legs before mutating either. CR 07 also needs both clients loaded: the `TRANSFER_IN` row
  snapshots the *receiver's* name, and the ownership check needs the receiver's `Client`.
- **CR 16: no way yet to rebuild an `Account` from stored data** (N3). `Account.__init__` always
  mints a new `uuid4()` and a zero balance, and `id` is `Final`. CR 04 can copy accounts
  (`copy.copy` works on the slotted class), but CR 16 will need a rehydration path (for example a
  private `_restore` classmethod, or `id` as an optional keyword parameter), the same open
  question as for `Client`. Not added now (YAGNI), and it must not become a public way to set a
  balance, which would bypass the invariant.
- **CR 05: who is `performed_by` in `open_account`?** (N5). CR 05's signature is
  `open_account(client_id, currency, initial_balance)` with no `performed_by`, while
  `Account.open` requires it. `Bank` passes `SYSTEM_USER_ID` until CR 11 supplies the admin's ID.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, including the CR 01/02 follow-ups (Money upper bound, guide examples, `Client.from_dict`). |
| 2 | [reviews/plan-review-1.md](reviews/plan-review-1.md) (approved with changes) | **S1:** `InsufficientFundsError` message is now operation-neutral (`Insufficient funds: requested X, balance is Y`); Q13, Design and step 6 `match=` updated. **S2:** timestamp check is `tzinfo is UTC` instead of a zero-offset check; `test_transaction_non_utc_timestamp_raises_value_error` parametrized over `+01:00` and a zero-offset `GMT` zone; new `test_transaction_utc_equivalent_timestamps_are_accepted`; Q9, docstring, Reasoning and test notes rewritten; offset check moved to Alternatives. **S3:** corrected the reason for the `Account` currency guard (clearer message, not a "USD with USD" trap). **S4:** added `test_open_with_non_client_raises_type_error` and `test_open_with_plain_string_currency_raises_type_error`. **S5:** added `docs/python-guide/04-dev-tools.md`, the `InvalidAmountError` docstring and the `architecture.md` exception-tree comment to Changes by file and step 10. **N1:** `signed_amount` uses `copy_negate()`. **N4:** `InsufficientFundsError` takes keyword-only `balance` / `requested`. **N2, N3, N5:** recorded under Risks, "Notes for later CRs". N6 folded into the builtins-shadowing risk; N7 cited in the test notes. Status back to Draft. |
