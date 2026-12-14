"""Tests for the app factory: lifespan, route table and the served OpenAPI document."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from banking.bank import Bank
from helpers import TEST_PASSWORD, TEST_SECRET_KEY, UNKNOWN_ID, assert_problem

PROBLEM_CONTENT: dict[str, Any] = {
    "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
}


@pytest.mark.usefixtures("clean_environment")
async def test_lifespan_creates_a_bank(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    # The lifespan reads its settings from the environment (the overrides don't apply to it).
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)

    async with app.router.lifespan_context(app):
        assert isinstance(app.state.bank, Bank)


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
