"""Tests for the app factory: lifespan, route table and the served OpenAPI document."""

import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from banking.api.main import create_app
from banking.api.security import hash_password
from banking.bank import Bank
from banking.user import PasswordHash, Role, User
from helpers import (
    TEST_PASSWORD,
    TEST_SECRET_KEY,
    UNKNOWN_ID,
    add_client,
    assert_problem,
    sqlite_url,
)

PROBLEM_CONTENT: dict[str, Any] = {
    "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
}


# The lifespan reads its settings from the environment (the `app` fixture's overrides don't
# apply to it), so these tests start from clean_environment: no developer .env, and in
# particular no BANKING_DATABASE_URL, may reach them. It also makes tmp_path the working
# directory, so even a relative database URL would land there.


@pytest.fixture
def lifespan_environment(clean_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The variables the lifespan needs, set to the test placeholders; storage in memory."""
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)


@pytest.fixture
def database_environment(
    lifespan_environment: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As lifespan_environment, plus BANKING_DATABASE_URL: a SQLite file under tmp_path."""
    monkeypatch.setenv("BANKING_DATABASE_URL", sqlite_url(tmp_path / "bank.db"))


async def start_and_add_client(name: str, *, username: str) -> None:
    """Run the app once (a server start and stop) and create a client with a login meanwhile."""
    app = create_app()
    async with app.router.lifespan_context(app):
        bank: Bank = app.state.bank
        await add_client(bank, name, username=username)


async def start_and_find(username: str) -> User:
    """Run the app once and return the stored user with this username."""
    app = create_app()  # a new app per start: what a restarted server builds
    async with app.router.lifespan_context(app):
        bank: Bank = app.state.bank
        return await bank.get_user_by_username(username)


async def start_and_list_client_names() -> list[str]:
    """Run the app once and return the names of the stored clients."""
    app = create_app()
    async with app.router.lifespan_context(app):
        bank: Bank = app.state.bank
        return [client.name for client in await bank.list_clients()]


@pytest.mark.usefixtures("lifespan_environment")
async def test_lifespan_without_database_url_uses_memory(tmp_path: Path) -> None:
    await start_and_add_client("Ann Smith", username="ann.smith")

    after_restart = await start_and_list_client_names()

    assert after_restart == []  # in memory: a restart starts empty, as before CR 16
    assert list(tmp_path.iterdir()) == []  # and no database file was written


@pytest.mark.usefixtures("lifespan_environment")
async def test_lifespan_creates_a_bank() -> None:
    app = create_app()

    async with app.router.lifespan_context(app):
        assert isinstance(app.state.bank, Bank)


@pytest.mark.usefixtures("database_environment")
async def test_lifespan_with_database_url_keeps_data_across_restarts() -> None:
    await start_and_add_client("Ann Smith", username="ann.smith")

    after_restart = await start_and_list_client_names()

    assert after_restart == ["Ann Smith"]


@pytest.mark.usefixtures("database_environment")
async def test_lifespan_closes_the_database_at_shutdown(tmp_path: Path) -> None:
    app = create_app()

    async with app.router.lifespan_context(app):
        wal_while_running = (tmp_path / "bank.db-wal").exists()

    # SQLite removes the WAL file when the last connection closes, so after shutdown it is
    # gone only if the lifespan disposed the engine (closed every pooled connection).
    assert wal_while_running
    assert not (tmp_path / "bank.db-wal").exists()


@pytest.mark.usefixtures("database_environment")
async def test_lifespan_restart_keeps_the_existing_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await start_and_find("admin")
    # A changed password setting does not rotate an existing admin's password ("ensure").
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", "another-password-0000")

    second = await start_and_find("admin")

    assert first.role is Role.ADMIN
    assert (second.id, second.password_hash) == (first.id, first.password_hash)


@pytest.mark.usefixtures("database_environment")
async def test_lifespan_restart_does_not_hash_the_admin_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await start_and_find("admin")  # the first start creates the admin (and hashes)
    calls: list[str] = []

    def counting_hash(password: str) -> PasswordHash:
        calls.append("hash")
        return hash_password(password)  # the real function: only the counting is added

    # Patch the name main.py looks up: it imported hash_password into its own namespace.
    # (The dummy hash of warm_up() is computed in security.py and is not counted.)
    monkeypatch.setattr("banking.api.main.hash_password", counting_hash)

    await start_and_find("admin")

    assert calls == []


@pytest.mark.usefixtures("database_environment")
async def test_lifespan_refuses_an_admin_username_held_by_a_customer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await start_and_add_client("Ann Smith", username="ann.smith")
    monkeypatch.setenv("BANKING_ADMIN_USERNAME", "ann.smith")

    with pytest.raises(RuntimeError, match=re.escape("belongs to a customer")) as raised:
        await start_and_find("ann.smith")

    assert "ann.smith" not in str(raised.value)  # usernames are personal data


def test_api_routes_are_exactly_the_documented_endpoints(app: FastAPI) -> None:
    # Read from the OpenAPI document: FastAPI 0.168 keeps included routers in private objects,
    # so app.routes has no public list of them. /docs and /openapi.json are not in "paths".
    paths = app.openapi()["paths"]

    routes = {(method.upper(), path) for path, operations in paths.items() for method in operations}

    assert routes == {
        ("POST", "/api/v1/auth/token"),
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/me/accounts"),
        ("POST", "/api/v1/clients"),
        ("GET", "/api/v1/clients"),
        ("GET", "/api/v1/clients/{client_id}"),
        ("PATCH", "/api/v1/clients/{client_id}"),
        ("POST", "/api/v1/clients/{client_id}/accounts"),
        ("POST", "/api/v1/clients/{client_id}/close"),
        ("POST", "/api/v1/clients/{client_id}/anonymise"),
        ("GET", "/api/v1/accounts/{account_id}"),
        ("POST", "/api/v1/accounts/{account_id}/deposits"),
        ("POST", "/api/v1/accounts/{account_id}/withdrawals"),
        ("GET", "/api/v1/accounts/{account_id}/statement"),
        ("POST", "/api/v1/accounts/{account_id}/close"),
        ("POST", "/api/v1/transfers"),
        ("GET", "/api/v1/admin/balances"),
        ("GET", "/api/v1/admin/audit-log"),
    }


async def test_openapi_error_responses_are_problem_json(api: httpx.AsyncClient) -> None:
    document = (await api.get("/openapi.json")).json()

    error_contents = [
        response["content"]
        for path_item in document["paths"].values()
        for operation in path_item.values()
        for status, response in operation["responses"].items()
        if status.startswith(("4", "5"))
    ]

    assert error_contents  # the document does list error responses
    assert error_contents == [PROBLEM_CONTENT] * len(error_contents)


async def test_openapi_lists_error_codes_per_route(api: httpx.AsyncClient) -> None:
    document = (await api.get("/openapi.json")).json()

    responses = document["paths"]["/api/v1/clients/{client_id}"]["get"]["responses"]

    assert "client_not_found" in responses["404"]["description"]
    assert "validation_error" in responses["422"]["description"]
    assert "internal_error" in responses["500"]["description"]  # app-wide


async def test_openapi_has_no_fastapi_default_error_schemas(api: httpx.AsyncClient) -> None:
    # FastAPI adds HTTPValidationError only for a route that has parameters or a body and does
    # not declare its own 422; relabelling that schema as a problem would be a lie.
    document = (await api.get("/openapi.json")).json()

    assert "HTTPValidationError" not in document["components"]["schemas"]


# Authentication and roles (CR 11).

LOGIN = ("POST", "/api/v1/auth/token")


async def test_every_route_except_login_requires_a_token(
    app: FastAPI, anonymous_api: httpx.AsyncClient
) -> None:
    # Walks the OpenAPI document, so a route added later is covered without editing this test.
    # No token and no body: the token is checked before the body, so every answer is a 401.
    paths = app.openapi()["paths"]
    routes = {
        (method.upper(), path.format(client_id=UNKNOWN_ID, account_id=UNKNOWN_ID))
        for path, operations in paths.items()
        for method in operations
    } - {LOGIN}

    statuses = {route: (await anonymous_api.request(*route)).status_code for route in routes}

    assert statuses == dict.fromkeys(routes, 401)


def test_openapi_protects_every_route_except_login(app: FastAPI) -> None:
    paths = app.openapi()["paths"]

    unprotected = {
        (method.upper(), path)
        for path, operations in paths.items()
        for method, operation in operations.items()
        if not operation.get("security")
    }

    # The security entry is what gives /docs its padlocks and the Authorize button.
    assert unprotected == {LOGIN}


def test_oauth2_token_url_is_the_login_route(app: FastAPI) -> None:
    schemes = app.openapi()["components"]["securitySchemes"]

    assert schemes == {
        "OAuth2PasswordBearer": {
            "type": "oauth2",
            "flows": {"password": {"scopes": {}, "tokenUrl": "/api/v1/auth/token"}},
        }
    }


ADMIN_ROUTES = pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "POST",
            "/api/v1/clients",
            {"name": "Ben Jones", "username": "ben.jones", "password": TEST_PASSWORD},
        ),
        ("GET", "/api/v1/clients", None),
        ("GET", f"/api/v1/clients/{UNKNOWN_ID}", None),
        ("PATCH", f"/api/v1/clients/{UNKNOWN_ID}", {"name": "Ben Jones"}),
        ("POST", f"/api/v1/clients/{UNKNOWN_ID}/accounts", {"currency": "USD"}),
        ("POST", f"/api/v1/clients/{UNKNOWN_ID}/close", None),
        ("POST", f"/api/v1/clients/{UNKNOWN_ID}/anonymise", None),
        ("POST", f"/api/v1/accounts/{UNKNOWN_ID}/close", None),
        ("GET", "/api/v1/admin/balances", None),
        ("GET", "/api/v1/admin/audit-log", None),
    ],
    ids=[
        "create-client",
        "list-clients",
        "get-client",
        "rename-client",
        "open-account",
        "close-client",
        "anonymise-client",
        "close-account",
        "balances-report",
        "audit-log",
    ],
)


