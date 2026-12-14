"""Tests for POST /auth/token (routes/auth.py): the OAuth2 password-flow login.

These tests log in for real (an Argon2 verify each). Other API tests mint their tokens with
create_access_token instead (helpers.bearer), which is much faster.
"""

import httpx
import jwt
import pytest

from banking.account import Account
from banking.api.settings import Settings
from banking.bank import Bank
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User
from helpers import (
    TEST_PASSWORD,
    TEST_PASSWORD_HASH,
    TEST_SECRET_KEY,
    TEST_USER_ID,
    add_client,
    assert_problem,
    bearer,
)

LOGIN = "/api/v1/auth/token"


def credentials(username: str = "ann.smith", password: str = TEST_PASSWORD) -> dict[str, str]:
    """The login form: OAuth2 sends it as application/x-www-form-urlencoded, not JSON."""
    return {"username": username, "password": password}


async def test_login_returns_a_bearer_token(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    response = await anonymous_api.post(LOGIN, data=credentials())

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 1800  # the settings' 30 minutes, in seconds
    assert response.headers["cache-control"] == "no-store"  # RFC 6749 §5.1: never cache tokens


async def test_login_token_expires_after_the_configured_minutes(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    response = await anonymous_api.post(LOGIN, data=credentials())

    # Decoded with the key and a pinned algorithm: the pattern to copy, never
    # verify_signature=False.
    claims = jwt.decode(response.json()["access_token"], TEST_SECRET_KEY, algorithms=["HS256"])
    assert claims["exp"] - claims["iat"] == 1800
    assert claims["sub"] == str(customer.id)


async def test_login_token_grants_access_to_me(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    token = (await anonymous_api.post(LOGIN, data=credentials())).json()["access_token"]

    response = await anonymous_api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["id"] == str(customer.id)


async def test_login_username_is_case_insensitive(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    response = await anonymous_api.post(LOGIN, data=credentials(username="Ann.Smith"))

    assert response.status_code == 200


async def test_login_with_wrong_password_returns_401_not_authenticated(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    response = await anonymous_api.post(LOGIN, data=credentials(password="wrong-password-0000"))

    assert_problem(response, status=401, code="not_authenticated")
    assert response.json()["detail"] == "Incorrect username or password"
    assert response.headers["www-authenticate"] == "Bearer"


async def test_login_with_unknown_username_returns_the_same_401_as_a_wrong_password(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    unknown = await anonymous_api.post(LOGIN, data=credentials(username="nobody"))
    wrong = await anonymous_api.post(LOGIN, data=credentials(password="wrong-password-0000"))

    # The whole body and the headers that matter: nothing tells which usernames exist.
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()
    assert unknown.headers["www-authenticate"] == wrong.headers["www-authenticate"]


@pytest.mark.parametrize(
    "username",
    ["a" * 200, "ann smith", "Kelvin"],
    ids=["too-long", "space", "kelvin-sign"],
)
async def test_login_with_malformed_username_returns_the_same_401_as_a_wrong_password(
    anonymous_api: httpx.AsyncClient, bank: Bank, username: str
) -> None:
    # "kelvin" exists: its KELVIN SIGN spelling lowercases to it, and must still not log in.
    await add_client(bank, "Kelvin Klein", username="kelvin")

    malformed = await anonymous_api.post(LOGIN, data=credentials(username=username))
    wrong = await anonymous_api.post(
        LOGIN, data=credentials(username="kelvin", password="wrong-password-0000")
    )

    assert malformed.status_code == 401
    assert malformed.json() == wrong.json()


async def test_login_with_empty_username_returns_422_validation_error(
    anonymous_api: httpx.AsyncClient,
) -> None:
    # FastAPI treats an empty form field as a missing one: a 422 before any lookup, which
    # says nothing about which usernames exist.
    response = await anonymous_api.post(LOGIN, data=credentials(username=""))

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"][0]["loc"] == ["body", "username"]


async def test_login_of_inactive_user_returns_401_not_authenticated(
    anonymous_api: httpx.AsyncClient, new_uow: UnitOfWorkFactory
) -> None:
    former = User(username="former.admin", password_hash=TEST_PASSWORD_HASH, role=Role.ADMIN)
    former.deactivate()  # an inactive admin: only a client's login is disabled through Bank
    async with new_uow() as uow:
        await uow.users.add(former)

    response = await anonymous_api.post(LOGIN, data=credentials(username="former.admin"))

    assert_problem(response, status=401, code="not_authenticated")
    assert response.json()["detail"] == "Incorrect username or password"  # as a wrong password


async def test_closed_clients_login_returns_401_like_a_wrong_password(
    anonymous_api: httpx.AsyncClient, bank: Bank, opened_account: Account
) -> None:
    wrong = await anonymous_api.post(LOGIN, data=credentials(password="wrong-password-0000"))
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)  # ann.smith's

    response = await anonymous_api.post(LOGIN, data=credentials())  # the right password

    assert_problem(response, status=401, code="not_authenticated")
    # The same answer as a wrong password: nothing tells the client is closed.
    assert response.json() == wrong.json()


async def test_anonymised_clients_login_still_returns_401_like_a_wrong_password(
    anonymous_api: httpx.AsyncClient, bank: Bank, opened_account: Account
) -> None:
    # A regression test: anonymising keeps CR 14's answer. It can't tell "deleted" from
    # "disabled" (both give this 401); the next test can.
    wrong = await anonymous_api.post(LOGIN, data=credentials(password="wrong-password-0000"))
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)
    await bank.anonymise_client(opened_account.client_id, performed_by=TEST_USER_ID)

    response = await anonymous_api.post(LOGIN, data=credentials())

    assert_problem(response, status=401, code="not_authenticated")
    assert response.json() == wrong.json()


async def test_old_token_and_password_fail_after_the_username_is_registered_again(
    api: httpx.AsyncClient,
    anonymous_api: httpx.AsyncClient,
    opened_account: Account,
    customer: User,
    settings: Settings,
) -> None:
    old_token = bearer(customer, settings)  # ann.smith's, minted before the hard close
    await api.post(f"/api/v1/clients/{opened_account.client_id}/close")
    await api.post(f"/api/v1/clients/{opened_account.client_id}/anonymise")
    new_password = "new-password-0000"

    # Only possible because the login was deleted: a disabled login keeps its username.
    registered = await api.post(
        "/api/v1/clients",
        json={"name": "Ann Smith", "username": "ann.smith", "password": new_password},
    )

    assert registered.status_code == 201
    # Tokens carry the user ID, never the username: the old one names a user that is gone.
    assert (await anonymous_api.get("/api/v1/me", headers=old_token)).status_code == 401
    old_login = await anonymous_api.post(LOGIN, data=credentials())  # TEST_PASSWORD
    assert_problem(old_login, status=401, code="not_authenticated")
    new_login = await anonymous_api.post(LOGIN, data=credentials(password=new_password))
    assert new_login.status_code == 200


async def test_login_without_password_returns_422_validation_error(
    anonymous_api: httpx.AsyncClient,
) -> None:
    response = await anonymous_api.post(LOGIN, data={"username": "ann.smith"})

    assert_problem(response, status=422, code="validation_error")
    errors = response.json()["errors"]
    assert errors == [{"loc": ["body", "password"], "msg": "Field required", "type": "missing"}]


async def test_login_with_wrong_password_does_not_echo_it(
    anonymous_api: httpx.AsyncClient, customer: User
) -> None:
    response = await anonymous_api.post(LOGIN, data=credentials(password="wrong-password-0000"))

    assert "wrong-password-0000" not in response.text
