"""Account: a client's money in one currency, and the statuses an account can have."""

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

    # No history attribute: storing transactions is the ledger's job (CR 04), and __slots__
    # makes that structural (`account.transactions = []` raises AttributeError).
    __slots__ = ("_balance", "client_id", "currency", "id", "status")

    def __init__(self, client_id: UUID, currency: Currency) -> None:
        # Type hints are not enforced at runtime, so guard untyped callers (JSON, REPL).
        # Money would reject a plain "USD" too, but its message would name Money, not Account.
        if not isinstance(client_id, UUID):
            raise TypeError(f"Account client_id must be a UUID, not {type(client_id).__name__}")
        if not isinstance(currency, Currency):
            raise TypeError(f"Account currency must be a Currency, not {type(currency).__name__}")
        self.id: Final[UUID] = uuid4()
        # The client is referenced by ID, not held: clients and accounts are stored separately.
        self.client_id: Final[UUID] = client_id
        self.currency: Final[Currency] = currency
        # A plain attribute, like Client.status: no rules govern it until CR 14 adds close().
        self.status = AccountStatus.OPEN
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

        An alternative constructor: ``__init__`` cannot return the opening transaction, and the
        account must not store it (that is the ledger's job), so both are returned. Usage:
        ``account, opening = Account.open(...)``; ``opening`` is None for a zero balance.

        Raises:
            TypeError: If client, currency or initial_balance has the wrong type.
            ValueError: If the clock does not return a UTC datetime.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """
        # Check the client first: a clear TypeError instead of an AttributeError on client.id.
        _require_client(client)
        # __init__ guards the currency type, with a message that names Account.
        account = cls(client.id, currency)
        if not isinstance(initial_balance, Money):
            raise TypeError(
                f"Account initial_balance must be Money, not {type(initial_balance).__name__}"
            )
        if initial_balance.currency is not currency:
            raise CurrencyMismatchError(currency, initial_balance.currency)
        if initial_balance.amount < 0:
            raise InvalidAmountError(str(initial_balance), "opening balance must not be negative")
        # A rejected account above is simply discarded: nothing has been stored anywhere.
        opening = None
        if initial_balance.amount > 0:
            opening = account.deposit(
                initial_balance, client=client, performed_by=performed_by, clock=clock
            )
        return account, opening

    @property
    def balance(self) -> Money:
        """Current balance. Changes only through deposit() and withdraw()."""
        # Money is immutable, so handing out the stored object needs no defensive copy.
        return self._balance

    def deposit(
        self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction:
        """Add money and return the DEPOSIT transaction. The account does not store it.

        ``client`` must be the owner of this account; its current name is recorded in the
        transaction. ``clock`` supplies the timestamp (the Bank passes its own; tests pass a
        fixed-time function).

        Raises:
            TypeError: If money is not Money or client is not a Client.
            ValueError: If client does not own this account, or the clock does not return a
                UTC datetime.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is in another currency.
            InvalidAmountError: If money is zero or negative, or the new balance would exceed
                MAX_AMOUNT.
        """
        self._check_operation(money, client)
        # Money raises InvalidAmountError above MAX_AMOUNT, before anything has changed.
        new_balance = self._balance + money
        return self._record(
            TransactionType.DEPOSIT, money, new_balance, client, performed_by, clock
        )

    def withdraw(
        self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction:
        """Take money out and return the WITHDRAWAL transaction. The account does not store it.

        The balance may reach exactly zero, never below. ``client`` and ``clock`` work as in
        ``deposit()``.

        Raises:
            TypeError: If money is not Money or client is not a Client.
            ValueError: If client does not own this account, or the clock does not return a
                UTC datetime.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is in another currency.
            InvalidAmountError: If money is zero or negative.
            InsufficientFundsError: If money is larger than the balance. The balance is unchanged.
        """
        self._check_operation(money, client)
        if money > self._balance:
            raise InsufficientFundsError(balance=self._balance, requested=money)
        return self._record(
            TransactionType.WITHDRAWAL, money, self._balance - money, client, performed_by, clock
        )

    @override
    def __repr__(self) -> str:
        # Enum members are written by hand: an enum's own repr is <AccountStatus.OPEN: 'OPEN'>.
        return (
            f"Account(id={self.id!r}, client_id={self.client_id!r}, "
            f"currency=Currency.{self.currency.name}, balance={self.balance!r}, "
            f"status=AccountStatus.{self.status.name})"
        )

    @override
    def __str__(self) -> str:
        return f"{self.currency} account {self.id}: {self.balance} ({self.status})"

    # __eq__ and __hash__ are inherited from object: an account is an entity, equal only to
    # itself, like Client.

    def _check_operation(self, money: Money, client: Client) -> None:
        """Run the checks shared by every operation, in a fixed order.

        Programming errors first (wrong types, wrong client), then the account state (a closed
        account rejects everything), then the amount.
        """
        if not isinstance(money, Money):
            raise TypeError(f"Account operations take Money, not {type(money).__name__}")
        _require_client(client)
        if client.id != self.client_id:
            # A bug in the caller, not bad user input, so a ValueError rather than a domain error.
            raise ValueError(f"Client {client.id} does not own account {self.id}")
        if self.status is AccountStatus.CLOSED:
            raise AccountClosedError(self.id)
        if money.currency is not self.currency:
            raise CurrencyMismatchError(self.currency, money.currency)
        require_positive(money)

    def _record(
        self,
        transaction_type: TransactionType,
        money: Money,
        new_balance: Money,
        client: Client,
        performed_by: UUID,
        clock: Clock,
    ) -> Transaction:
        """Build the transaction, then change the balance: the only writer of ``_balance``.

        Building first means any failure (for example a clock that returns a non-UTC time)
        leaves the account exactly as it was, with nothing to roll back.
        """
        transaction = Transaction(
            account_id=self.id,
            client_id=client.id,
            client_name=client.name,
            type=transaction_type,
            amount=money,
            timestamp=clock(),
            balance_after=new_balance,
            performed_by=performed_by,
        )
        self._balance = new_balance
        return transaction


def _require_client(client: Client) -> None:
    """Raise TypeError if ``client`` is not a Client (guards untyped callers)."""
    if not isinstance(client, Client):
        raise TypeError(f"client must be a Client, not {type(client).__name__}")
