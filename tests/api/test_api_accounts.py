"""Tests for the /accounts routes: get, deposit, withdraw, statement (routes/accounts.py)."""

import json
from typing import Any

import httpx
import pytest

from banking.account import Account, AccountStatus
from banking.audit import AuditAction
from banking.bank import Bank
from banking.money import Currency
from banking.user import User
from helpers import (
    TEST_USER_ID,
    UNKNOWN_ID,
    add_client,
    assert_problem,
    close_client_of,
    idempotency_header,
    usd,
)


async def test_get_account_returns_account_with_balance_as_string(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("100.50"), performed_by=TEST_USER_ID
    )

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


# Deposits and withdrawals (CR 10). Most tests start from `opened_account` (conftest): Ann
# Smith's account with 100.00 USD.


async def test_deposit_returns_201_with_the_transaction(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/deposits",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert response.status_code == 201
    body = response.json()
    del body["id"]  # random: only its presence is checked here
    assert body == {
        "account_id": str(opened_account.id),
        "type": "DEPOSIT",
        "amount": {"amount": "10.00", "currency": "USD"},
        "balance_after": {"amount": "110.00", "currency": "USD"},
        "timestamp": "2026-01-15T09:30:00Z",  # FIXED_TIME, from the bank's fixed clock
        "transfer_id": None,
        "title": None,
    }


async def test_withdraw_returns_201_with_the_transaction(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/withdrawals",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert response.status_code == 201
    body = response.json()
    del body["id"]
    assert body == {
        "account_id": str(opened_account.id),
        "type": "WITHDRAWAL",
        "amount": {"amount": "10.00", "currency": "USD"},
        "balance_after": {"amount": "90.00", "currency": "USD"},
        "timestamp": "2026-01-15T09:30:00Z",
        "transfer_id": None,
        "title": None,
    }


async def test_deposit_pads_amounts_to_two_decimals(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/deposits",
        json={"amount": "10", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert response.status_code == 201
    assert response.json()["amount"] == {"amount": "10.00", "currency": "USD"}
    assert response.json()["balance_after"] == {"amount": "110.00", "currency": "USD"}


# Runs a test against both money routes; the rule under test is the same for each.
MONEY_PATHS = pytest.mark.parametrize("path", ["deposits", "withdrawals"])


@pytest.mark.parametrize(("path", "balance"), [("deposits", "110.00"), ("withdrawals", "90.00")])
async def test_money_operation_changes_the_balance(
    api: httpx.AsyncClient, opened_account: Account, path: str, balance: str
) -> None:
    await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    response = await api.get(f"/api/v1/accounts/{opened_account.id}")

    assert response.json()["balance"] == {"amount": balance, "currency": "USD"}


@MONEY_PATHS
async def test_money_operation_records_the_logged_in_user(
    customer_api: httpx.AsyncClient,
    bank: Bank,
    admin: User,
    customer: User,
    opened_account: Account,
    path: str,
) -> None:
    await customer_api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    # performed_by is not in the response, so read the ledger (as an admin may).
    statement = await bank.statement(opened_account.id, actor=admin)
    assert statement.transactions[-1].performed_by == customer.id  # the user from the token


# Ownership (CR 11): a customer may use only their own accounts. `customer_api` is Ann Smith,
# the owner of `opened_account`; `opened_other_account` is Ben Jones's.


async def request(
    api: httpx.AsyncClient, method: str, path: str, body: dict[str, str] | None
) -> httpx.Response:
    """Send one request; ``body`` None means no JSON body.

    Always with an Idempotency-Key: the money routes require it, and the others ignore it.
    """
    return await api.request(method, path, json=body, headers=idempotency_header())


ACCOUNT_REQUESTS = pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "", None),
        ("POST", "/deposits", {"amount": "10.00", "currency": "USD"}),
        ("POST", "/withdrawals", {"amount": "10.00", "currency": "USD"}),
        ("GET", "/statement", None),
    ],
    ids=["get-account", "deposit", "withdraw", "statement"],
)


@ACCOUNT_REQUESTS
async def test_customer_request_for_foreign_account_returns_the_same_404_as_an_unknown_account(
    customer_api: httpx.AsyncClient,
    opened_other_account: Account,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    foreign_id = str(opened_other_account.id)

    foreign = await request(customer_api, method, f"/api/v1/accounts/{foreign_id}{path}", body)
    unknown = await request(customer_api, method, f"/api/v1/accounts/{UNKNOWN_ID}{path}", body)

    assert_problem(foreign, status=404, code="account_not_found")
    # The whole body, with only the ID swapped: nothing tells "not yours" from "not found".
    expected: dict[str, Any] = json.loads(unknown.text.replace(str(UNKNOWN_ID), foreign_id))
    assert foreign.json() == expected


@ACCOUNT_REQUESTS
async def test_customer_request_for_own_account_succeeds(
    customer_api: httpx.AsyncClient,
    opened_account: Account,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    response = await request(
        customer_api, method, f"/api/v1/accounts/{opened_account.id}{path}", body
    )

    assert response.status_code in {200, 201}


async def test_customer_request_for_foreign_account_changes_nothing(
    customer_api: httpx.AsyncClient, api: httpx.AsyncClient, opened_other_account: Account
) -> None:
    await customer_api.post(
        f"/api/v1/accounts/{opened_other_account.id}/withdrawals",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    response = await api.get(f"/api/v1/accounts/{opened_other_account.id}")  # as the admin
    assert response.json()["balance"] == {"amount": "100.00", "currency": "USD"}


@MONEY_PATHS
async def test_money_operation_on_unknown_account_returns_404_account_not_found(
    api: httpx.AsyncClient, path: str
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{UNKNOWN_ID}/{path}",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=404, code="account_not_found")
    assert response.json()["detail"] == f"Account {UNKNOWN_ID} not found"


@MONEY_PATHS
async def test_money_operation_on_closed_account_returns_409_account_closed(
    api: httpx.AsyncClient, bank: Bank, opened_account: Account, path: str
) -> None:
    await close_client_of(bank, opened_account)

    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=409, code="account_closed")


@MONEY_PATHS
async def test_money_operation_in_another_currency_returns_422_currency_mismatch(
    api: httpx.AsyncClient, opened_account: Account, path: str
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": "10.00", "currency": "EUR"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="currency_mismatch")


@MONEY_PATHS
@pytest.mark.parametrize(
    ("amount", "detail"),
    [
        ("0.00", "Invalid amount 0.00 USD: must be positive"),
        ("-5.00", "Invalid amount -5.00 USD: must be positive"),
        ("10.001", "Invalid amount 10.001: more than 2 decimal places"),
        (
            "1000000000000000.00",
            "Invalid amount 1000000000000000.00: exceeds the maximum of 999999999999999.99",
        ),
    ],
    ids=["zero", "negative", "three-decimals", "above-maximum"],
)
async def test_money_operation_with_invalid_amount_returns_422_invalid_amount(
    api: httpx.AsyncClient, opened_account: Account, path: str, amount: str, detail: str
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": amount, "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="invalid_amount")
    assert response.json()["detail"] == detail  # the domain's message, unchanged


async def test_deposit_above_maximum_balance_returns_422_invalid_amount(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    client = await add_client(bank, "Ann Smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("999999999999999.99"), performed_by=TEST_USER_ID
    )

    response = await api.post(
        f"/api/v1/accounts/{account.id}/deposits",
        json={"amount": "0.01", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="invalid_amount")


async def test_withdraw_more_than_balance_returns_409_insufficient_funds(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/withdrawals",
        json={"amount": "100.01", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=409, code="insufficient_funds")


@MONEY_PATHS
@pytest.mark.parametrize(
    "amount",
    [10.5, "abc", "1e5", "\u0661\u0660"],
    ids=["json-number", "text", "exponent", "arabic-indic"],
)
async def test_money_operation_with_malformed_amount_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, path: str, amount: object
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": amount, "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "amount"]


@MONEY_PATHS
async def test_money_operation_with_unknown_field_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, path: str
) -> None:
    response = await api.post(
        f"/api/v1/accounts/{opened_account.id}/{path}",
        json={"amount": "10.00", "currency": "USD", "amonut": "5.00"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "amonut"]


# Statements (CR 10). FIXED_TIME is 2026-01-15T09:30:00Z: every entry the fixed clock stamps.


async def test_statement_returns_the_full_history_with_totals(
    api: httpx.AsyncClient, bank: Bank, admin: User, opened_account: Account
) -> None:
    await bank.deposit(opened_account.id, usd("50.00"), actor=admin)
    await bank.withdraw(opened_account.id, usd("30.00"), actor=admin)

    response = await api.get(f"/api/v1/accounts/{opened_account.id}/statement")

    assert response.status_code == 200
    body = response.json()
    assert body["account"] == {
        "id": str(opened_account.id),
        "client_id": str(opened_account.client_id),
        "currency": "USD",
        "status": "OPEN",
        "balance": {"amount": "120.00", "currency": "USD"},
    }
    assert body["start"] is None
    assert body["end"] is None
    assert body["opening_balance"] == {"amount": "0.00", "currency": "USD"}
    # Oldest first: the opening deposit, then the deposit and the withdrawal.
    assert [(t["type"], t["amount"]["amount"]) for t in body["transactions"]] == [
        ("DEPOSIT", "100.00"),
        ("DEPOSIT", "50.00"),
        ("WITHDRAWAL", "30.00"),
    ]
    assert body["total_in"] == {"amount": "150.00", "currency": "USD"}
    assert body["total_out"] == {"amount": "30.00", "currency": "USD"}
    assert body["closing_balance"] == {"amount": "120.00", "currency": "USD"}


async def test_statement_after_the_last_transaction_has_only_an_opening_balance(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement",
        params={"from": "2026-01-15T09:31:00Z"},  # one minute after FIXED_TIME
    )

    assert response.status_code == 200
    body = response.json()
    assert body["transactions"] == []
    assert body["opening_balance"] == {"amount": "100.00", "currency": "USD"}
    assert body["closing_balance"] == body["opening_balance"]


async def test_statement_accepts_bounds_in_any_time_zone(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    # FIXED_TIME in UTC+1. params= encodes the "+"; typed raw into a URL it would be a space.
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement",
        params={"from": "2026-01-15T10:30:00+01:00"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["start"] == "2026-01-15T09:30:00Z"  # converted to UTC
    assert len(body["transactions"]) == 1  # the opening deposit at FIXED_TIME: start is included


async def test_statement_with_equal_bounds_is_empty(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement",
        params={"from": "2026-01-15T09:30:00Z", "to": "2026-01-15T09:30:00Z"},
    )

    assert response.status_code == 200
    assert response.json()["transactions"] == []


async def test_statement_of_unknown_account_returns_404_account_not_found(
    api: httpx.AsyncClient,
) -> None:
    response = await api.get(f"/api/v1/accounts/{UNKNOWN_ID}/statement")

    assert_problem(response, status=404, code="account_not_found")


# The bound tests use a real account: with an unknown one, Bank would report the account first,
# and the tests could no longer tell whether the schema rejected the bound.


@pytest.mark.parametrize(
    ("name", "value"),
    [("from", "2026-01-01T00:00:00"), ("to", "2026-01-01T00:00:00"), ("from", "2026-01-01")],
    ids=["naive-from", "naive-to", "date-only"],
)
async def test_statement_with_naive_bound_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, name: str, value: str
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement", params={name: value}
    )

    assert_problem(response, status=422, code="validation_error")
    error = response.json()["errors"][0]
    assert error["loc"] == ["query", name]
    assert error["type"] == "timezone_aware"


@pytest.mark.parametrize("value", ["yesterday", ""], ids=["text", "empty"])
async def test_statement_with_malformed_bound_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, value: str
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement", params={"from": value}
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["query", "from"]


@pytest.mark.parametrize(
    ("name", "value"),
    [("from", "0001-01-01T00:00:00+01:00"), ("to", "9999-12-31T23:59:59-01:00")],
    ids=["before-year-1", "after-year-9999"],
)
async def test_statement_with_bound_outside_the_utc_range_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, name: str, value: str
) -> None:
    # Valid and timezone-aware, but with no UTC equivalent between the years 1 and 9999.
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement", params={name: value}
    )

    assert_problem(response, status=422, code="validation_error")
    error = response.json()["errors"][0]
    assert error["loc"] == ["query", name]
    assert error["type"] == "value_error"


async def test_statement_with_from_after_to_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement",
        params={"from": "2026-02-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
    )

    assert_problem(response, status=422, code="validation_error")
    error = response.json()["errors"][0]
    assert error["type"] == "value_error"
    assert "from must not be after to" in error["msg"]  # Pydantic adds a "Value error, " prefix


# ?start= is rejected too: the parameter names are from / to, never the Python field names.
@pytest.mark.parametrize("name", ["form", "start"])
async def test_statement_with_unknown_query_parameter_returns_422_validation_error(
    api: httpx.AsyncClient, opened_account: Account, name: str
) -> None:
    response = await api.get(
        f"/api/v1/accounts/{opened_account.id}/statement",
        params={name: "2026-01-01T00:00:00Z"},
    )

    assert_problem(response, status=422, code="validation_error")
    error = response.json()["errors"][0]
    assert error["loc"] == ["query", name]
    assert error["type"] == "extra_forbidden"


# Closing an account (CR 14): admins only, and only at a zero balance.


@pytest.fixture
async def empty_account(bank: Bank) -> Account:
    """Ann Smith's USD account at 0.00, opened through ``bank``: ready to be closed."""
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    return await bank.open_account(client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID)


async def test_close_account_returns_200_with_the_closed_account(
    api: httpx.AsyncClient, empty_account: Account
) -> None:
    response = await api.post(f"/api/v1/accounts/{empty_account.id}/close")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(empty_account.id),
        "client_id": str(empty_account.client_id),
        "currency": "USD",
        "status": "CLOSED",
        "balance": {"amount": "0.00", "currency": "USD"},
    }


async def test_close_account_with_money_returns_409_account_not_empty(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(f"/api/v1/accounts/{opened_account.id}/close")

    assert_problem(response, status=409, code="account_not_empty")
    assert response.json()["detail"] == (
        f"Account {opened_account.id} still holds 100.00 USD; only an empty account can be closed"
    )
    still_open = await api.get(f"/api/v1/accounts/{opened_account.id}")
    assert still_open.json()["status"] == "OPEN"


async def test_close_closed_account_returns_409_account_closed(
    api: httpx.AsyncClient, empty_account: Account
) -> None:
    await api.post(f"/api/v1/accounts/{empty_account.id}/close")

    response = await api.post(f"/api/v1/accounts/{empty_account.id}/close")

    assert_problem(response, status=409, code="account_closed")


async def test_close_unknown_account_returns_404_account_not_found(api: httpx.AsyncClient) -> None:
    response = await api.post(f"/api/v1/accounts/{UNKNOWN_ID}/close")

    assert_problem(response, status=404, code="account_not_found")


async def test_close_account_with_malformed_id_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/accounts/not-a-uuid/close")

    assert_problem(response, status=422, code="validation_error")


async def test_deposit_after_close_returns_409_account_closed(
    api: httpx.AsyncClient, empty_account: Account
) -> None:
    await api.post(f"/api/v1/accounts/{empty_account.id}/close")

    response = await api.post(
        f"/api/v1/accounts/{empty_account.id}/deposits",
        json={"amount": "10.00", "currency": "USD"},
        headers=idempotency_header(),
    )

    assert_problem(response, status=409, code="account_closed")


async def test_customer_closing_own_account_returns_403_forbidden(
    customer_api: httpx.AsyncClient, bank: Bank, admin: User, opened_account: Account
) -> None:
    await bank.withdraw(opened_account.id, usd("100.00"), actor=admin)  # empty: only the role fails

    response = await customer_api.post(f"/api/v1/accounts/{opened_account.id}/close")

    assert_problem(response, status=403, code="forbidden")
    assert (await bank.get_account(opened_account.id, actor=admin)).status is AccountStatus.OPEN


async def test_close_account_records_the_logged_in_admin(
    api: httpx.AsyncClient, bank: Bank, admin: User, empty_account: Account
) -> None:
    await api.post(f"/api/v1/accounts/{empty_account.id}/close")

    closed, *_ = (await bank.audit_log()).entries
    assert closed.action is AuditAction.ACCOUNT_CLOSED
    assert closed.target_id == empty_account.id
    assert closed.performed_by == admin.id
