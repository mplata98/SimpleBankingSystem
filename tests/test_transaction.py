"""Tests for banking.transaction: TransactionType, the clock helpers and Transaction."""

import dataclasses
import re
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from banking.transaction import SYSTEM_USER_ID, Transaction, TransactionType, utc_now
from helpers import FIXED_TIME, usd

ACCOUNT_ID = UUID("11111111-1111-4111-8111-111111111111")
CLIENT_ID = UUID("22222222-2222-4222-8222-222222222222")


@pytest.fixture
def transaction() -> Transaction:
    """A deposit of 100.00 USD into an empty account, at FIXED_TIME."""
    return Transaction(
        account_id=ACCOUNT_ID,
        client_id=CLIENT_ID,
        client_name="Ann Smith",
        type=TransactionType.DEPOSIT,
        amount=usd("100.00"),
        timestamp=FIXED_TIME,
        balance_after=usd("100.00"),
        performed_by=SYSTEM_USER_ID,
    )


# ---------- TransactionType and the clock ----------


def test_transaction_type_has_exactly_five_types() -> None:
    assert [transaction_type.value for transaction_type in TransactionType] == [
        "DEPOSIT",
        "WITHDRAWAL",
        "TRANSFER_IN",
        "TRANSFER_OUT",
        "CLOSING_PAYOUT",
    ]


def test_utc_now_returns_timezone_aware_utc_time() -> None:
    now = utc_now()

    assert now.tzinfo is UTC


# ---------- Construction ----------


def test_transaction_gets_uuid4_id_by_default(transaction: Transaction) -> None:
    assert isinstance(transaction.id, UUID)
    assert transaction.id.version == 4


def test_transaction_transfer_id_and_title_default_to_none(transaction: Transaction) -> None:
    assert transaction.transfer_id is None
    assert transaction.title is None


def test_transaction_is_frozen(transaction: Transaction) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        transaction.amount = usd("1.00")  # type: ignore[misc]  # frozen dataclass


def test_transaction_naive_timestamp_raises_value_error(transaction: Transaction) -> None:
    with pytest.raises(ValueError, match=re.escape("must be timezone-aware UTC")):
        # replace() builds a new Transaction, so __post_init__ runs again.
        dataclasses.replace(transaction, timestamp=datetime(2026, 1, 15, 9, 30))


@pytest.mark.parametrize(
    "zone",
    [timezone(timedelta(hours=1)), timezone(timedelta(0), "GMT")],
    ids=["plus-one-hour", "gmt-zero-offset"],
)
def test_transaction_non_utc_timestamp_raises_value_error(
    transaction: Transaction, zone: timezone
) -> None:
    with pytest.raises(ValueError, match=re.escape("must be timezone-aware UTC")):
        dataclasses.replace(transaction, timestamp=datetime(2026, 1, 15, 9, 30, tzinfo=zone))


@pytest.mark.parametrize(
    "timestamp",
    [
        datetime(2026, 1, 15, 9, 30, tzinfo=timezone(timedelta(0))),
        datetime.fromisoformat("2026-01-15T09:30:00+00:00"),
    ],
    ids=["zero-offset-timezone", "fromisoformat"],
)
def test_transaction_utc_equivalent_timestamps_are_accepted(
    transaction: Transaction, timestamp: datetime
) -> None:
    # Both produce the datetime.UTC singleton, which is what the `tzinfo is UTC` check needs.
    accepted = dataclasses.replace(transaction, timestamp=timestamp)

    assert accepted.timestamp.tzinfo is UTC


# ---------- signed_amount ----------


@pytest.mark.parametrize(
    ("transaction_type", "expected"),
    [
        (TransactionType.DEPOSIT, "100.00"),
        (TransactionType.TRANSFER_IN, "100.00"),
        (TransactionType.WITHDRAWAL, "-100.00"),
        (TransactionType.TRANSFER_OUT, "-100.00"),
        (TransactionType.CLOSING_PAYOUT, "-100.00"),
    ],
    ids=["deposit", "transfer_in", "withdrawal", "transfer_out", "closing_payout"],
)
def test_signed_amount_is_positive_for_credits_and_negative_for_debits(
    transaction: Transaction, transaction_type: TransactionType, expected: str
) -> None:
    typed = dataclasses.replace(transaction, type=transaction_type)

    assert typed.signed_amount == usd(expected)


@pytest.mark.parametrize(
    ("transaction_type", "expected"),
    [
        (TransactionType.DEPOSIT, True),
        (TransactionType.TRANSFER_IN, True),
        (TransactionType.WITHDRAWAL, False),
        (TransactionType.TRANSFER_OUT, False),
        (TransactionType.CLOSING_PAYOUT, False),
    ],
    ids=["deposit", "transfer_in", "withdrawal", "transfer_out", "closing_payout"],
)
def test_is_credit_only_for_deposit_and_transfer_in(
    transaction: Transaction, transaction_type: TransactionType, expected: bool
) -> None:
    typed = dataclasses.replace(transaction, type=transaction_type)

    assert typed.is_credit is expected


# ---------- repr and str ----------


def test_repr_shows_field_names_and_values(transaction: Transaction) -> None:
    assert repr(transaction) == (
        "Transaction("
        "account_id=UUID('11111111-1111-4111-8111-111111111111'), "
        "client_id=UUID('22222222-2222-4222-8222-222222222222'), "
        "client_name='Ann Smith', "
        "type=<TransactionType.DEPOSIT: 'DEPOSIT'>, "
        "amount=Money(Decimal('100.00'), Currency.USD), "
        "timestamp=datetime.datetime(2026, 1, 15, 9, 30, tzinfo=datetime.timezone.utc), "
        "balance_after=Money(Decimal('100.00'), Currency.USD), "
        "performed_by=UUID('00000000-0000-0000-0000-000000000000'), "
        f"id={transaction.id!r}, "
        "transfer_id=None, "
        "title=None)"
    )


def test_str_shows_time_type_amount_balance_and_client_name(transaction: Transaction) -> None:
    assert str(transaction) == (
        "2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith)"
    )


def test_str_appends_title_when_present(transaction: Transaction) -> None:
    titled = dataclasses.replace(transaction, title="Rent for January")

    assert str(titled) == (
        "2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith): "
        "Rent for January"
    )
