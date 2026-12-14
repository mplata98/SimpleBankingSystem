"""Tests for POST /transfers (routes/transfers.py).

The sender is `opened_account` (Ann Smith), the receiver `opened_other_account` (Ben Jones);
both come from conftest and start with 100.00 USD.
"""

from uuid import UUID

import httpx
import pytest

from banking.account import Account
from banking.bank import Bank
from banking.transaction import MAX_TITLE_LENGTH, TransactionType
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import User
from helpers import UNKNOWN_ID, assert_problem, close_client_of, idempotency_header


def transfer_body(from_id: UUID, to_id: UUID, amount: str = "10.00") -> dict[str, str]:
    """A valid POST /transfers body in USD, without a title."""
    return {
        "from_account_id": str(from_id),
        "to_account_id": str(to_id),
        "amount": amount,
        "currency": "USD",
    }


async def test_transfer_returns_201_with_the_senders_transaction(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json={
            "from_account_id": str(opened_account.id),
            "to_account_id": str(opened_other_account.id),
            "amount": "30.00",
            "currency": "USD",
            "title": "Rent",
        },
        headers=idempotency_header(),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["account_id"] == str(opened_account.id)
    assert body["type"] == "TRANSFER_OUT"
    assert body["amount"] == {"amount": "30.00", "currency": "USD"}
    assert body["balance_after"] == {"amount": "70.00", "currency": "USD"}  # the sender's
    assert body["timestamp"] == "2026-01-15T09:30:00Z"
    assert body["title"] == "Rent"


async def test_transfer_id_links_to_the_receivers_entry(
    api: httpx.AsyncClient,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id),
        headers=idempotency_header(),
    )

    async with new_uow() as uow:
        receiver_ledger = await uow.transactions.list_by_account(opened_other_account.id)
    incoming = receiver_ledger[-1]
    assert incoming.type is TransactionType.TRANSFER_IN
    assert response.json()["transfer_id"] == str(incoming.transfer_id)


async def test_transfer_moves_money_between_the_accounts(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id, amount="30.00"),
        headers=idempotency_header(),
    )

    sender = (await api.get(f"/api/v1/accounts/{opened_account.id}")).json()
    receiver = (await api.get(f"/api/v1/accounts/{opened_other_account.id}")).json()
    assert sender["balance"] == {"amount": "70.00", "currency": "USD"}
    assert receiver["balance"] == {"amount": "130.00", "currency": "USD"}


@pytest.mark.parametrize("title", [{}, {"title": None}], ids=["left-out", "null"])
async def test_transfer_without_title_has_null_title(
    api: httpx.AsyncClient,
    opened_account: Account,
    opened_other_account: Account,
    title: dict[str, None],
) -> None:
    body = transfer_body(opened_account.id, opened_other_account.id) | title

    response = await api.post("/api/v1/transfers", json=body, headers=idempotency_header())

    assert response.status_code == 201
    assert response.json()["title"] is None


async def test_transfer_response_shows_nothing_of_the_receiver(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id),
        headers=idempotency_header(),
    )

    body = response.json()
    # Exactly TransactionOut's fields: no names, no performed_by, no receiver entry or balance.
    assert set(body) == {
        "id",
        "account_id",
        "type",
        "amount",
        "balance_after",
        "timestamp",
        "transfer_id",
        "title",
    }
    assert body["account_id"] == str(opened_account.id)


async def test_transfer_to_same_account_returns_422_same_account_transfer(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_account.id),
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="same_account_transfer")


@pytest.mark.parametrize("side", ["sender", "receiver"])
async def test_transfer_with_unknown_account_returns_404_account_not_found(
    api: httpx.AsyncClient, opened_account: Account, side: str
) -> None:
    from_id, to_id = {
        "sender": (UNKNOWN_ID, opened_account.id),
        "receiver": (opened_account.id, UNKNOWN_ID),
    }[side]

    response = await api.post(
        "/api/v1/transfers", json=transfer_body(from_id, to_id), headers=idempotency_header()
    )

    assert_problem(response, status=404, code="account_not_found")
    assert response.json()["detail"] == f"Account {UNKNOWN_ID} not found"


@pytest.mark.parametrize(
    "title", ["", "   ", "x" * (MAX_TITLE_LENGTH + 1)], ids=["empty", "blank", "too-long"]
)
async def test_transfer_with_invalid_title_returns_422_invalid_transfer_title(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account, title: str
) -> None:
    body = transfer_body(opened_account.id, opened_other_account.id) | {"title": title}

    response = await api.post("/api/v1/transfers", json=body, headers=idempotency_header())

    assert_problem(response, status=422, code="invalid_transfer_title")


@pytest.mark.parametrize("side", ["sender", "receiver"])
async def test_transfer_with_closed_account_returns_409_account_closed(
    api: httpx.AsyncClient,
    bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    side: str,
) -> None:
    closed = {"sender": opened_account, "receiver": opened_other_account}[side]
    await close_client_of(bank, closed)

    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id),
        headers=idempotency_header(),
    )

    assert_problem(response, status=409, code="account_closed")
    assert response.json()["detail"] == f"Account {closed.id} is closed"


