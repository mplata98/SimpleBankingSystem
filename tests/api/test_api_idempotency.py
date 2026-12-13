"""Tests for the Idempotency-Key header of the three money routes (CR 12, api/idempotency.py).

The rules themselves (replay, reuse, expiry, the claim) are tested in tests/test_bank.py; these
tests pin the HTTP contract: the header is required and validated, a retry gets the original
response, and a reused key is a 422 problem.
"""

import asyncio
from typing import Final
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from banking.account import Account
from banking.api.dependencies import get_bank
from banking.bank import Bank
from banking.idempotency import MAX_IDEMPOTENCY_KEY_LENGTH
from banking.in_memory import InMemoryStorage
from banking.unit_of_work import UnitOfWorkFactory
from helpers import YieldingUnitOfWork, assert_problem, fixed_clock, idempotency_header

KEY: Final = "6b1f0c52-9a7e-4d3b-8f21-0c4e5a6d7b89"  # a placeholder UUID, as clients would send

ROUTES: Final = ("deposit", "withdraw", "transfer")
MONEY_ROUTES = pytest.mark.parametrize("route", ROUTES)


def money_request(
    route: str,
    account_id: UUID,
    other_id: UUID,
    *,
    amount: str = "10.00",
    currency: str = "USD",
    title: str | None = None,
) -> tuple[str, dict[str, str | None]]:
    """The path and JSON body of one money request on ``account_id``.

    A transfer sends from ``account_id`` to ``other_id``; the other routes ignore ``other_id``.
    """
    money = {"amount": amount, "currency": currency}
    if route == "transfer":
        ids = {"from_account_id": str(account_id), "to_account_id": str(other_id)}
        return "/api/v1/transfers", ids | money | {"title": title}
    path = "deposits" if route == "deposit" else "withdrawals"
    return f"/api/v1/accounts/{account_id}/{path}", dict(money)


async def ledger_length(new_uow: UnitOfWorkFactory, account_id: UUID) -> int:
    async with new_uow() as uow:
        return len(await uow.transactions.list_by_account(account_id))


# The header: required, and validated before any business rule runs.


@MONEY_ROUTES
async def test_money_route_without_idempotency_key_returns_422_validation_error(
    api: httpx.AsyncClient,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    route: str,
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id)

    response = await api.post(path, json=body)

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"] == [
        {"loc": ["header", "Idempotency-Key"], "msg": "Field required", "type": "missing"}
    ]
    assert await ledger_length(new_uow, opened_account.id) == 1  # nothing moved


@MONEY_ROUTES
# All as bytes: httpx encodes a str header value as ASCII, so the non-ASCII key could not be
# sent as a str (the client would fail first). Starlette decodes header bytes as Latin-1, so the
# server sees "klucz-Å¼".
@pytest.mark.parametrize(
    "key",
    [b"", b"x" * (MAX_IDEMPOTENCY_KEY_LENGTH + 1), b"a b", "klucz-ż".encode()],
    ids=["empty", "too-long", "space", "non-ascii"],
)
async def test_money_route_with_malformed_idempotency_key_returns_422_validation_error(
    api: httpx.AsyncClient,
    opened_account: Account,
    opened_other_account: Account,
    route: str,
    key: bytes,
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id)

    response = await api.post(path, json=body, headers={b"Idempotency-Key": key})

    assert_problem(response, status=422, code="validation_error")
    errors = response.json()["errors"]
    assert [error["loc"] for error in errors] == [["header", "Idempotency-Key"]]
    assert "klucz" not in response.text  # the key is never echoed back


@MONEY_ROUTES
async def test_money_route_accepts_a_255_character_key(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account, route: str
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id)

    response = await api.post(
        path, json=body, headers=idempotency_header("x" * MAX_IDEMPOTENCY_KEY_LENGTH)
    )

    assert response.status_code == 201


@MONEY_ROUTES
async def test_anonymous_money_request_without_idempotency_key_returns_401(
    anonymous_api: httpx.AsyncClient,
    opened_account: Account,
    opened_other_account: Account,
    route: str,
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id)

    response = await anonymous_api.post(path, json=body)

    # Dependencies (the token) run before validation: a 401, never a 422.
    assert_problem(response, status=401, code="not_authenticated")


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/accounts/{account_id}/deposits",
        "/api/v1/accounts/{account_id}/withdrawals",
        "/api/v1/transfers",
    ],
)
def test_money_routes_document_a_required_idempotency_key_header(app: FastAPI, path: str) -> None:
    operation = app.openapi()["paths"][path]["post"]

    [header] = [p for p in operation["parameters"] if p["in"] == "header"]
    assert header["name"] == "Idempotency-Key"
    assert header["required"] is True
    assert header["schema"]["maxLength"] == MAX_IDEMPOTENCY_KEY_LENGTH
    assert header["schema"]["pattern"] == "^[!-~]{1,255}$"
    assert "idempotency_key_reused" in operation["responses"]["422"]["description"]
    assert "idempotency_key_in_use" in operation["responses"]["409"]["description"]


# Retries: the original response, and no money moves again.


