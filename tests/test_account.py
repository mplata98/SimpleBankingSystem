"""Tests for banking.account: AccountStatus and Account."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from banking.account import Account, AccountStatus
from banking.client import Client
from banking.exceptions import (
    AccountClosedError,
    BankingError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
)
from banking.money import Currency, Money
from banking.transaction import SYSTEM_USER_ID, Transaction, TransactionType

FIXED_TIME = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
ZERO_USD = Money(Decimal("0"), Currency.USD)


def fixed_clock() -> datetime:
    """A clock that always returns FIXED_TIME, so tests never depend on the real time."""
    return FIXED_TIME


def usd(amount: str) -> Money:
    """Build a USD Money, to keep tests short."""
    return Money(Decimal(amount), Currency.USD)


@pytest.fixture
def client() -> Client:
    return Client("Ann Smith")


@pytest.fixture
def account(client: Client) -> Account:
    """An open USD account of ``client`` holding 100.00 USD."""
    return Account.open(
        client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )[0]


# ---------- AccountStatus ----------


def test_account_status_has_exactly_open_and_closed() -> None:
    assert [status.value for status in AccountStatus] == ["OPEN", "CLOSED"]


# ---------- Construction ----------


def test_new_account_has_uuid4_id_client_id_and_currency(client: Client) -> None:
    account = Account(client.id, Currency.EUR)

    assert isinstance(account.id, UUID)
    assert account.id.version == 4
    assert account.client_id == client.id
    assert account.currency is Currency.EUR


def test_new_account_is_open_with_zero_balance(client: Client) -> None:
    account = Account(client.id, Currency.USD)

    assert account.status is AccountStatus.OPEN
    assert account.balance == ZERO_USD


def test_two_accounts_get_different_ids(client: Client) -> None:
    first = Account(client.id, Currency.USD)
    second = Account(client.id, Currency.USD)

    assert first.id != second.id


def test_client_can_have_several_accounts_in_same_currency(client: Client) -> None:
    first = Account(client.id, Currency.USD)
    second = Account(client.id, Currency.USD)

    assert first.client_id == second.client_id == client.id
    assert first.currency is second.currency is Currency.USD


def test_balance_cannot_be_assigned_directly(client: Client) -> None:
    account = Account(client.id, Currency.USD)

    with pytest.raises(AttributeError):
        account.balance = usd("1000.00")  # type: ignore[misc]  # read-only property


@pytest.mark.parametrize(
    "value", [None, "not-a-uuid", str(uuid4())], ids=["none", "str", "uuid_as_str"]
)
def test_account_non_uuid_client_id_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("Account client_id must be a UUID")):
        Account(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard against untyped callers


@pytest.mark.parametrize("value", [None, "USD"], ids=["none", "plain_string"])
def test_account_non_currency_raises_type_error(client: Client, value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("Account currency must be a Currency")):
        Account(client.id, value)  # type: ignore[arg-type]  # runtime guard: StrEnum == str


# ---------- Deposit ----------


def test_deposit_increases_balance(account: Account, client: Client) -> None:
    account.deposit(usd("50.25"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    assert account.balance == usd("150.25")


def test_deposit_returns_deposit_transaction(account: Account, client: Client) -> None:
    performer = uuid4()

    transaction = account.deposit(
        usd("50.00"), client=client, performed_by=performer, clock=fixed_clock
    )

    assert transaction.account_id == account.id
    assert transaction.client_id == client.id
    assert transaction.client_name == "Ann Smith"
    assert transaction.type is TransactionType.DEPOSIT
    assert transaction.amount == usd("50.00")
    assert transaction.timestamp == FIXED_TIME
    assert transaction.balance_after == usd("150.00")
    assert transaction.performed_by == performer
    assert transaction.transfer_id is None
    assert transaction.title is None


def test_deposit_without_clock_uses_current_utc_time(account: Account, client: Client) -> None:
    before = datetime.now(UTC)

    transaction = account.deposit(usd("1.00"), client=client, performed_by=SYSTEM_USER_ID)

    after = datetime.now(UTC)
    assert before <= transaction.timestamp <= after
    assert transaction.timestamp.tzinfo is UTC


def test_transaction_keeps_client_name_after_rename(account: Account, client: Client) -> None:
    transaction = account.deposit(
        usd("1.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )

    client.rename("Ann Jones")

    assert transaction.client_name == "Ann Smith"


# ---------- Withdraw ----------


def test_withdraw_reduces_balance(account: Account, client: Client) -> None:
    account.withdraw(usd("30.25"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    assert account.balance == usd("69.75")


def test_withdraw_returns_withdrawal_transaction(account: Account, client: Client) -> None:
    performer = uuid4()

    transaction = account.withdraw(
        usd("30.00"), client=client, performed_by=performer, clock=fixed_clock
    )

    assert transaction.account_id == account.id
    assert transaction.client_id == client.id
    assert transaction.client_name == "Ann Smith"
    assert transaction.type is TransactionType.WITHDRAWAL
    assert transaction.amount == usd("30.00")
    assert transaction.timestamp == FIXED_TIME
    assert transaction.balance_after == usd("70.00")
    assert transaction.performed_by == performer


def test_withdraw_entire_balance_leaves_zero(account: Account, client: Client) -> None:
    account.withdraw(usd("100.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    assert account.balance == ZERO_USD


def test_withdraw_more_than_balance_raises_insufficient_funds(
    account: Account, client: Client
) -> None:
    with pytest.raises(
        InsufficientFundsError,
        match=re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD"),
    ):
        account.withdraw(
            usd("100.01"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        )


def test_failed_withdrawal_leaves_balance_unchanged(account: Account, client: Client) -> None:
    with pytest.raises(InsufficientFundsError):
        account.withdraw(
            usd("500.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        )

    assert account.balance == usd("100.00")


# ---------- Validation shared by deposit and withdraw ----------

# Unbound methods: operation(account, money, ...) is the same as account.deposit(money, ...).
OPERATIONS = pytest.mark.parametrize(
    "operation", [Account.deposit, Account.withdraw], ids=["deposit", "withdraw"]
)


@OPERATIONS
@pytest.mark.parametrize("amount", ["0", "-0.01"], ids=["zero", "negative"])
def test_operation_non_positive_amount_raises_invalid_amount(
    account: Account, client: Client, operation: Callable[..., Transaction], amount: str
) -> None:
    with pytest.raises(InvalidAmountError, match=re.escape("must be positive")):
        operation(
            account, usd(amount), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        )


@OPERATIONS
def test_operation_in_other_currency_raises_currency_mismatch(
    account: Account, client: Client, operation: Callable[..., Transaction]
) -> None:
    euros = Money(Decimal("10.00"), Currency.EUR)

    with pytest.raises(CurrencyMismatchError, match=re.escape("cannot combine USD with EUR")):
        operation(account, euros, client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)


@OPERATIONS
def test_operation_on_closed_account_raises_account_closed(
    account: Account, client: Client, operation: Callable[..., Transaction]
) -> None:
    account.status = AccountStatus.CLOSED

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {account.id} is closed")):
        operation(
            account, usd("10.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        )

    assert account.balance == usd("100.00")


@OPERATIONS
@pytest.mark.parametrize(
    "money",
    [ZERO_USD, Money(Decimal("10.00"), Currency.EUR)],
    ids=["zero_amount", "other_currency"],
)
def test_rejected_operation_leaves_balance_unchanged(
    account: Account, client: Client, operation: Callable[..., Transaction], money: Money
) -> None:
    with pytest.raises(BankingError):
        operation(account, money, client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    assert account.balance == usd("100.00")


@OPERATIONS
@pytest.mark.parametrize("value", [Decimal("10"), "10", 10.5], ids=["decimal", "str", "float"])
def test_operation_non_money_raises_type_error(
    account: Account, client: Client, operation: Callable[..., Transaction], value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("Account operations take Money")):
        operation(account, value, client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)


@OPERATIONS
@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
def test_operation_with_non_client_raises_type_error(
    account: Account, operation: Callable[..., Transaction], value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("client must be a Client")):
        operation(
            account, usd("10.00"), client=value, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        )


@OPERATIONS
def test_operation_with_other_clients_object_raises_value_error(
    account: Account, operation: Callable[..., Transaction]
) -> None:
    other_client = Client("Bob Jones")

    with pytest.raises(ValueError, match=re.escape(f"does not own account {account.id}")):
        operation(
            account,
            usd("10.00"),
            client=other_client,
            performed_by=SYSTEM_USER_ID,
            clock=fixed_clock,
        )


@OPERATIONS
def test_operation_with_naive_clock_raises_value_error_and_keeps_balance(
    account: Account, client: Client, operation: Callable[..., Transaction]
) -> None:
    def naive_clock() -> datetime:
        return datetime(2026, 1, 15, 9, 30)  # no tzinfo: a misconfigured clock

    with pytest.raises(ValueError, match=re.escape("must be timezone-aware UTC")):
        operation(
            account, usd("10.00"), client=client, performed_by=SYSTEM_USER_ID, clock=naive_clock
        )

    assert account.balance == usd("100.00")


def test_deposit_beyond_maximum_balance_raises_invalid_amount_and_keeps_balance(
    account: Account, client: Client
) -> None:
    with pytest.raises(
        InvalidAmountError, match=re.escape("exceeds the maximum of 999999999999999.99")
    ):
        account.deposit(
            usd("999999999999999.99"),
            client=client,
            performed_by=SYSTEM_USER_ID,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")


# ---------- Opening ----------


def test_open_with_positive_initial_balance_records_opening_deposit(client: Client) -> None:
    account, opening = Account.open(
        client, Currency.USD, usd("250.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )

    assert account.client_id == client.id
    assert account.status is AccountStatus.OPEN
    assert account.balance == usd("250.00")
    assert opening is not None
    assert opening.type is TransactionType.DEPOSIT
    assert opening.account_id == account.id
    assert opening.amount == usd("250.00")
    assert opening.balance_after == usd("250.00")
    assert opening.timestamp == FIXED_TIME


def test_open_with_zero_initial_balance_records_no_transaction(client: Client) -> None:
    account, opening = Account.open(
        client, Currency.USD, ZERO_USD, performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )

    assert account.balance == ZERO_USD
    assert opening is None


def test_open_with_negative_initial_balance_raises_invalid_amount(client: Client) -> None:
    with pytest.raises(InvalidAmountError, match=re.escape("opening balance must not be negative")):
        Account.open(client, Currency.USD, usd("-0.01"), performed_by=SYSTEM_USER_ID)


def test_open_with_initial_balance_in_other_currency_raises_currency_mismatch(
    client: Client,
) -> None:
    euros = Money(Decimal("10.00"), Currency.EUR)

    with pytest.raises(CurrencyMismatchError, match=re.escape("cannot combine USD with EUR")):
        Account.open(client, Currency.USD, euros, performed_by=SYSTEM_USER_ID)


@pytest.mark.parametrize("value", [Decimal("10"), "10", None], ids=["decimal", "str", "none"])
def test_open_with_non_money_initial_balance_raises_type_error(
    client: Client, value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("initial_balance must be Money")):
        Account.open(client, Currency.USD, value, performed_by=SYSTEM_USER_ID)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
def test_open_with_non_client_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("client must be a Client")):
        Account.open(value, Currency.USD, ZERO_USD, performed_by=SYSTEM_USER_ID)  # type: ignore[arg-type]  # runtime guard


def test_open_with_plain_string_currency_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("Account currency must be a Currency")):
        Account.open(client, "USD", ZERO_USD, performed_by=SYSTEM_USER_ID)  # type: ignore[arg-type]  # runtime guard


# ---------- Invariant: balance == sum of transactions ----------


def test_balance_equals_sum_of_transactions(client: Client) -> None:
    account, opening = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    assert opening is not None  # narrows the type for mypy
    transactions = [
        opening,
        account.deposit(
            usd("50.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        ),
        account.withdraw(
            usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        ),
        account.withdraw(
            usd("120.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
        ),
    ]

    # sum() starts from the int 0 by default, and 0 + Money is a TypeError: hence start=.
    total = sum((t.signed_amount for t in transactions), start=ZERO_USD)

    assert total == account.balance == ZERO_USD


# ---------- repr and str ----------


def test_repr_shows_id_client_currency_balance_and_status(account: Account) -> None:
    assert repr(account) == (
        f"Account(id={account.id!r}, client_id={account.client_id!r}, currency=Currency.USD, "
        "balance=Money(Decimal('100.00'), Currency.USD), status=AccountStatus.OPEN)"
    )


def test_str_shows_currency_id_balance_and_status(account: Account) -> None:
    assert str(account) == f"USD account {account.id}: 100.00 USD (OPEN)"
