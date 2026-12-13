"""Tests for banking.report: ClientBalances and BalancesReport (sync, real domain objects)."""

import re
from decimal import Decimal

import pytest

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money
from banking.report import BalancesReport, ClientBalances
from banking.transaction import SYSTEM_USER_ID
from helpers import fixed_clock, usd


def eur(amount: str) -> Money:
    return Money(Decimal(amount), Currency.EUR)


def open_account(client: Client, initial_balance: Money) -> Account:
    """Open an account of ``client`` in the balance's currency (not stored anywhere)."""
    account, _ = Account.open(
        client,
        initial_balance.currency,
        initial_balance,
        performed_by=SYSTEM_USER_ID,
        clock=fixed_clock,
    )
    return account


@pytest.fixture
def other_client() -> Client:
    return Client("Ben Jones")


@pytest.fixture
def report(client: Client, other_client: Client) -> BalancesReport:
    """Ann: 100.00 PLN and 50.00 EUR; Ben: 25.50 PLN. Opened PLN first, on purpose."""
    return BalancesReport(
        clients=(
            ClientBalances(
                client=client,
                accounts=(
                    open_account(client, Money(Decimal("100.00"), Currency.PLN)),
                    open_account(client, eur("50.00")),
                ),
            ),
            ClientBalances(
                client=other_client,
                accounts=(open_account(other_client, Money(Decimal("25.50"), Currency.PLN)),),
            ),
        )
    )


# ---------- ClientBalances ----------


def test_client_balances_with_another_clients_account_raises_value_error(
    client: Client, other_client: Client
) -> None:
    foreign = open_account(other_client, usd("1.00"))

    with pytest.raises(
        ValueError,
        match=re.escape(
            f"Account {foreign.id} belongs to client {other_client.id}, not {client.id}"
        ),
    ):
        ClientBalances(client=client, accounts=(foreign,))


# ---------- totals ----------


def test_totals_sum_balances_per_currency_across_clients(report: BalancesReport) -> None:
    assert report.totals == {
        Currency.EUR: eur("50.00"),
        Currency.PLN: Money(Decimal("125.50"), Currency.PLN),
    }


def test_totals_list_held_currencies_in_currency_order(report: BalancesReport) -> None:
    # Declaration order (USD, EUR, PLN), not the order the accounts were opened; USD is absent
    # because nobody holds it. dict equality ignores order, so compare the keys as a list.
    assert list(report.totals) == [Currency.EUR, Currency.PLN]


def test_totals_include_currency_of_account_with_zero_balance(client: Client) -> None:
    report = BalancesReport(
        clients=(ClientBalances(client=client, accounts=(open_account(client, usd("0.00")),)),)
    )

    assert report.totals == {Currency.USD: usd("0.00")}


def test_totals_of_empty_report_is_empty() -> None:
    assert BalancesReport(clients=()).totals == {}


# ---------- str ----------


def test_str_report_lists_clients_accounts_and_totals(
    client: Client, other_client: Client, account: Account
) -> None:
    eur_account = open_account(client, eur("50.00"))
    report = BalancesReport(
        clients=(
            ClientBalances(client=client, accounts=(account, eur_account)),
            ClientBalances(client=other_client, accounts=()),
        )
    )

    assert str(report) == "\n".join(
        [
            "Balances report",
            f"Ann Smith (ACTIVE, id {client.id})",
            f"  USD account {account.id}: 100.00 USD (OPEN)",
            f"  EUR account {eur_account.id}: 50.00 EUR (OPEN)",
            f"Ben Jones (ACTIVE, id {other_client.id})",
            "  No accounts",
            "Totals: 100.00 USD, 50.00 EUR",
        ]
    )


def test_str_empty_report_says_no_clients() -> None:
    assert str(BalancesReport(clients=())) == "\n".join(
        ["Balances report", "No clients", "Totals: none"]
    )