@ADMIN_ROUTES
async def test_admin_endpoint_called_by_customer_returns_403_forbidden(
    customer_api: httpx.AsyncClient, method: str, path: str, body: dict[str, str] | None
) -> None:
    response = await customer_api.request(method, path, json=body)

    assert_problem(response, status=403, code="forbidden")
    assert response.json()["detail"] == "This action requires the ADMIN role"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v1/clients", {"nmae": 42}),
        ("GET", "/api/v1/admin/audit-log?limit=0", None),
        # The /accounts router is open to customers; the close route checks the role itself.
        ("POST", "/api/v1/accounts/not-a-uuid/close", None),
    ],
    ids=["create-client-body", "audit-log-query", "close-account-path"],
)
async def test_admin_endpoint_called_by_customer_with_invalid_input_returns_403_not_422(
    customer_api: httpx.AsyncClient, method: str, path: str, body: dict[str, int] | None
) -> None:
    # The role is checked before the body and the query: the schema of an admin endpoint is not
    # reported to people who may not call it.
    response = await customer_api.request(method, path, json=body)

    assert_problem(response, status=403, code="forbidden")


async def test_admin_endpoint_called_anonymously_with_invalid_body_returns_401_not_422(
    anonymous_api: httpx.AsyncClient,
) -> None:
    response = await anonymous_api.post("/api/v1/clients", json={"nmae": 42})

    assert_problem(response, status=401, code="not_authenticated")
