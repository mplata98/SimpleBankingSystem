"""Tests for banking.statement: the Statement read model (sync, built from real transactions)."""

import dataclasses
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money
from banking.statement import Statement
from banking.transaction import SYSTEM_USER_ID, Transaction
from helpers import FIXED_TIME, fixed_clock, usd

LATER: datetime = FIXED_TIME + timedelta(days=31)
"""An end bound a month after FIXED_TIME: 2026-02-15 09:30:00 UTC."""


@pytest.fixture
def other_client() -> Client:
    return Client("Ben Jones")


@pytest.fixture
def other_account(other_client: Client) -> Account:
    """Ben Jones's USD account holding 100.00 USD: the transfer partner of ``account``."""
    other, _ = Account.open(
        other_client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    return other


@pytest.fixture
def ledger(
    client: Client, account: Account, other_client: Client, other_account: Account
) -> tuple[Transaction, ...]:
    """Four entries on ``account`` (opened with 100.00 USD): balances 150, 120, 110, 115.

    A deposit, a withdrawal, an outgoing transfer and an incoming one, so every kind of entry
    a statement can show is there. Only ``account``'s half of each transfer is kept.
    """
    deposit = account.deposit(
        usd("50.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    withdrawal = account.withdraw(
        usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    outgoing, _ = account.transfer_to(
        other_account,
        usd("10.00"),
        client=client,
        receiver_client=other_client,
        performed_by=SYSTEM_USER_ID,
        title="Rent",
        clock=fixed_clock,
    )
    _, incoming = other_account.transfer_to(
        account,
        usd("5.00"),
        client=other_client,
        receiver_client=client,
        performed_by=SYSTEM_USER_ID,
        title="Refund",
        clock=fixed_clock,
    )
    return deposit, withdrawal, outgoing, incoming


@pytest.fixture
def statement(account: Account, ledger: tuple[Transaction, ...]) -> Statement:
    """``ledger`` as a statement from FIXED_TIME, opening at 100.00 USD."""
    return Statement(
        account=account, start=FIXED_TIME, opening_balance=usd("100.00"), transactions=ledger
    )


@pytest.fixture
def empty_statement(account: Account) -> Statement:
    """A statement of ``account`` with no transactions, opening at 100.00 USD."""
    return Statement(account=account, opening_balance=usd("100.00"), transactions=())


# ---------- Fields and totals ----------


def test_statement_totals_split_credits_and_debits(statement: Statement) -> None:
    # In: the 50.00 deposit and the 5.00 incoming transfer. Out: 30.00 withdrawn, 10.00 sent.
    assert statement.total_in == usd("55.00")
    assert statement.total_out == usd("40.00")
    assert statement.closing_balance == usd("115.00")


def test_statement_closing_equals_opening_plus_in_minus_out(statement: Statement) -> None:
    assert statement.closing_balance == (
        statement.opening_balance + statement.total_in - statement.total_out
    )


def test_statement_without_transactions_closes_at_opening_balance(
    empty_statement: Statement,
) -> None:
    assert empty_statement.total_in == usd("0.00")
    assert empty_statement.total_out == usd("0.00")
    assert empty_statement.closing_balance == usd("100.00")


def test_statement_is_frozen(statement: Statement) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        statement.opening_balance = usd("1.00")  # type: ignore[misc]  # frozen dataclass


# ---------- Validation ----------


def test_statement_with_another_accounts_transaction_raises_value_error(
    account: Account, other_account: Account, other_client: Client
) -> None:
    foreign = other_account.deposit(
        usd("1.00"), client=other_client, performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )

    with pytest.raises(
        ValueError,
        match=re.escape(
            f"Statement of account {account.id} got transaction {foreign.id} "
            f"of account {other_account.id}"
        ),
    ):
        Statement(account=account, opening_balance=usd("0.00"), transactions=(foreign,))


def test_statement_with_opening_balance_in_other_currency_raises_value_error(
    account: Account,
) -> None:
    with pytest.raises(
        ValueError, match=re.escape("Statement opening_balance must be in USD, got EUR")
    ):
        Statement(
            account=account, opening_balance=Money(Decimal("0"), Currency.EUR), transactions=()
        )


NAIVE = datetime(2026, 1, 15, 9, 30)
UTC_PLUS_2 = datetime(2026, 1, 15, 11, 30, tzinfo=timezone(timedelta(hours=2)))  # FIXED_TIME


# Four explicit cases rather than **{field: bound}: mypy checks dataclasses.replace() keyword
# by keyword, and a dict of datetimes doesn't match the Money and tuple fields.
@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        (NAIVE, None, f"Statement start must be UTC, got {NAIVE!r}"),
        (UTC_PLUS_2, None, f"Statement start must be UTC, got {UTC_PLUS_2!r}"),
        (None, NAIVE, f"Statement end must be UTC, got {NAIVE!r}"),
        (None, UTC_PLUS_2, f"Statement end must be UTC, got {UTC_PLUS_2!r}"),
    ],
    ids=["naive_start", "utc_plus_2_start", "naive_end", "utc_plus_2_end"],
)
def test_statement_with_non_utc_bound_raises_value_error(
    empty_statement: Statement, start: datetime | None, end: datetime | None, message: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        # replace() builds a new Statement, so __post_init__ runs again.
        dataclasses.replace(empty_statement, start=start, end=end)


# ---------- str ----------


def test_str_statement_shows_header_period_opening_one_line_per_transaction_and_totals(
    statement: Statement, account: Account
) -> None:
    assert str(statement) == "\n".join(
        [
            f"Statement for USD account {account.id}",
            "Period: from 2026-01-15 09:30:00 UTC",
            "Opening balance: 100.00 USD",
            "2026-01-15 09:30:00 UTC DEPOSIT 50.00 USD, balance 150.00 USD (Ann Smith)",
            "2026-01-15 09:30:00 UTC WITHDRAWAL 30.00 USD, balance 120.00 USD (Ann Smith)",
            "2026-01-15 09:30:00 UTC TRANSFER_OUT 10.00 USD, balance 110.00 USD (Ann Smith): Rent",
            "2026-01-15 09:30:00 UTC TRANSFER_IN 5.00 USD, balance 115.00 USD (Ann Smith): Refund",
            "Total in: 55.00 USD",
            "Total out: 40.00 USD",
            "Closing balance: 115.00 USD",
        ]
    )


def test_str_statement_without_transactions_says_so(
    empty_statement: Statement, account: Account
) -> None:
    assert str(empty_statement) == "\n".join(
        [
            f"Statement for USD account {account.id}",
            "Period: all history",
            "Opening balance: 100.00 USD",
            "No transactions in this period",
            "Total in: 0.00 USD",
            "Total out: 0.00 USD",
            "Closing balance: 100.00 USD",
        ]
    )


@pytest.mark.parametrize(
    ("start", "end", "period"),
    [
        (None, None, "all history"),
        (FIXED_TIME, None, "from 2026-01-15 09:30:00 UTC"),
        (None, LATER, "before 2026-02-15 09:30:00 UTC"),
        (FIXED_TIME, LATER, "from 2026-01-15 09:30:00 UTC, before 2026-02-15 09:30:00 UTC"),
    ],
    ids=["all_history", "from", "before", "both"],
)
def test_str_statement_describes_period(
    empty_statement: Statement, start: datetime | None, end: datetime | None, period: str
) -> None:
    dated = dataclasses.replace(empty_statement, start=start, end=end)

    assert str(dated).splitlines()[1] == f"Period: {period}"
