"""Tests for the client endpoints and POST /clients/{id}/accounts (routes/clients.py)."""

import httpx
import pytest

from banking.bank import Bank
from helpers import UNKNOWN_ID, assert_problem


async def test_create_client_returns_201_with_the_client(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients", json={"name": "  Ann Smith "})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Ann Smith"  # stripped by the domain
    assert body["status"] == "ACTIVE"
    assert set(body) == {"id", "name", "status"}  # the ID is random, so only its presence


async def test_get_client_returns_the_client(api: httpx.AsyncClient, bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.get(f"/api/v1/clients/{client.id}")

    assert response.status_code == 200
    assert response.json() == {"id": str(client.id), "name": "Ann Smith", "status": "ACTIVE"}


async def test_get_unknown_client_returns_404_client_not_found(api: httpx.AsyncClient) -> None:
    response = await api.get(f"/api/v1/clients/{UNKNOWN_ID}")

    assert_problem(response, status=404, code="client_not_found")
    assert response.json()["detail"] == f"Client {UNKNOWN_ID} not found"


async def test_create_client_with_blank_name_returns_422_invalid_client_name(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/clients", json={"name": "   "})

    assert_problem(response, status=422, code="invalid_client_name")


async def test_create_client_with_unknown_field_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/clients", json={"name": "Ann Smith", "nmae": "typo"})

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "nmae"]


async def test_get_client_with_malformed_id_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    response = await api.get("/api/v1/clients/not-a-uuid")

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["path", "client_id"]


async def test_list_clients_without_clients_returns_empty_list(api: httpx.AsyncClient) -> None:
    response = await api.get("/api/v1/clients")

    assert response.status_code == 200
    assert response.json() == []


async def test_list_clients_returns_clients_in_creation_order(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    ann = await bank.create_client("Ann Smith")
    bob = await bank.create_client("Bob Jones")

    response = await api.get("/api/v1/clients")

    assert response.status_code == 200
    assert response.json() == [
        {"id": str(ann.id), "name": "Ann Smith", "status": "ACTIVE"},
        {"id": str(bob.id), "name": "Bob Jones", "status": "ACTIVE"},
    ]


async def test_rename_client_returns_the_renamed_client(api: httpx.AsyncClient, bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.patch(f"/api/v1/clients/{client.id}", json={"name": "Ann Jones"})

    assert response.status_code == 200
    assert response.json() == {"id": str(client.id), "name": "Ann Jones", "status": "ACTIVE"}


async def test_rename_unknown_client_returns_404_client_not_found(
    api: httpx.AsyncClient,
) -> None:
    response = await api.patch(f"/api/v1/clients/{UNKNOWN_ID}", json={"name": "Ann Jones"})

    assert_problem(response, status=404, code="client_not_found")


async def test_rename_client_with_blank_name_returns_422_and_keeps_the_name(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.patch(f"/api/v1/clients/{client.id}", json={"name": "  "})

    assert_problem(response, status=422, code="invalid_client_name")
    unchanged = await api.get(f"/api/v1/clients/{client.id}")
    assert unchanged.json()["name"] == "Ann Smith"


async def test_open_account_returns_201_with_balance_as_string(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balance": "100.50"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["client_id"] == str(client.id)
    assert body["currency"] == "USD"
    assert body["status"] == "OPEN"
    assert body["balance"] == {"amount": "100.50", "currency": "USD"}
    assert set(body) == {"id", "client_id", "currency", "status", "balance"}


async def test_open_account_without_initial_balance_opens_at_zero(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(f"/api/v1/clients/{client.id}/accounts", json={"currency": "EUR"})

    assert response.status_code == 201
    assert response.json()["balance"] == {"amount": "0.00", "currency": "EUR"}


async def test_open_account_pads_balance_to_two_decimals(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "PLN", "initial_balance": "100"},
    )

    assert response.status_code == 201
    assert response.json()["balance"] == {"amount": "100.00", "currency": "PLN"}


async def test_open_account_for_unknown_client_returns_404_client_not_found(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post(f"/api/v1/clients/{UNKNOWN_ID}/accounts", json={"currency": "USD"})

    assert_problem(response, status=404, code="client_not_found")


@pytest.mark.parametrize(
    ("amount", "detail"),
    [
        ("10.001", "Invalid amount 10.001: more than 2 decimal places"),
        ("-1.00", "Invalid amount -1.00 USD: opening balance must not be negative"),
        (
            "1000000000000000.00",
            "Invalid amount 1000000000000000.00: exceeds the maximum of 999999999999999.99",
        ),
    ],
)
async def test_open_account_with_invalid_amount_returns_422_invalid_amount(
    api: httpx.AsyncClient, bank: Bank, amount: str, detail: str
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balance": amount},
    )

    assert_problem(response, status=422, code="invalid_amount")
    assert response.json()["detail"] == detail


@pytest.mark.parametrize(
    "amount",
    [
        pytest.param(100.5, id="json-number"),
        pytest.param("abc", id="letters"),
        pytest.param("1e5", id="exponent"),
        pytest.param(" 10", id="leading-space"),
        pytest.param("10\n", id="trailing-newline"),
        pytest.param("", id="empty"),
        pytest.param("١٠٠", id="arabic-indic-digits"),
    ],
)
async def test_open_account_with_malformed_amount_returns_422_validation_error(
    api: httpx.AsyncClient, bank: Bank, amount: object
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balance": amount},
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "initial_balance"]


@pytest.mark.parametrize("currency", ["GBP", "usd"])
async def test_open_account_with_unknown_currency_returns_422_validation_error(
    api: httpx.AsyncClient, bank: Bank, currency: str
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(f"/api/v1/clients/{client.id}/accounts", json={"currency": currency})

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "currency"]


async def test_open_account_with_misspelled_field_returns_422_validation_error(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await bank.create_client("Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balanse": "500.00"},
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "initial_balanse"]
