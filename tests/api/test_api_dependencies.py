"""Tests for api/dependencies.py: get_bank, get_settings, get_current_user and require_admin.

The token tests call small test-only routes added to the ``app`` fixture's app, so they check
the dependencies alone, whatever the real routes do.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from banking.account import Account
from banking.api.dependencies import AdminDep, CurrentUserDep
from banking.api.main import create_app
from banking.api.security import _dummy_hash
from banking.api.settings import Settings
from banking.bank import Bank
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User
from helpers import (
    FIXED_TIME,
    TEST_PASSWORD,
    TEST_PASSWORD_HASH,
    TEST_SECRET_KEY,
    TEST_USER_ID,
    assert_problem,
    bearer,
    idempotency_header,
)


@pytest.fixture
def protected_app(app: FastAPI) -> FastAPI:
    """The test app plus two test-only routes: one for any user, one for admins."""

    async def whoami(user: CurrentUserDep) -> dict[str, str]:
        return {"id": str(user.id), "role": user.role}

    async def admin_only(user: AdminDep) -> dict[str, str]:
        return {"id": str(user.id)}

    app.add_api_route("/test/whoami", whoami)
    app.add_api_route("/test/admin", admin_only)
    return app


# Each builds the Authorization header (or none) of one kind of bad request.
type _Headers = Callable[[UnitOfWorkFactory, Settings], Awaitable[dict[str, str]]]


def claims(**overrides: Any) -> dict[str, Any]:
    """Valid claims for a random (unstored) user, issued now; overrides replace or (with None)
    drop one."""
    now = datetime.now(UTC)
    valid = {"sub": "00000000-0000-4000-8000-000000000001", "iat": now}
    valid["exp"] = now + timedelta(minutes=30)
    merged = valid | overrides
    return {name: value for name, value in merged.items() if value is not None}


def signed(token_claims: dict[str, Any], algorithm: str = "HS256") -> dict[str, str]:
    """The header of a token with these claims, signed with the test key."""
    return {"Authorization": f"Bearer {jwt.encode(token_claims, TEST_SECRET_KEY, algorithm)}"}


async def stored_user_id(new_uow: UnitOfWorkFactory) -> str:
    """Store an active admin and return its ID as a token's ``sub``.

    The cases that break the token itself name a real user, so the only reason left to reject
    them is the broken part. With a random ID, every one of them would also fail as "unknown
    user", with the same detail, and would pass even if the check it targets were removed.
    """
    user = User(username="token.owner", password_hash=TEST_PASSWORD_HASH, role=Role.ADMIN)
    async with new_uow() as uow:
        await uow.users.add(user)
    return str(user.id)


async def no_header(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return {}


async def garbage(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return {"Authorization": "Bearer garbage"}


async def empty_token(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return {"Authorization": "Bearer "}


async def other_scheme(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return {"Authorization": "Basic placeholder"}  # another scheme: not a bearer token


async def wrong_key(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    token_claims = claims(sub=await stored_user_id(new_uow))
    token = jwt.encode(token_claims, "another-secret-key-" + "1" * 45, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


async def hs384(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    # The right key, but an algorithm we never accept: decoding pins ["HS256"].
    return signed(claims(sub=await stored_user_id(new_uow)), algorithm="HS384")


async def alg_none(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    # An unsigned token: the classic attack on code that trusts the token's own "alg" header.
    token = jwt.encode(claims(sub=await stored_user_id(new_uow)), None, algorithm="none")
    return {"Authorization": f"Bearer {token}"}


async def tampered_signature(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    token_claims = claims(sub=await stored_user_id(new_uow))
    return {"Authorization": signed(token_claims)["Authorization"] + "!!!!"}


async def expired(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    # Stamped at the tests' fixed 2026-01-15 clock: long expired by the real time.
    sub = await stored_user_id(new_uow)
    return signed(claims(sub=sub, iat=FIXED_TIME, exp=FIXED_TIME + timedelta(minutes=30)))


async def without_exp(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return signed(claims(sub=await stored_user_id(new_uow), exp=None))


async def non_uuid_sub(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    return signed(claims(sub="ann.smith"))


async def unknown_user(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    # A valid token whose user is not stored (claims() names a random ID).
    return signed(claims())


async def inactive_user(new_uow: UnitOfWorkFactory, settings: Settings) -> dict[str, str]:
    user = User(username="former.admin", password_hash=TEST_PASSWORD_HASH, role=Role.ADMIN)
    user.deactivate()  # an inactive admin: only a client's login is disabled through Bank
    async with new_uow() as uow:
        await uow.users.add(user)
    return bearer(user, settings)


@pytest.mark.parametrize(
    ("headers", "detail"),
    [
        (no_header, "Not authenticated"),
        (garbage, "Could not validate credentials"),
        (empty_token, "Not authenticated"),
        (other_scheme, "Not authenticated"),
        (wrong_key, "Could not validate credentials"),
        (hs384, "Could not validate credentials"),
        (alg_none, "Could not validate credentials"),
        (tampered_signature, "Could not validate credentials"),
        (expired, "Token has expired"),
        (without_exp, "Could not validate credentials"),
        (non_uuid_sub, "Could not validate credentials"),
        (unknown_user, "Could not validate credentials"),
        (inactive_user, "Could not validate credentials"),
    ],
    ids=[
        "none",
        "garbage",
        "empty",
        "other-scheme",
        "wrong-key",
        "HS384",
        "alg-none",
        "tampered-signature",
        "expired",
        "no-exp",
        "non-uuid-sub",
        "unknown-user",
        "inactive-user",
    ],
)
async def test_request_with_bad_token_returns_401_not_authenticated(
    protected_app: FastAPI,
    anonymous_api: httpx.AsyncClient,
    new_uow: UnitOfWorkFactory,
    settings: Settings,
    headers: _Headers,
    detail: str,
) -> None:
    response = await anonymous_api.get("/test/whoami", headers=await headers(new_uow, settings))

    assert_problem(response, status=401, code="not_authenticated")
    assert response.json()["detail"] == detail
    assert response.headers["www-authenticate"] == "Bearer"


async def test_valid_token_resolves_the_user(
    protected_app: FastAPI, customer_api: httpx.AsyncClient, customer: User
) -> None:
    response = await customer_api.get("/test/whoami")

    assert response.status_code == 200
    assert response.json() == {"id": str(customer.id), "role": "CUSTOMER"}


async def test_closed_clients_token_is_rejected_at_once(
    protected_app: FastAPI,
    customer_api: httpx.AsyncClient,
    bank: Bank,
    opened_account: Account,
) -> None:
    before = await customer_api.get("/test/whoami")  # the token works
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)

    # The same token, not yet expired: the user is re-read on every request, now inactive.
    response = await customer_api.get("/test/whoami")

    assert before.status_code == 200
    assert_problem(response, status=401, code="not_authenticated")
    assert response.json()["detail"] == "Could not validate credentials"


async def test_require_admin_returns_the_admin(
    protected_app: FastAPI, api: httpx.AsyncClient, admin: User
) -> None:
    response = await api.get("/test/admin")

    assert response.status_code == 200
    assert response.json() == {"id": str(admin.id)}


async def test_require_admin_rejects_a_customer_with_403_forbidden(
    protected_app: FastAPI, customer_api: httpx.AsyncClient
) -> None:
    response = await customer_api.get("/test/admin")

    assert_problem(response, status=403, code="forbidden")
    assert response.json()["detail"] == "This action requires the ADMIN role"
    assert "www-authenticate" not in response.headers


async def test_require_admin_without_token_returns_401_not_403(
    protected_app: FastAPI, anonymous_api: httpx.AsyncClient
) -> None:
    # Authentication comes first: require_admin depends on get_current_user.
    response = await anonymous_api.get("/test/admin")

    assert_problem(response, status=401, code="not_authenticated")


# The lifespan (api/main.py) is the composition root: these tests run it by hand, without the
# `app` fixture's overrides, so get_bank and get_settings serve what it created. They read the
# environment, so they start from clean_environment and set the BANKING_* variables themselves.


@pytest.fixture
def banking_environment(clean_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The variables the lifespan needs, set to the test placeholders."""
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_USERNAME", "root")
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)


