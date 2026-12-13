"""Tests for GET /accounts/{account_id} (routes/accounts.py)."""

import httpx

from banking.bank import Bank
from banking.money import Currency
from helpers import UNKNOWN_ID, assert_problem, usd


async def test_get_account_returns_account_with_balance_as_string(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")
    account = await bank.open_account(client.id, Currency.USD, usd("100.50"))

    response = await api.get(f"/api/v1/accounts/{account.id}")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(account.id),
        "client_id": str(client.id),
        "currency": "USD",
        "status": "OPEN",
        "balance": {"amount": "100.50", "currency": "USD"},
    }


async def test_get_unknown_account_returns_404_account_not_found(api: httpx.AsyncClient) -> None:
    response = await api.get(f"/api/v1/accounts/{UNKNOWN_ID}")

    assert_problem(response, status=404, code="account_not_found")
    assert response.json()["detail"] == f"Account {UNKNOWN_ID} not found"


async def test_get_account_with_malformed_id_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    response = await api.get("/api/v1/accounts/not-a-uuid")

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["path", "account_id"]
