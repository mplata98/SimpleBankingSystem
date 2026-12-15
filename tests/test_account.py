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
    AccountNotEmptyError,
    BankingError,
    ClientClosedError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidTransferTitleError,
    SameAccountTransferError,
)
from banking.money import MAX_AMOUNT, Currency, Money
from banking.transaction import (
    CLOSING_PAYOUT_TITLE,
    MAX_TITLE_LENGTH,
    Clock,
    Transaction,
    TransactionType,
)
from helpers import FIXED_TIME, TEST_USER_ID, fixed_clock, usd

ZERO_USD = Money(Decimal("0"), Currency.USD)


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
    account.deposit(usd("50.25"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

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

    transaction = account.deposit(usd("1.00"), client=client, performed_by=TEST_USER_ID)

    after = datetime.now(UTC)
    assert before <= transaction.timestamp <= after
    assert transaction.timestamp.tzinfo is UTC


def test_transaction_keeps_client_name_after_rename(account: Account, client: Client) -> None:
    transaction = account.deposit(
        usd("1.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )

    client.rename("Ann Jones")

    assert transaction.client_name == "Ann Smith"


# ---------- Withdraw ----------


def test_withdraw_reduces_balance(account: Account, client: Client) -> None:
    account.withdraw(usd("30.25"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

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
    account.withdraw(usd("100.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert account.balance == ZERO_USD


def test_withdraw_more_than_balance_raises_insufficient_funds(
    account: Account, client: Client
) -> None:
    with pytest.raises(
        InsufficientFundsError,
        match=re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD"),
    ):
        account.withdraw(usd("100.01"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


def test_failed_withdrawal_leaves_balance_unchanged(account: Account, client: Client) -> None:
    with pytest.raises(InsufficientFundsError):
        account.withdraw(usd("500.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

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
        operation(account, usd(amount), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


@OPERATIONS
def test_operation_in_other_currency_raises_currency_mismatch(
    account: Account, client: Client, operation: Callable[..., Transaction]
) -> None:
    euros = Money(Decimal("10.00"), Currency.EUR)

    with pytest.raises(CurrencyMismatchError, match=re.escape("cannot combine USD with EUR")):
        operation(account, euros, client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


@OPERATIONS
def test_operation_on_closed_account_raises_account_closed(
    client: Client, operation: Callable[..., Transaction]
) -> None:
    closed = Account(client.id, Currency.USD)
    closed.close()  # only an empty account can be closed

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {closed.id} is closed")):
        operation(closed, usd("10.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert closed.balance == ZERO_USD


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
        operation(account, money, client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert account.balance == usd("100.00")


@OPERATIONS
@pytest.mark.parametrize("value", [Decimal("10"), "10", 10.5], ids=["decimal", "str", "float"])
def test_operation_non_money_raises_type_error(
    account: Account, client: Client, operation: Callable[..., Transaction], value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("Account operations take Money")):
        operation(account, value, client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


@OPERATIONS
@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
def test_operation_with_non_client_raises_type_error(
    account: Account, operation: Callable[..., Transaction], value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("client must be a Client")):
        operation(account, usd("10.00"), client=value, performed_by=TEST_USER_ID, clock=fixed_clock)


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
            performed_by=TEST_USER_ID,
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
            account, usd("10.00"), client=client, performed_by=TEST_USER_ID, clock=naive_clock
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
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")


# ---------- Opening ----------


def test_open_with_positive_initial_balance_records_opening_deposit(client: Client) -> None:
    account, opening = Account.open(
        client, Currency.USD, usd("250.00"), performed_by=TEST_USER_ID, clock=fixed_clock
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
        client, Currency.USD, ZERO_USD, performed_by=TEST_USER_ID, clock=fixed_clock
    )

    assert account.balance == ZERO_USD
    assert opening is None


def test_open_with_negative_initial_balance_raises_invalid_amount(client: Client) -> None:
    with pytest.raises(InvalidAmountError, match=re.escape("opening balance must not be negative")):
        Account.open(client, Currency.USD, usd("-0.01"), performed_by=TEST_USER_ID)


def test_open_with_initial_balance_in_other_currency_raises_currency_mismatch(
    client: Client,
) -> None:
    euros = Money(Decimal("10.00"), Currency.EUR)

    with pytest.raises(CurrencyMismatchError, match=re.escape("cannot combine USD with EUR")):
        Account.open(client, Currency.USD, euros, performed_by=TEST_USER_ID)


@pytest.mark.parametrize("value", [Decimal("10"), "10", None], ids=["decimal", "str", "none"])
def test_open_with_non_money_initial_balance_raises_type_error(
    client: Client, value: object
) -> None:
    with pytest.raises(TypeError, match=re.escape("initial_balance must be Money")):
        Account.open(client, Currency.USD, value, performed_by=TEST_USER_ID)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
def test_open_with_non_client_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("client must be a Client")):
        Account.open(value, Currency.USD, ZERO_USD, performed_by=TEST_USER_ID)  # type: ignore[arg-type]  # runtime guard


def test_open_with_plain_string_currency_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("Account currency must be a Currency")):
        Account.open(client, "USD", ZERO_USD, performed_by=TEST_USER_ID)  # type: ignore[arg-type]  # runtime guard


def test_open_account_for_closed_client_raises_client_closed(client: Client) -> None:
    client.close()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {client.id} is closed")):
        Account.open(client, Currency.USD, ZERO_USD, performed_by=TEST_USER_ID)


def test_open_account_for_anonymised_client_raises_client_closed(client: Client) -> None:
    client.close()
    client.anonymise()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {client.id} is closed")):
        Account.open(client, Currency.USD, ZERO_USD, performed_by=TEST_USER_ID)


def test_open_account_for_closed_client_checks_the_status_before_the_amount(
    client: Client,
) -> None:
    client.close()

    # Types first, then state, then amounts: a closed client is reported, not the amount.
    with pytest.raises(ClientClosedError):
        Account.open(client, Currency.USD, usd("-1.00"), performed_by=TEST_USER_ID)


# ---------- Close ----------


def test_close_empty_account_marks_it_closed(client: Client) -> None:
    account = Account(client.id, Currency.USD)

    account.close()

    assert account.status is AccountStatus.CLOSED


def test_close_account_emptied_by_a_withdrawal_marks_it_closed(
    account: Account, client: Client
) -> None:
    account.withdraw(usd("100.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    account.close()  # 0.00 after arithmetic: Decimal compares by value, not by exponent

    assert account.status is AccountStatus.CLOSED


def test_close_account_with_money_raises_account_not_empty_and_stays_open(
    account: Account,
) -> None:
    with pytest.raises(
        AccountNotEmptyError,
        match=re.escape(
            f"Account {account.id} still holds 100.00 USD; only an empty account can be closed"
        ),
    ):
        account.close()

    assert account.status is AccountStatus.OPEN
    assert account.balance == usd("100.00")


def test_close_closed_account_raises_account_closed(client: Client) -> None:
    account = Account(client.id, Currency.USD)
    account.close()

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {account.id} is closed")):
        account.close()


def test_account_status_is_read_only(client: Client) -> None:
    account = Account(client.id, Currency.USD)

    with pytest.raises(AttributeError):
        account.status = AccountStatus.CLOSED  # type: ignore[misc]  # read-only on purpose: the test proves it

    assert account.status is AccountStatus.OPEN


# ---------- Pay out (closing a client) ----------


def test_pay_out_records_closing_payout_of_the_whole_balance(
    account: Account, client: Client
) -> None:
    payout = account.pay_out(client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert payout.type is TransactionType.CLOSING_PAYOUT
    assert payout.account_id == account.id
    assert payout.client_id == client.id
    assert payout.client_name == "Ann Smith"
    assert payout.amount == usd("100.00")
    assert payout.balance_after == usd("0.00")
    assert payout.title == CLOSING_PAYOUT_TITLE == "Paid out externally"
    assert payout.performed_by == TEST_USER_ID
    assert payout.timestamp == FIXED_TIME
    assert payout.transfer_id is None


def test_pay_out_empties_the_balance(account: Account, client: Client) -> None:
    account.pay_out(client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert account.balance == ZERO_USD
    assert account.status is AccountStatus.OPEN  # paying out doesn't close: close() does


def test_pay_out_entry_is_a_debit(account: Account, client: Client) -> None:
    payout = account.pay_out(client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert payout.is_credit is False
    assert payout.signed_amount == usd("-100.00")


def test_pay_out_of_zero_balance_raises_invalid_amount(client: Client) -> None:
    account = Account(client.id, Currency.USD)

    with pytest.raises(InvalidAmountError, match=re.escape("must be positive")):
        account.pay_out(client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


def test_pay_out_of_closed_account_raises_account_closed(client: Client) -> None:
    account = Account(client.id, Currency.USD)
    account.close()

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {account.id} is closed")):
        account.pay_out(client=client, performed_by=TEST_USER_ID, clock=fixed_clock)


def test_pay_out_for_another_client_raises_value_error(account: Account) -> None:
    stranger = Client("Ben Jones")

    with pytest.raises(ValueError, match=re.escape(f"does not own account {account.id}")):
        account.pay_out(client=stranger, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert account.balance == usd("100.00")


def test_pay_out_with_non_client_raises_type_error(account: Account) -> None:
    with pytest.raises(TypeError, match=re.escape("client must be a Client")):
        account.pay_out(client="Ann Smith", performed_by=TEST_USER_ID)  # type: ignore[arg-type]  # runtime guard


def test_pay_out_with_non_utc_clock_raises_and_keeps_balance(
    account: Account, client: Client
) -> None:
    with pytest.raises(ValueError, match=re.escape("must be timezone-aware UTC")):
        account.pay_out(
            client=client, performed_by=TEST_USER_ID, clock=lambda: datetime(2026, 1, 15, 9, 30)
        )

    assert account.balance == usd("100.00")


# ---------- Invariant: balance == sum of transactions ----------


def test_balance_equals_sum_of_transactions(client: Client) -> None:
    account, opening = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    assert opening is not None  # narrows the type for mypy
    transactions = [
        opening,
        account.deposit(usd("50.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock),
        account.withdraw(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock),
        account.withdraw(
            usd("120.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
        ),
    ]

    # sum() starts from the int 0 by default, and 0 + Money is a TypeError: hence start=.
    total = sum((t.signed_amount for t in transactions), start=ZERO_USD)

    assert total == account.balance == ZERO_USD


# ---------- Given ID and restore (CR 16: rebuilding a stored account) ----------

ACCOUNT_ID = UUID("55555555-5555-4555-8555-555555555555")


def test_account_with_given_id_keeps_it(client: Client) -> None:
    account = Account(client.id, Currency.USD, id=ACCOUNT_ID)

    assert account.id == ACCOUNT_ID


def test_account_with_non_uuid_id_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("Account id must be a UUID or None, not str")):
        Account(client.id, Currency.USD, id=str(ACCOUNT_ID))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("balance", "status"),
    [
        (usd("100.00"), AccountStatus.OPEN),
        (usd("0.00"), AccountStatus.CLOSED),
    ],
    ids=["open-with-money", "closed-and-empty"],
)
def test_account_restore_keeps_balance_and_status(
    client: Client, balance: Money, status: AccountStatus
) -> None:
    restored = Account.restore(
        id=ACCOUNT_ID, client_id=client.id, currency=Currency.USD, balance=balance, status=status
    )

    assert restored.id == ACCOUNT_ID
    assert restored.client_id == client.id
    assert restored.currency is Currency.USD
    assert restored.balance == balance
    assert restored.balance.amount.as_tuple() == balance.amount.as_tuple()  # the exponent too
    assert restored.status is status


@pytest.mark.parametrize(
    ("balance", "status", "message"),
    [
        (
            Money(Decimal("10.00"), Currency.EUR),
            AccountStatus.OPEN,
            "Account balance must be in USD, not EUR",
        ),
        (usd("-0.01"), AccountStatus.OPEN, "Account balance must not be negative"),
        (usd("0.01"), AccountStatus.CLOSED, "A CLOSED account must hold no money"),
    ],
    ids=["other-currency", "negative", "closed-with-money"],
)
def test_account_restore_rejects_impossible_state(
    client: Client, balance: Money, status: AccountStatus, message: str
) -> None:
    # A stored row is input like any other: no Account method can reach these states.
    with pytest.raises(ValueError, match=re.escape(message)):
        Account.restore(
            id=ACCOUNT_ID,
            client_id=client.id,
            currency=Currency.USD,
            balance=balance,
            status=status,
        )


@pytest.mark.parametrize(
    ("account_id", "balance", "status", "message"),
    [
        (str(ACCOUNT_ID), usd("1.00"), AccountStatus.OPEN, "Account id must be a UUID, not str"),
        (ACCOUNT_ID, "1.00", AccountStatus.OPEN, "Account balance must be Money, not str"),
        (ACCOUNT_ID, usd("1.00"), "OPEN", "Account status must be an AccountStatus, not str"),
    ],
    ids=["str-id", "str-balance", "str-status"],
)
def test_account_restore_with_wrong_types_raises_type_error(
    client: Client, account_id: object, balance: object, status: object, message: str
) -> None:
    with pytest.raises(TypeError, match=re.escape(message)):
        Account.restore(
            id=account_id,  # type: ignore[arg-type]  # runtime guard
            client_id=client.id,
            currency=Currency.USD,
            balance=balance,  # type: ignore[arg-type]  # runtime guard
            status=status,  # type: ignore[arg-type]  # runtime guard
        )


def test_restored_closed_account_rejects_deposits(client: Client) -> None:
    restored = Account.restore(
        id=ACCOUNT_ID,
        client_id=client.id,
        currency=Currency.USD,
        balance=usd("0.00"),
        status=AccountStatus.CLOSED,
    )

    with pytest.raises(AccountClosedError):
        restored.deposit(usd("1.00"), client=client, performed_by=TEST_USER_ID)


# ---------- repr and str ----------


def test_repr_shows_id_client_currency_balance_and_status(account: Account) -> None:
    assert repr(account) == (
        f"Account(id={account.id!r}, client_id={account.client_id!r}, currency=Currency.USD, "
        "balance=Money(Decimal('100.00'), Currency.USD), status=AccountStatus.OPEN)"
    )


def test_str_shows_currency_id_balance_and_status(account: Account) -> None:
    assert str(account) == f"USD account {account.id}: 100.00 USD (OPEN)"


# ---------- Transfer ----------

# The sender is `account` (Ann Smith, conftest); the receiver is `other_account` (Ben Jones).
# Both hold 100.00 USD.


@pytest.fixture
def other_client() -> Client:
    return Client("Ben Jones")


@pytest.fixture
def other_account(other_client: Client) -> Account:
    """An open USD account of ``other_client`` holding 100.00 USD (not stored)."""
    account, _ = Account.open(
        other_client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    return account


def test_transfer_to_moves_money_and_returns_both_entries(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    user_id = uuid4()

    outgoing, incoming = account.transfer_to(
        other_account,
        usd("30.00"),
        client=client,
        receiver_client=other_client,
        performed_by=user_id,
        clock=fixed_clock,
    )

    assert account.balance == usd("70.00")
    assert other_account.balance == usd("130.00")
    assert outgoing.type is TransactionType.TRANSFER_OUT
    assert outgoing.amount == usd("30.00")
    assert outgoing.balance_after == usd("70.00")
    assert outgoing.account_id == account.id
    assert outgoing.client_name == "Ann Smith"
    assert outgoing.performed_by == user_id
    assert incoming.type is TransactionType.TRANSFER_IN
    assert incoming.amount == usd("30.00")
    assert incoming.balance_after == usd("130.00")
    assert incoming.account_id == other_account.id
    assert incoming.client_id == other_client.id
    assert incoming.client_name == "Ben Jones"
    assert incoming.performed_by == user_id  # the user who made the transfer, on both entries


def test_transfer_entries_share_transfer_id_timestamp_and_title(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    outgoing, incoming = account.transfer_to(
        other_account,
        usd("30.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        title="Rent",
        clock=fixed_clock,
    )

    assert outgoing.transfer_id is not None
    assert outgoing.transfer_id == incoming.transfer_id
    assert outgoing.timestamp == incoming.timestamp == FIXED_TIME
    assert outgoing.title == incoming.title == "Rent"


def test_balance_equals_sum_of_transactions_after_transfers(
    client: Client, other_client: Client
) -> None:
    sender, sender_opening = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    receiver, receiver_opening = Account.open(
        other_client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    assert sender_opening is not None  # narrows the types for mypy
    assert receiver_opening is not None
    first_out, first_in = sender.transfer_to(
        receiver,
        usd("30.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )
    second_out, second_in = receiver.transfer_to(
        sender,
        usd("50.00"),
        client=other_client,
        receiver_client=client,
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )
    third_out, third_in = sender.transfer_to(
        receiver,
        usd("120.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )
    fourth_out, fourth_in = receiver.transfer_to(
        sender,
        usd("0.01"),
        client=other_client,
        receiver_client=client,
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )
    sender_entries = [sender_opening, first_out, second_in, third_out, fourth_in]
    receiver_entries = [receiver_opening, first_in, second_out, third_in, fourth_out]

    sender_total = sum((t.signed_amount for t in sender_entries), start=ZERO_USD)
    receiver_total = sum((t.signed_amount for t in receiver_entries), start=ZERO_USD)

    assert sender_total == sender.balance == usd("0.01")
    assert receiver_total == receiver.balance == usd("199.99")
    # Double entry: money only moves between the two accounts, so the total stays the same.
    assert sender.balance + receiver.balance == usd("200.00")


def test_transfer_to_same_account_raises_same_account_transfer(
    account: Account, client: Client
) -> None:
    with pytest.raises(
        SameAccountTransferError,
        match=re.escape(f"Cannot transfer from account {account.id} to itself"),
    ):
        account.transfer_to(
            account,
            usd("10.00"),
            client=client,
            receiver_client=client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")


def test_transfer_to_non_account_raises_type_error(
    account: Account, client: Client, other_client: Client
) -> None:
    # Callable[..., ...] lets the test pass a UUID (the likely mistake) without a type: ignore.
    transfer: Callable[..., tuple[Transaction, Transaction]] = account.transfer_to

    with pytest.raises(TypeError, match=re.escape("Transfers need an Account receiver, not UUID")):
        transfer(
            account.id,
            usd("10.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )


def test_transfer_to_account_in_other_currency_raises_currency_mismatch(
    account: Account, client: Client, other_client: Client
) -> None:
    euro_account, _ = Account.open(
        other_client,
        Currency.EUR,
        Money(Decimal("0.00"), Currency.EUR),
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )

    with pytest.raises(
        CurrencyMismatchError, match=re.escape("Currency mismatch: cannot combine EUR with USD")
    ):
        account.transfer_to(
            euro_account,
            usd("10.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )


@pytest.mark.parametrize("side", ["sender", "receiver"])
def test_transfer_with_closed_account_raises_account_closed(
    account: Account, client: Client, other_account: Account, other_client: Client, side: str
) -> None:
    # Only an empty account can be closed, so a new empty one of the same owner stands in.
    owner = {"sender": client, "receiver": other_client}[side]
    closed = Account(owner.id, Currency.USD)
    closed.close()
    sender, receiver = {"sender": (closed, other_account), "receiver": (account, closed)}[side]

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {closed.id} is closed")):
        sender.transfer_to(
            receiver,
            usd("10.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")
    assert other_account.balance == usd("100.00")
    assert closed.balance == ZERO_USD


def test_transfer_more_than_balance_raises_insufficient_funds(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    with pytest.raises(
        InsufficientFundsError,
        match=re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD"),
    ):
        account.transfer_to(
            other_account,
            usd("100.01"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )


def naive_clock() -> datetime:
    """A misconfigured clock: a datetime without tzinfo."""
    return datetime(2026, 1, 15)


@pytest.mark.parametrize(
    ("money", "clock", "error", "message"),
    [
        (
            usd("100.01"),
            fixed_clock,
            InsufficientFundsError,
            "Insufficient funds: requested 100.01 USD, balance is 100.00 USD",
        ),
        # The naive clock fails only when the entries are built, after every check, so a
        # transfer that assigned a balance too early shows it here.
        (usd("10.00"), naive_clock, ValueError, "Transaction timestamp must be timezone-aware UTC"),
    ],
    ids=["insufficient-funds", "naive-clock"],
)
def test_rejected_transfer_leaves_both_balances_unchanged(
    account: Account,
    client: Client,
    other_account: Account,
    other_client: Client,
    money: Money,
    clock: Clock,
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error, match=re.escape(message)):
        account.transfer_to(
            other_account,
            money,
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=clock,
        )

    assert account.balance == usd("100.00")
    assert other_account.balance == usd("100.00")


def test_transfer_to_full_account_raises_and_leaves_both_balances_unchanged(
    account: Account, client: Client, other_client: Client
) -> None:
    full_account, _ = Account.open(
        other_client,
        Currency.USD,
        Money(MAX_AMOUNT, Currency.USD),
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )

    # The full message pins the computed sum: the error came from the receiver's new balance.
    with pytest.raises(
        InvalidAmountError,
        match=re.escape(
            "Invalid amount 1000000000000000.99: exceeds the maximum of 999999999999999.99"
        ),
    ):
        account.transfer_to(
            full_account,
            usd("1.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")
    assert full_account.balance == Money(MAX_AMOUNT, Currency.USD)


def test_transfer_without_title_records_none(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    outgoing, incoming = account.transfer_to(
        other_account,
        usd("10.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        clock=fixed_clock,
    )

    assert outgoing.title is None
    assert incoming.title is None


def test_transfer_strips_title(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    outgoing, incoming = account.transfer_to(
        other_account,
        usd("10.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        title="  Rent  ",
        clock=fixed_clock,
    )

    assert outgoing.title == incoming.title == "Rent"


def test_transfer_accepts_title_of_maximum_length(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    title = "x" * MAX_TITLE_LENGTH

    outgoing, incoming = account.transfer_to(
        other_account,
        usd("10.00"),
        client=client,
        receiver_client=other_client,
        performed_by=TEST_USER_ID,
        title=title,
        clock=fixed_clock,
    )

    assert outgoing.title == incoming.title == title


@pytest.mark.parametrize(
    ("title", "message"),
    [
        ("", "Invalid transfer title: must not be empty; pass None for no title"),
        ("   ", "Invalid transfer title: must not be empty; pass None for no title"),
        ("x" * (MAX_TITLE_LENGTH + 1), "Invalid transfer title: must be at most 140 characters"),
    ],
    ids=["empty", "whitespace", "too-long"],
)
def test_transfer_with_invalid_title_raises_invalid_transfer_title(
    account: Account,
    client: Client,
    other_account: Account,
    other_client: Client,
    title: str,
    message: str,
) -> None:
    with pytest.raises(InvalidTransferTitleError, match=re.escape(message)):
        account.transfer_to(
            other_account,
            usd("10.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            title=title,
            clock=fixed_clock,
        )

    assert account.balance == usd("100.00")
    assert other_account.balance == usd("100.00")


def test_transfer_with_non_str_title_raises_type_error(
    account: Account, client: Client, other_account: Account, other_client: Client
) -> None:
    transfer: Callable[..., tuple[Transaction, Transaction]] = account.transfer_to

    with pytest.raises(TypeError, match=re.escape("Transfer title must be a str or None, not int")):
        transfer(
            other_account,
            usd("10.00"),
            client=client,
            receiver_client=other_client,
            performed_by=TEST_USER_ID,
            title=42,
            clock=fixed_clock,
        )
