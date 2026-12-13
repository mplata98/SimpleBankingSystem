"""Tests for GET /admin/balances (routes/admin.py)."""

from decimal import Decimal

import httpx

from banking.bank import Bank
from banking.money import Currency, Money
from helpers import TEST_USER_ID, add_client, usd


async def test_balances_without_clients_returns_an_empty_report(api: httpx.AsyncClient) -> None:
    response = await api.get("/api/v1/admin/balances")

    assert response.status_code == 200
    assert response.json() == {"clients": [], "totals": {}}


async def test_balances_returns_every_client_with_accounts_and_totals(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    ann = await add_client(bank, "Ann Smith")
    # EUR opened first: the totals still come in Currency order (USD before EUR).
    eur = await bank.open_account(
        ann.id, Currency.EUR, Money(Decimal("50.00"), Currency.EUR), performed_by=TEST_USER_ID
    )
    usd_account = await bank.open_account(
        ann.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    ben = await add_client(bank, "Ben Jones")  # no accounts

    response = await api.get("/api/v1/admin/balances")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "clients": [
            {
                "client": {"id": str(ann.id), "name": "Ann Smith", "status": "ACTIVE"},
                "accounts": [
                    {
                        "id": str(eur.id),
                        "client_id": str(ann.id),
                        "currency": "EUR",
                        "status": "OPEN",
                        "balance": {"amount": "50.00", "currency": "EUR"},
                    },
                    {
                        "id": str(usd_account.id),
                        "client_id": str(ann.id),
                        "currency": "USD",
                        "status": "OPEN",
                        "balance": {"amount": "100.00", "currency": "USD"},
                    },
                ],
            },
            {
                "client": {"id": str(ben.id), "name": "Ben Jones", "status": "ACTIVE"},
                "accounts": [],
            },
        ],
        "totals": {
            "USD": {"amount": "100.00", "currency": "USD"},
            "EUR": {"amount": "50.00", "currency": "EUR"},
        },
    }
    # == on dicts ignores order, so check the key order separately.
    assert list(body["totals"]) == ["USD", "EUR"]
