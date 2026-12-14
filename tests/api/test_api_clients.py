"""Tests for the client endpoints and POST /clients/{id}/accounts (routes/clients.py)."""

from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr

from banking.account import Account
from banking.api.schemas.clients import ClientCreate
from banking.audit import AuditAction
from banking.bank import Bank
from banking.user import Role, User
from helpers import TEST_PASSWORD, UNKNOWN_ID, add_client, assert_problem


def client_body(name: str = "Ann Smith", username: str = "ann.smith") -> dict[str, str]:
    """A valid POST /clients body: the client's name and its login."""
    return {"name": name, "username": username, "password": TEST_PASSWORD}


async def test_create_client_returns_201_with_the_client(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients", json=client_body(name="  Ann Smith "))

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Ann Smith"  # stripped by the domain
    assert body["status"] == "ACTIVE"
    assert set(body) == {"id", "name", "status"}  # the ID is random, so only its presence


async def test_create_client_creates_its_customer_login(api: httpx.AsyncClient, bank: Bank) -> None:
    response = await api.post("/api/v1/clients", json=client_body(username="Ann.Smith"))

    user = await bank.get_user_by_username("ann.smith")
    assert user.role is Role.CUSTOMER
    assert str(user.client_id) == response.json()["id"]
    assert user.password_hash.startswith("$argon2id$")  # hashed, never the password


async def test_create_client_creates_a_login_that_works(
    api: httpx.AsyncClient, anonymous_api: httpx.AsyncClient
) -> None:
    await api.post(
        "/api/v1/clients",
        json={"name": "Ben Jones", "username": "Ben.Jones", "password": "ben-password-0000"},
    )

    # The OAuth2 login form, as the new customer would send it.
    response = await anonymous_api.post(
        "/api/v1/auth/token", data={"username": "ben.jones", "password": "ben-password-0000"}
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"


async def test_create_client_with_taken_username_returns_409_username_taken(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    await add_client(bank, "Ann Smith", username="ann.smith")

    response = await api.post(
        "/api/v1/clients", json=client_body(name="Ann Jones", username="ANN.SMITH")
    )

    assert_problem(response, status=409, code="username_taken")
    assert "ann.smith" not in response.text.lower()  # the username is not repeated
    assert len(await bank.list_clients()) == 1  # no client without a login


async def test_create_client_with_invalid_username_returns_422_invalid_username(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    response = await api.post("/api/v1/clients", json=client_body(username="ann smith"))

    assert_problem(response, status=422, code="invalid_username")
    assert "ann smith" not in response.text
    assert await bank.list_clients() == []


@pytest.mark.parametrize("missing", ["username", "password"])
async def test_create_client_without_login_fields_returns_422_validation_error(
    api: httpx.AsyncClient, missing: str
) -> None:
    body = client_body()
    del body[missing]

    response = await api.post("/api/v1/clients", json=body)

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"] == [
        {"loc": ["body", missing], "msg": "Field required", "type": "missing"}
    ]


@pytest.mark.parametrize("password", ["x" * 14, "x" * 129], ids=["too-short", "too-long"])
async def test_create_client_with_short_password_returns_422_without_echoing_it(
    api: httpx.AsyncClient, bank: Bank, password: str
) -> None:
    body = client_body() | {"password": password}

    response = await api.post("/api/v1/clients", json=body)

    assert_problem(response, status=422, code="validation_error")
    [error] = response.json()["errors"]
    assert error["loc"] == ["body", "password"]
    assert "must be 15 to 128 characters" in error["msg"]
    assert password not in response.text  # FieldError copies only loc, msg and type
    assert await bank.list_clients() == []


def test_client_create_repr_does_not_show_the_password() -> None:
    body = ClientCreate(name="Ann Smith", username="ann.smith", password=SecretStr(TEST_PASSWORD))

    assert TEST_PASSWORD not in repr(body)
    assert TEST_PASSWORD not in str(body)


async def test_get_client_returns_the_client(api: httpx.AsyncClient, bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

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
    response = await api.post("/api/v1/clients", json=client_body(name="   "))

    assert_problem(response, status=422, code="invalid_client_name")


async def test_create_client_with_unknown_field_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/clients", json=client_body() | {"nmae": "typo"})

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
    ann = await add_client(bank, "Ann Smith")
    bob = await add_client(bank, "Bob Jones")

    response = await api.get("/api/v1/clients")

    assert response.status_code == 200
    assert response.json() == [
        {"id": str(ann.id), "name": "Ann Smith", "status": "ACTIVE"},
        {"id": str(bob.id), "name": "Bob Jones", "status": "ACTIVE"},
    ]


async def test_rename_client_returns_the_renamed_client(api: httpx.AsyncClient, bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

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
    client = await add_client(bank, "Ann Smith")

    response = await api.patch(f"/api/v1/clients/{client.id}", json={"name": "  "})

    assert_problem(response, status=422, code="invalid_client_name")
    unchanged = await api.get(f"/api/v1/clients/{client.id}")
    assert unchanged.json()["name"] == "Ann Smith"


async def test_open_account_returns_201_with_balance_as_string(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")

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


async def test_open_account_records_the_admin_on_the_opening_deposit(
    api: httpx.AsyncClient, bank: Bank, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balance": "100.00"},
    )

    statement = await bank.statement(UUID(response.json()["id"]), actor=admin)
    [opening] = statement.transactions
    assert opening.performed_by == admin.id


async def test_open_account_without_initial_balance_opens_at_zero(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")

    response = await api.post(f"/api/v1/clients/{client.id}/accounts", json={"currency": "EUR"})

    assert response.status_code == 201
    assert response.json()["balance"] == {"amount": "0.00", "currency": "EUR"}


async def test_open_account_pads_balance_to_two_decimals(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")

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
    client = await add_client(bank, "Ann Smith")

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
    client = await add_client(bank, "Ann Smith")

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
    client = await add_client(bank, "Ann Smith")

    response = await api.post(f"/api/v1/clients/{client.id}/accounts", json={"currency": currency})

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "currency"]


async def test_open_account_with_misspelled_field_returns_422_validation_error(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")

    response = await api.post(
        f"/api/v1/clients/{client.id}/accounts",
        json={"currency": "USD", "initial_balanse": "500.00"},
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "initial_balanse"]


# The audit log (CR 13): each admin route records the logged-in admin as performed_by.


async def test_create_client_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User
) -> None:
    response = await api.post("/api/v1/clients", json=client_body())

    [entry] = (await bank.audit_log()).entries
    assert entry.action is AuditAction.CLIENT_CREATED
    assert entry.target_id == UUID(response.json()["id"])
    assert entry.performed_by == admin.id


async def test_rename_client_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")

    await api.patch(f"/api/v1/clients/{client.id}", json={"name": "Ann Jones"})

    renamed, _ = (await bank.audit_log()).entries
    assert renamed.action is AuditAction.CLIENT_RENAMED
    assert renamed.target_id == client.id
    assert renamed.performed_by == admin.id


async def test_open_account_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")

    response = await api.post(f"/api/v1/clients/{client.id}/accounts", json={"currency": "USD"})

    opened, _ = (await bank.audit_log()).entries
    assert opened.action is AuditAction.ACCOUNT_OPENED
    assert opened.target_id == UUID(response.json()["id"])
    assert opened.performed_by == admin.id


# Closing a client (CR 14): pays out and closes every account, disables the login.


async def test_close_client_returns_200_with_the_closed_client(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(opened_account.client_id),
        "name": "Ann Smith",
        "status": "CLOSED",
    }


async def test_close_client_pays_out_and_closes_its_accounts(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    statement = (await api.get(f"/api/v1/accounts/{opened_account.id}/statement")).json()
    assert statement["account"]["status"] == "CLOSED"
    assert statement["closing_balance"] == {"amount": "0.00", "currency": "USD"}
    payout = statement["transactions"][-1]
    assert payout["type"] == "CLOSING_PAYOUT"
    assert payout["amount"] == {"amount": "100.00", "currency": "USD"}
    assert payout["title"] == "Paid out externally"


async def test_close_unknown_client_returns_404_client_not_found(api: httpx.AsyncClient) -> None:
    response = await api.post(f"/api/v1/clients/{UNKNOWN_ID}/close")

    assert_problem(response, status=404, code="client_not_found")


async def test_close_closed_client_returns_409_client_closed(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    response = await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    assert_problem(response, status=409, code="client_closed")
    assert response.json()["detail"] == f"Client {opened_account.client_id} is closed"


async def test_rename_closed_client_returns_409_client_closed(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    response = await api.patch(
        f"/api/v1/clients/{opened_account.client_id}", json={"name": "Ann Jones"}
    )

    assert_problem(response, status=409, code="client_closed")


async def test_open_account_for_closed_client_returns_409_client_closed(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    response = await api.post(
        f"/api/v1/clients/{opened_account.client_id}/accounts", json={"currency": "USD"}
    )

    assert_problem(response, status=409, code="client_closed")


async def test_admin_reads_closed_client_account_and_statement(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    client_id = opened_account.client_id
    await api.post(f"/api/v1/clients/{client_id}/close")

    client = await api.get(f"/api/v1/clients/{client_id}")
    account = await api.get(f"/api/v1/accounts/{opened_account.id}")
    statement = await api.get(f"/api/v1/accounts/{opened_account.id}/statement")
    balances = await api.get("/api/v1/admin/balances")

    assert client.json()["status"] == "CLOSED"
    assert account.json()["status"] == "CLOSED"
    assert statement.status_code == balances.status_code == 200
    assert [t["type"] for t in statement.json()["transactions"]] == ["DEPOSIT", "CLOSING_PAYOUT"]


async def test_close_client_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    client_closed, account_closed, *_ = (await bank.audit_log()).entries
    assert client_closed.action is AuditAction.CLIENT_CLOSED
    assert client_closed.target_id == opened_account.client_id
    assert client_closed.performed_by == admin.id
    assert account_closed.action is AuditAction.ACCOUNT_CLOSED
    assert account_closed.performed_by == admin.id


# Anonymising a client (CR 15): a hard close after the soft close; the ledger is kept.


async def test_anonymise_client_returns_200_with_the_anonymised_client(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    response = await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(opened_account.client_id),
        "name": "Anonymised client",
        "status": "ANONYMISED",
    }


async def test_anonymise_active_client_returns_409_client_not_closed(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    assert_problem(response, status=409, code="client_not_closed")
    client = (await api.get(f"/api/v1/clients/{opened_account.client_id}")).json()
    assert (client["name"], client["status"]) == ("Ann Smith", "ACTIVE")


async def test_anonymise_client_twice_returns_409_client_anonymised(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")
    await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    response = await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    assert_problem(response, status=409, code="client_anonymised")
    assert response.json()["detail"] == (f"Client {opened_account.client_id} is already anonymised")


async def test_anonymise_unknown_client_returns_404_client_not_found(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post(f"/api/v1/clients/{UNKNOWN_ID}/anonymise")

    assert_problem(response, status=404, code="client_not_found")


async def test_anonymise_client_with_invalid_id_returns_422(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients/not-a-uuid/anonymise")

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["path", "client_id"]


async def test_anonymised_clients_statement_keeps_every_transaction(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    statement_url = f"/api/v1/accounts/{opened_account.id}/statement"
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")
    before = (await api.get(statement_url)).json()

    await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    # Every entry, with the same IDs, amounts and balances (client_name is never in the JSON).
    after = (await api.get(statement_url)).json()
    assert after == before
    assert [t["type"] for t in after["transactions"]] == ["DEPOSIT", "CLOSING_PAYOUT"]


async def test_anonymised_clients_username_can_be_registered_again_over_http(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")
    await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    response = await api.post("/api/v1/clients", json=client_body())  # ann.smith again

    assert response.status_code == 201
    assert response.json()["id"] != str(opened_account.client_id)


async def test_anonymise_client_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User, opened_account: Account
) -> None:
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")

    await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")

    anonymised, *_ = (await bank.audit_log()).entries
    assert anonymised.action is AuditAction.CLIENT_ANONYMISED
    assert anonymised.target_id == opened_account.client_id
    assert anonymised.performed_by == admin.id