@MONEY_ROUTES
async def test_retry_with_same_key_and_body_returns_the_original_response(
    api: httpx.AsyncClient,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    route: str,
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id)
    original = await api.post(path, json=body, headers=idempotency_header(KEY))

    retry = await api.post(path, json=body, headers=idempotency_header(KEY))

    assert original.status_code == retry.status_code == 201
    assert retry.json() == original.json()
    assert await ledger_length(new_uow, opened_account.id) == 2  # the opening deposit + one
    account = (await api.get(f"/api/v1/accounts/{opened_account.id}")).json()
    assert account["balance"] == original.json()["balance_after"]


async def test_retry_with_amount_written_differently_returns_the_original_response(
    api: httpx.AsyncClient, new_uow: UnitOfWorkFactory, opened_account: Account
) -> None:
    path = f"/api/v1/accounts/{opened_account.id}/deposits"
    original = await api.post(
        path, json={"amount": "10.5", "currency": "USD"}, headers=idempotency_header(KEY)
    )

    # Another spelling of the same amount, and the fields in another order.
    retry = await api.post(
        path, json={"currency": "USD", "amount": "10.50"}, headers=idempotency_header(KEY)
    )

    assert retry.status_code == 201
    assert retry.json() == original.json()
    assert await ledger_length(new_uow, opened_account.id) == 2


async def test_retry_returns_the_original_even_if_the_operation_would_now_fail(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    path = f"/api/v1/accounts/{opened_account.id}/withdrawals"
    body = {"amount": "100.00", "currency": "USD"}
    original = await api.post(path, json=body, headers=idempotency_header(KEY))

    # The balance is now 0.00, so running it again would be insufficient_funds.
    retry = await api.post(path, json=body, headers=idempotency_header(KEY))

    assert retry.status_code == 201
    assert retry.json() == original.json()
    account = (await api.get(f"/api/v1/accounts/{opened_account.id}")).json()
    assert account["balance"] == {"amount": "0.00", "currency": "USD"}


# A reused key: the same key with a different request.


@pytest.mark.parametrize(
    ("route", "changes", "second_route"),
    [
        ("deposit", {"amount": "10.01"}, "deposit"),
        ("deposit", {"currency": "EUR"}, "deposit"),
        ("deposit", {"other_account": True}, "deposit"),
        ("deposit", {}, "withdraw"),
        ("transfer", {"title": "Rent for May"}, "transfer"),
    ],
    ids=["other-amount", "other-currency", "other-account", "other-route", "other-title"],
)
async def test_same_key_with_different_body_returns_422_idempotency_key_reused(
    api: httpx.AsyncClient,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    route: str,
    changes: dict[str, object],
    second_route: str,
) -> None:
    path, body = money_request(route, opened_account.id, opened_other_account.id, title="Rent")
    await api.post(path, json=body, headers=idempotency_header(KEY))
    account_id, other_id = (
        (opened_other_account.id, opened_account.id)
        if changes.get("other_account")
        else (opened_account.id, opened_other_account.id)
    )
    second_path, second_body = money_request(
        second_route,
        account_id,
        other_id,
        amount=str(changes.get("amount", "10.00")),
        currency=str(changes.get("currency", "USD")),
        title=str(changes.get("title", "Rent")),
    )

    response = await api.post(second_path, json=second_body, headers=idempotency_header(KEY))

    assert_problem(response, status=422, code="idempotency_key_reused")
    assert KEY not in response.text
    assert await ledger_length(new_uow, opened_account.id) == 2
    assert await ledger_length(new_uow, opened_other_account.id) == (
        2 if route == "transfer" else 1
    )


async def test_same_key_from_admin_and_customer_both_return_201(
    api: httpx.AsyncClient, customer_api: httpx.AsyncClient, opened_account: Account
) -> None:
    path = f"/api/v1/accounts/{opened_account.id}/deposits"
    body = {"amount": "10.00", "currency": "USD"}

    by_admin = await api.post(path, json=body, headers=idempotency_header(KEY))
    by_customer = await customer_api.post(path, json=body, headers=idempotency_header(KEY))

    # Keys are per user: two different operations, not a replay.
    assert by_admin.status_code == by_customer.status_code == 201
    assert by_admin.json()["id"] != by_customer.json()["id"]
    assert by_customer.json()["balance_after"] == {"amount": "120.00", "currency": "USD"}


# Concurrency over HTTP. The exact counts are pinned in test_bank.py, where the interleaving is
# deterministic; here the HTTP stack adds scheduling the test doesn't control, so the test
# checks only the guarantee: money moves at most once, and every answer is a 201 or a 409.


async def test_concurrent_requests_with_one_key_deposit_once(
    app: FastAPI,
    api: httpx.AsyncClient,
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
) -> None:
    racing_bank = Bank(new_uow=lambda: YieldingUnitOfWork(storage), clock=fixed_clock)
    app.dependency_overrides[get_bank] = lambda: racing_bank
    path = f"/api/v1/accounts/{opened_account.id}/deposits"
    body = {"amount": "10.00", "currency": "USD"}

    async with asyncio.timeout(1):
        responses = await asyncio.gather(
            *(api.post(path, json=body, headers=idempotency_header(KEY)) for _ in range(5))
        )

    statuses = [response.status_code for response in responses]
    created = [response.json() for response in responses if response.status_code == 201]
    assert set(statuses) <= {201, 409}
    assert created  # at least one went through
    assert created == [created[0]] * len(created)  # any later 201 is a replay
    assert await ledger_length(new_uow, opened_account.id) == 2