async def test_transfer_in_another_currency_returns_422_currency_mismatch(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    body = transfer_body(opened_account.id, opened_other_account.id) | {"currency": "EUR"}

    response = await api.post("/api/v1/transfers", json=body, headers=idempotency_header())

    assert_problem(response, status=422, code="currency_mismatch")


@pytest.mark.parametrize("amount", ["0.00", "-1.00", "10.001"])
async def test_transfer_with_invalid_amount_returns_422_invalid_amount(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account, amount: str
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id, amount=amount),
        headers=idempotency_header(),
    )

    assert_problem(response, status=422, code="invalid_amount")


async def test_transfer_more_than_balance_returns_409_insufficient_funds(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    response = await api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id, amount="100.01"),
        headers=idempotency_header(),
    )

    assert_problem(response, status=409, code="insufficient_funds")


# Schema errors are raised before Bank is called, so the IDs need not exist.
@pytest.mark.parametrize(
    ("body", "loc"),
    [
        (
            {"from_account_id": str(UNKNOWN_ID), "amount": "10.00", "currency": "USD"},
            ["body", "to_account_id"],
        ),
        (
            {
                "from_account_id": str(UNKNOWN_ID),
                "to_account_id": str(UNKNOWN_ID),
                "amount": 10.5,
                "currency": "USD",
            },
            ["body", "amount"],
        ),
        (
            {
                "from_account_id": str(UNKNOWN_ID),
                "to_account_id": str(UNKNOWN_ID),
                "amount": "10.00",
                "currency": "USD",
                "titel": "Rent",
            },
            ["body", "titel"],
        ),
        (
            {
                "from_account_id": "not-a-uuid",
                "to_account_id": str(UNKNOWN_ID),
                "amount": "10.00",
                "currency": "USD",
            },
            ["body", "from_account_id"],
        ),
    ],
    ids=["missing-receiver", "json-number-amount", "unknown-field", "malformed-uuid"],
)
async def test_transfer_with_malformed_body_returns_422_validation_error(
    api: httpx.AsyncClient, body: dict[str, object], loc: list[str]
) -> None:
    response = await api.post("/api/v1/transfers", json=body, headers=idempotency_header())

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == loc


# Ownership (CR 11). `customer_api` is Ann Smith (owner of `opened_account`); Ben Jones's
# `opened_other_account` is foreign to her. She may send *to* it, never *from* it.


async def test_customer_transfer_from_foreign_account_returns_the_same_404_as_an_unknown_account(
    customer_api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    foreign = await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_other_account.id, opened_account.id),
        headers=idempotency_header(),
    )
    unknown = await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(UNKNOWN_ID, opened_account.id),
        headers=idempotency_header(),
    )

    assert_problem(foreign, status=404, code="account_not_found")
    assert foreign.text == unknown.text.replace(str(UNKNOWN_ID), str(opened_other_account.id))


async def test_customer_transfer_to_foreign_account_returns_201(
    customer_api: httpx.AsyncClient,
    api: httpx.AsyncClient,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    response = await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id, amount="30.00"),
        headers=idempotency_header(),
    )

    assert response.status_code == 201
    receiver = (await api.get(f"/api/v1/accounts/{opened_other_account.id}")).json()
    assert receiver["balance"] == {"amount": "130.00", "currency": "USD"}


async def test_customer_transfer_to_foreign_closed_account_returns_409_account_closed(
    customer_api: httpx.AsyncClient,
    bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    # Ben Jones's client is closed; the customer acting is Ann Smith, whose login still works.
    await close_client_of(bank, opened_other_account)

    response = await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id),
        headers=idempotency_header(),
    )

    # Told on purpose (plan Q8): the sender needs to know why the transfer failed.
    assert_problem(response, status=409, code="account_closed")


async def test_customer_transfer_to_unknown_account_returns_404_account_not_found(
    customer_api: httpx.AsyncClient, opened_account: Account
) -> None:
    response = await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, UNKNOWN_ID),
        headers=idempotency_header(),
    )

    assert_problem(response, status=404, code="account_not_found")
    assert response.json()["detail"] == f"Account {UNKNOWN_ID} not found"


async def test_transfer_records_the_logged_in_user(
    customer_api: httpx.AsyncClient,
    bank: Bank,
    admin: User,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    await customer_api.post(
        "/api/v1/transfers",
        json=transfer_body(opened_account.id, opened_other_account.id),
        headers=idempotency_header(),
    )

    sender = await bank.statement(opened_account.id, actor=admin)
    receiver = await bank.statement(opened_other_account.id, actor=admin)
    assert sender.transactions[-1].performed_by == customer.id
    assert receiver.transactions[-1].performed_by == customer.id
