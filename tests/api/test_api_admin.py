"""Tests for the /admin routes (routes/admin.py): GET /admin/balances and GET /admin/audit-log."""

from decimal import Decimal

import httpx
import pytest

from banking.account import Account
from banking.bank import Bank
from banking.money import Currency, Money
from banking.user import User
from helpers import (
    TEST_PASSWORD_HASH,
    TEST_USER_ID,
    add_client,
    assert_problem,
    idempotency_header,
    usd,
)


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


# The audit log (CR 13). The `opened_account` / `customer` fixtures log CLIENT_CREATED and
# ACCOUNT_OPENED entries, and the `admin` fixture logs none: tests that pin exact JSON use only
# `api` and arrange their own entries.

AUDIT_LOG = "/api/v1/admin/audit-log"


async def add_three_entries(bank: Bank) -> None:
    """CLIENT_CREATED, ACCOUNT_OPENED, CLIENT_RENAMED, in that order, all at FIXED_TIME."""
    client = await add_client(bank, "Ann Smith")
    await bank.open_account(client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID)
    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)


async def test_audit_log_returns_admin_actions_newest_first(
    api: httpx.AsyncClient, bank: Bank, admin: User
) -> None:
    client = await bank.create_client(
        "Ann Smith",
        username="ann.smith",
        password_hash=TEST_PASSWORD_HASH,
        performed_by=admin.id,
    )
    account = await bank.open_account(client.id, Currency.USD, usd("100.00"), performed_by=admin.id)
    user = await bank.get_user_by_username("ann.smith")
    opened, created = (await bank.audit_log()).entries  # for the random entry IDs

    response = await api.get(AUDIT_LOG)

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": str(opened.id),
                "timestamp": "2026-01-15T09:30:00Z",  # FIXED_TIME; equal: the later-stored first
                "performed_by": str(admin.id),
                "action": "ACCOUNT_OPENED",
                "target_id": str(account.id),
                "details": {"client_id": str(client.id), "currency": "USD"},
            },
            {
                "id": str(created.id),
                "timestamp": "2026-01-15T09:30:00Z",
                "performed_by": str(admin.id),
                "action": "CLIENT_CREATED",
                "target_id": str(client.id),
                "details": {"user_id": str(user.id)},
            },
        ],
        "total": 2,
        "limit": 50,
        "offset": 0,
    }


async def test_audit_log_paginates_with_limit_and_offset(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    await add_three_entries(bank)

    response = await api.get(AUDIT_LOG, params={"limit": 1, "offset": 1})

    assert response.status_code == 200
    body = response.json()
    assert [item["action"] for item in body["items"]] == ["ACCOUNT_OPENED"]
    assert (body["total"], body["limit"], body["offset"]) == (3, 1, 1)


async def test_audit_log_defaults_to_limit_50_and_offset_0(api: httpx.AsyncClient) -> None:
    response = await api.get(AUDIT_LOG)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


async def test_audit_log_with_offset_past_the_end_returns_no_items_and_the_total(
    api: httpx.AsyncClient, bank: Bank
) -> None:
    await add_three_entries(bank)

    response = await api.get(AUDIT_LOG, params={"offset": 5})

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 3, "limit": 50, "offset": 5}


@pytest.mark.parametrize(
    ("name", "value"),
    [("limit", "0"), ("limit", "101"), ("limit", "abc"), ("offset", "-1")],
    ids=["limit-0", "limit-101", "limit-abc", "offset-negative"],
)
async def test_audit_log_with_invalid_page_returns_422_validation_error(
    api: httpx.AsyncClient, name: str, value: str
) -> None:
    response = await api.get(AUDIT_LOG, params={name: value})

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["query", name]


async def test_audit_log_with_unknown_parameter_returns_422_validation_error(
    api: httpx.AsyncClient,
) -> None:
    # A typo must not silently fall back to the default page.
    response = await api.get(AUDIT_LOG, params={"limt": "5"})

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["query", "limt"]


async def test_money_requests_add_no_audit_entries(
    api: httpx.AsyncClient, opened_account: Account, opened_other_account: Account
) -> None:
    before = (await api.get(AUDIT_LOG)).json()
    money = {"amount": "10.00", "currency": "USD"}
    transfer = {
        "from_account_id": str(opened_account.id),
        "to_account_id": str(opened_other_account.id),
    } | money

    deposit = await api.post(
        f"/api/v1/accounts/{opened_account.id}/deposits", json=money, headers=idempotency_header()
    )
    withdrawal = await api.post(
        f"/api/v1/accounts/{opened_account.id}/withdrawals",
        json=money,
        headers=idempotency_header(),
    )
    transferred = await api.post("/api/v1/transfers", json=transfer, headers=idempotency_header())

    assert [deposit.status_code, withdrawal.status_code, transferred.status_code] == [201] * 3
    assert before["total"] == 4  # the fixtures' two CLIENT_CREATED and two ACCOUNT_OPENED
    assert (await api.get(AUDIT_LOG)).json() == before
