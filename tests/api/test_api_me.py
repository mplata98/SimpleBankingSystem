"""Tests for GET /me and GET /me/accounts (routes/me.py): the logged-in user's own view."""

from decimal import Decimal

import httpx

from banking.account import Account
from banking.bank import Bank
from banking.money import Currency, Money
from banking.user import User
from helpers import TEST_USER_ID


async def test_me_returns_the_customer_profile(
    customer_api: httpx.AsyncClient, customer: User
) -> None:
    response = await customer_api.get("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(customer.id),
        "username": "ann.smith",
        "role": "CUSTOMER",
        "client_id": str(customer.client_id),
    }


async def test_me_returns_the_admin_profile_without_client(
    api: httpx.AsyncClient, admin: User
) -> None:
    response = await api.get("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(admin.id),
        "username": "admin",
        "role": "ADMIN",
        "client_id": None,
    }


async def test_me_never_returns_the_password_hash(customer_api: httpx.AsyncClient) -> None:
    response = await customer_api.get("/api/v1/me")

    assert set(response.json()) == {"id", "username", "role", "client_id"}
    assert "$argon2" not in response.text


async def test_my_accounts_lists_only_my_accounts_in_opening_order(
    customer_api: httpx.AsyncClient,
    bank: Bank,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,  # Ben Jones's: must not be listed
) -> None:
    assert customer.client_id is not None  # a customer always has one; narrows the type
    eur = await bank.open_account(
        customer.client_id,
        Currency.EUR,
        Money(Decimal("5.00"), Currency.EUR),
        performed_by=TEST_USER_ID,
    )

    response = await customer_api.get("/api/v1/me/accounts")

    assert response.status_code == 200
    body = response.json()
    assert [account["id"] for account in body] == [str(opened_account.id), str(eur.id)]
    assert body[0]["balance"] == {"amount": "100.00", "currency": "USD"}


async def test_my_accounts_of_admin_is_empty(
    api: httpx.AsyncClient, opened_account: Account
) -> None:
    # An admin has no client, so no accounts of their own (they see others' through /clients).
    response = await api.get("/api/v1/me/accounts")

    assert response.status_code == 200
    assert response.json() == []