async def log_in(api: httpx.AsyncClient, username: str, password: str) -> dict[str, str]:
    """Log in through the API and return the Authorization header."""
    response = await api.post(
        "/api/v1/auth/token", data={"username": username, "password": password}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.usefixtures("banking_environment")
async def test_lifespan_creates_the_admin_from_the_environment() -> None:
    app = create_app()  # not the `app` fixture: that one overrides get_bank and get_settings
    transport = httpx.ASGITransport(app=app)

    # ASGITransport doesn't run the lifespan, so the test runs it around the requests.
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as api,
    ):
        as_admin = await log_in(api, "root", TEST_PASSWORD)
        client = await api.post(
            "/api/v1/clients",
            json={"name": "Ann Smith", "username": "ann.smith", "password": TEST_PASSWORD},
            headers=as_admin,
        )
        account = await api.post(
            f"/api/v1/clients/{client.json()['id']}/accounts",
            json={"currency": "USD"},
            headers=as_admin,
        )
        as_ann = await log_in(api, "ann.smith", TEST_PASSWORD)
        deposit = await api.post(
            f"/api/v1/accounts/{account.json()['id']}/deposits",
            json={"amount": "10.00", "currency": "USD"},
            headers=as_ann | idempotency_header(),
        )

    assert client.status_code == account.status_code == deposit.status_code == 201
    assert deposit.json()["balance_after"] == {"amount": "10.00", "currency": "USD"}


@pytest.mark.usefixtures("clean_environment")
async def test_lifespan_without_secret_key_fails_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)  # but no BANKING_JWT_SECRET_KEY
    app = create_app()

    # Fail fast: a server without a signing key must not start at all.
    with pytest.raises(ValidationError, match="jwt_secret_key"):
        async with app.router.lifespan_context(app):
            pass  # pragma: no cover  (never reached)


@pytest.mark.usefixtures("banking_environment")
async def test_lifespan_warms_up_the_dummy_hash() -> None:
    _dummy_hash.cache_clear()  # the cache is process-wide: start from "not computed"
    app = create_app()

    async with app.router.lifespan_context(app):
        assert _dummy_hash.cache_info().currsize == 1


@pytest.mark.usefixtures("banking_environment")
async def test_lifespan_stores_the_settings_it_read() -> None:
    app = create_app()

    async with app.router.lifespan_context(app):
        settings: Settings = app.state.settings

    assert settings.admin_username == "root"
    assert settings.jwt_secret_key.get_secret_value() == TEST_SECRET_KEY
