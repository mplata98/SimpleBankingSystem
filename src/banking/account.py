"""Account: a client's money in one currency, and the statuses an account can have."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, Self, override
from uuid import UUID, uuid4

from banking.client import Client, ClientStatus
from banking.exceptions import (
    AccountClosedError,
    AccountNotEmptyError,
    ClientClosedError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidTransferTitleError,
    SameAccountTransferError,
)
from banking.money import Currency, Money, require_positive
from banking.transaction import (
    CLOSING_PAYOUT_TITLE,
    MAX_TITLE_LENGTH,
    Clock,
    Transaction,
    TransactionType,
    utc_now,
)


class AccountStatus(StrEnum):
    """Lifecycle status of an account: OPEN until close(), then CLOSED for good."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"


class Account:
    """A client's account in one currency.

    The balance changes only through deposit/withdraw/transfer_to/pay_out; the status only
    through close(). ``id`` is None for a new account (a fresh UUID is drawn); storage passes
    the stored one.

    Raises (on construction):
        TypeError: If client_id is not a UUID, currency is not a Currency, or id is neither a
            UUID nor None.
    """

    # No history attribute: storing transactions is the ledger's job (CR 04), and __slots__
    # makes that structural (`account.transactions = []` raises AttributeError).
    __slots__ = ("_balance", "_status", "client_id", "currency", "id")

    def __init__(self, client_id: UUID, currency: Currency, *, id: UUID | None = None) -> None:
        # Type hints are not enforced at runtime, so guard untyped callers (JSON, REPL).
        # Money would reject a plain "USD" too, but its message would name Money, not Account.
        if not isinstance(client_id, UUID):
            raise TypeError(f"Account client_id must be a UUID, not {type(client_id).__name__}")
        if not isinstance(currency, Currency):
            raise TypeError(f"Account currency must be a Currency, not {type(currency).__name__}")
        if id is not None and not isinstance(id, UUID):
            raise TypeError(f"Account id must be a UUID or None, not {type(id).__name__}")
        self.id: Final[UUID] = uuid4() if id is None else id
        # The client is referenced by ID, not held: clients and accounts are stored separately.
        self.client_id: Final[UUID] = client_id
        self.currency: Final[Currency] = currency
        self._status = AccountStatus.OPEN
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
            ClientClosedError: If the client is closed.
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
        # Types first, then the client's state, then the amount (as in _check_operation). `is
        # not ACTIVE` rather than `is CLOSED`, like Client: a status added later is rejected too.
        if client.status is not ClientStatus.ACTIVE:
            raise ClientClosedError(client.id)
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

    @classmethod
    def restore(
        cls,
        *,
        id: UUID,
        client_id: UUID,
        currency: Currency,
        balance: Money,
        status: AccountStatus,
    ) -> Self:
        """Rebuild a stored account exactly, without replaying its ledger (storage adapters only).

        It runs __init__, so the construction checks still apply, then sets the balance and
        status from inside the class. A row is input like any other, so a state no Account
        method can reach is refused.

        Raises:
            TypeError: If id, client_id, currency, balance or status has the wrong type.
            ValueError: If balance is in another currency or negative, or a CLOSED account
                holds money.
        """
        if not isinstance(id, UUID):
            raise TypeError(f"Account id must be a UUID, not {type(id).__name__}")
        account = cls(client_id, currency, id=id)
        if not isinstance(balance, Money):
            raise TypeError(f"Account balance must be Money, not {type(balance).__name__}")
        if not isinstance(status, AccountStatus):
            raise TypeError(f"Account status must be an AccountStatus, not {type(status).__name__}")
        if balance.currency is not currency:
            raise ValueError(f"Account balance must be in {currency}, not {balance.currency}")
        if balance.amount < 0:
            raise ValueError(f"Account balance must not be negative, got {balance}")
        if status is AccountStatus.CLOSED and balance.amount != 0:
            raise ValueError(f"A CLOSED account must hold no money, got {balance}")
        account._balance = balance
        account._status = status
        return account

    @property
    def status(self) -> AccountStatus:
        """OPEN, or CLOSED after close(). Changes only through close()."""
        return self._status

    @property
    def balance(self) -> Money:
        """Current balance. Changes only through deposit(), withdraw(), transfer_to(), pay_out()."""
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

    def transfer_to(
        self,
        receiver: "Account",
        money: Money,
        *,
        client: Client,
        receiver_client: Client,
        performed_by: UUID,
        title: str | None = None,
        clock: Clock = utc_now,
    ) -> tuple[Transaction, Transaction]:
        """Move money from this account to ``receiver``; return ``(outgoing, incoming)``.

        Double entry: a TRANSFER_OUT on this account and a TRANSFER_IN on the receiver, with one
        shared transfer_id, timestamp and title. Neither account stores them (the ledger does).
        ``client`` owns this account, ``receiver_client`` owns the receiver; their current names
        are recorded. Either both balances change or neither does.

        Raises:
            TypeError: If receiver is not an Account, money is not Money, a client is not a
                Client, or title is neither a str nor None.
            ValueError: If a client does not own its account, or the clock does not return a
                UTC datetime.
            SameAccountTransferError: If receiver is this account.
            InvalidTransferTitleError: If title is empty after stripping or longer than
                MAX_TITLE_LENGTH (140) characters.
            AccountClosedError: If either account is closed.
            CurrencyMismatchError: If money is not in both accounts' currency.
            InvalidAmountError: If money is zero or negative, or the receiver's balance would
                exceed MAX_AMOUNT.
            InsufficientFundsError: If money is larger than this account's balance.
        """
        if not isinstance(receiver, Account):
            raise TypeError(f"Transfers need an Account receiver, not {type(receiver).__name__}")
        if receiver.id == self.id:
            # Public method: one account passed twice would add and subtract on one balance.
            raise SameAccountTransferError(self.id)
        checked_title = _validated_title(title)
        self._check_operation(money, client)
        receiver._check_operation(money, receiver_client)
        if money > self._balance:
            raise InsufficientFundsError(balance=self._balance, requested=money)
        sender_after = self._balance - money
        receiver_after = receiver._balance + money  # Money raises above MAX_AMOUNT
        timestamp = clock()  # one moment for both entries
        transfer_id = uuid4()
        outgoing = self._entry(
            transaction_type=TransactionType.TRANSFER_OUT,
            money=money,
            balance_after=sender_after,
            client=client,
            performed_by=performed_by,
            timestamp=timestamp,
            transfer_id=transfer_id,
            title=checked_title,
        )
        incoming = receiver._entry(
            transaction_type=TransactionType.TRANSFER_IN,
            money=money,
            balance_after=receiver_after,
            client=receiver_client,
            performed_by=performed_by,
            timestamp=timestamp,
            transfer_id=transfer_id,
            title=checked_title,
        )
        # Every check passed and both entries exist: nothing can fail any more.
        self._balance = sender_after
        receiver._balance = receiver_after
        return outgoing, incoming

    def close(self) -> None:
        """Close the account. Only an empty account can be closed; a closed one stays closed.

        The history stays in the ledger. A closed account rejects every operation.

        Raises:
            AccountClosedError: If the account is already closed.
            AccountNotEmptyError: If the balance is not zero.
        """
        if self._status is AccountStatus.CLOSED:
            raise AccountClosedError(self.id)
        if self._balance.amount != 0:  # Decimal compares by value: 0.00 == 0
            raise AccountNotEmptyError(self.id, self._balance)
        self._status = AccountStatus.CLOSED

    def pay_out(self, *, client: Client, performed_by: UUID, clock: Clock = utc_now) -> Transaction:
        """Pay the whole balance out of the bank; return the CLOSING_PAYOUT. Not stored here.

        Used when a client is closed: the money leaves the bank ("paid out externally"; there is
        no real payment integration) and the balance becomes zero, so the account can then be
        closed. ``client`` and ``clock`` work as in deposit().

        Raises:
            TypeError: If client is not a Client.
            ValueError: If client does not own this account, or the clock does not return a
                UTC datetime.
            AccountClosedError: If the account is closed.
            InvalidAmountError: If the balance is zero: there is nothing to pay out.
        """
        # The balance is the amount, so the usual checks apply unchanged. A zero balance fails
        # require_positive, which is right: a payout of nothing is not a payout.
        self._check_operation(self._balance, client)
        return self._record(
            TransactionType.CLOSING_PAYOUT,
            self._balance,
            Money(Decimal("0"), self.currency),
            client,
            performed_by,
            clock,
            title=CLOSING_PAYOUT_TITLE,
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
        *,
        title: str | None = None,
    ) -> Transaction:
        """Build the transaction, then change the balance (deposit, withdraw and pay_out).

        The writers of ``_balance`` are this method and ``transfer_to``. Building first means
        any failure (for example a clock that returns a non-UTC time) leaves the account exactly
        as it was, with nothing to roll back.
        """
        transaction = self._entry(
            transaction_type=transaction_type,
            money=money,
            balance_after=new_balance,
            client=client,
            performed_by=performed_by,
            timestamp=clock(),
            title=title,
        )
        self._balance = new_balance
        return transaction

    def _entry(
        self,
        *,
        transaction_type: TransactionType,
        money: Money,
        balance_after: Money,
        client: Client,
        performed_by: UUID,
        timestamp: datetime,
        transfer_id: UUID | None = None,
        title: str | None = None,
    ) -> Transaction:
        """Build a ledger entry for this account. Changes nothing.

        Keyword-only: money and balance_after are both Money, so a positional swap would
        type-check and record the balance as the amount.
        """
        return Transaction(
            account_id=self.id,
            client_id=client.id,
            client_name=client.name,
            type=transaction_type,
            amount=money,
            timestamp=timestamp,
            balance_after=balance_after,
            performed_by=performed_by,
            transfer_id=transfer_id,
            title=title,
        )


def _require_client(client: Client) -> None:
    """Raise TypeError if ``client`` is not a Client (guards untyped callers)."""
    if not isinstance(client, Client):
        raise TypeError(f"client must be a Client, not {type(client).__name__}")


def _validated_title(title: str | None) -> str | None:
    """Return the title stripped of surrounding whitespace (None stays None), or raise.

    Raises:
        TypeError: If title is neither a str nor None.
        InvalidTransferTitleError: If title is empty after stripping or longer than
            MAX_TITLE_LENGTH (140) characters.
    """
    if title is None:
        return None
    if not isinstance(title, str):
        raise TypeError(f"Transfer title must be a str or None, not {type(title).__name__}")
    stripped = title.strip()
    if not stripped:
        raise InvalidTransferTitleError("must not be empty; pass None for no title")
    if len(stripped) > MAX_TITLE_LENGTH:
        raise InvalidTransferTitleError(f"must be at most {MAX_TITLE_LENGTH} characters")
    return stripped
