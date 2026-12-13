"""Tests for the app factory: lifespan, route table and the served OpenAPI document."""

from typing import Any

import httpx
from fastapi import FastAPI

from banking.bank import Bank

PROBLEM_CONTENT: dict[str, Any] = {
    "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
}


async def test_lifespan_creates_a_bank(app: FastAPI) -> None:
    async with app.router.lifespan_context(app):
        assert isinstance(app.state.bank, Bank)


def test_api_routes_are_exactly_the_documented_endpoints(app: FastAPI) -> None:
    # Read from the OpenAPI document: FastAPI 0.168 keeps included routers in private objects,
    # so app.routes has no public list of them. /docs and /openapi.json are not in "paths".
    paths = app.openapi()["paths"]

    routes = {(method.upper(), path) for path, operations in paths.items() for method in operations}

    assert routes == {
        ("POST", "/api/v1/clients"),
        ("GET", "/api/v1/clients"),
        ("GET", "/api/v1/clients/{client_id}"),
        ("PATCH", "/api/v1/clients/{client_id}"),
        ("POST", "/api/v1/clients/{client_id}/accounts"),
        ("GET", "/api/v1/accounts/{account_id}"),
        ("POST", "/api/v1/accounts/{account_id}/deposits"),
        ("POST", "/api/v1/accounts/{account_id}/withdrawals"),
        ("GET", "/api/v1/accounts/{account_id}/statement"),
        ("POST", "/api/v1/transfers"),
        ("GET", "/api/v1/admin/balances"),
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
