"""Tests for the central error handling in api/errors.py: every error is a problem response."""

from pathlib import Path
from typing import Final
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from banking.api.errors import (
    DOMAIN_ERROR_CODES,
    FRAMEWORK_ERROR_CODES,
    PROBLEM_TYPE_PREFIX,
    PROBLEM_TYPES,
)
from banking.api.schemas.problems import ErrorCode
from banking.exceptions import (
    AccountClosedError,
    AccountNotEmptyError,
    AccountNotFoundError,
    AuthenticationError,
    BankingError,
    ClientAnonymisedError,
    ClientClosedError,
    ClientNotClosedError,
    ClientNotFoundError,
    CurrencyMismatchError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    InvalidUsernameError,
    PermissionDeniedError,
    SameAccountTransferError,
    TransactionNotFoundError,
    UsernameTakenError,
    UserNotFoundError,
)
from banking.money import Currency
from helpers import TEST_PASSWORD, assert_problem, usd

SOME_ID: Final = UUID("00000000-0000-4000-8000-000000000001")
API_ERRORS_PAGE: Final = Path(__file__).parents[2] / "docs" / "project" / "api-errors.md"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ClientNotFoundError(SOME_ID), 404, "client_not_found"),
        (AccountNotFoundError(SOME_ID), 404, "account_not_found"),
        (
            InsufficientFundsError(balance=usd("1.00"), requested=usd("2.00")),
            409,
            "insufficient_funds",
        ),
        (AccountClosedError(SOME_ID), 409, "account_closed"),
        (InvalidAmountError("abc", "not a number"), 422, "invalid_amount"),
        (CurrencyMismatchError(Currency.USD, Currency.EUR), 422, "currency_mismatch"),
        (InvalidClientNameError("must not be empty"), 422, "invalid_client_name"),
        (InvalidTransferTitleError("must not be empty"), 422, "invalid_transfer_title"),
        (SameAccountTransferError(SOME_ID), 422, "same_account_transfer"),
        (InvalidUsernameError("must be 3 to 32 characters"), 422, "invalid_username"),
        (UsernameTakenError(), 409, "username_taken"),
        (AuthenticationError("Not authenticated"), 401, "not_authenticated"),
        (PermissionDeniedError(), 403, "forbidden"),
        (IdempotencyKeyReusedError(), 422, "idempotency_key_reused"),
        (IdempotencyKeyInUseError(), 409, "idempotency_key_in_use"),
        (TransactionNotFoundError(SOME_ID), 404, "transaction_not_found"),
        (AccountNotEmptyError(SOME_ID, usd("1.00")), 409, "account_not_empty"),
        (ClientClosedError(SOME_ID), 409, "client_closed"),
        (ClientNotClosedError(SOME_ID), 409, "client_not_closed"),
        (ClientAnonymisedError(SOME_ID), 409, "client_anonymised"),
    ],
)
async def test_domain_error_maps_to_problem_response(
    app: FastAPI, api: httpx.AsyncClient, error: BankingError, status: int, code: str
) -> None:
    async def raise_error() -> None:  # a test-only route
        raise error

    app.add_api_route("/test/raise", raise_error)

    response = await api.get("/test/raise")

    assert_problem(response, status=status, code=code)
    body = response.json()
    assert body["detail"] == str(error)
    assert body["type"] == f"{PROBLEM_TYPE_PREFIX}{code}"
    assert "errors" not in body


async def test_unhandled_user_not_found_returns_401_without_the_user_id(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    # get_current_user and authenticate catch UserNotFoundError; this is the safety net if one
    # ever escapes. Its message holds the user ID, which must never reach a client.
    async def raise_error() -> None:  # a test-only route
        raise UserNotFoundError(SOME_ID)

    app.add_api_route("/test/raise", raise_error)

    response = await api.get("/test/raise")

    assert_problem(response, status=401, code="not_authenticated")
    assert response.json()["detail"] == "Could not validate credentials"
    assert str(SOME_ID) not in response.text


@pytest.mark.parametrize("error_class", BankingError.__subclasses__())
def test_every_banking_error_has_an_error_code(error_class: type[BankingError]) -> None:
    assert error_class in DOMAIN_ERROR_CODES


async def test_not_authenticated_problem_has_www_authenticate_header(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    async def raise_error() -> None:  # a test-only route
        raise AuthenticationError("Not authenticated")

    app.add_api_route("/test/raise", raise_error)

    response = await api.get("/test/raise")

    assert_problem(response, status=401, code="not_authenticated")
    # RFC 6750 §3: a 401 for a bearer-token resource names the scheme.
    assert response.headers["www-authenticate"] == "Bearer"


async def test_other_domain_problems_have_no_www_authenticate_header(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    async def raise_error() -> None:  # a test-only route
        raise PermissionDeniedError

    app.add_api_route("/test/raise", raise_error)

    response = await api.get("/test/raise")

    assert_problem(response, status=403, code="forbidden")
    assert "www-authenticate" not in response.headers


def test_every_error_code_has_exactly_one_status_source() -> None:
    assert set(PROBLEM_TYPES) | FRAMEWORK_ERROR_CODES == set(ErrorCode)
    assert set(PROBLEM_TYPES).isdisjoint(FRAMEWORK_ERROR_CODES)


async def test_unknown_route_returns_404_route_not_found(api: httpx.AsyncClient) -> None:
    response = await api.get("/api/v1/nothing-here")

    assert_problem(response, status=404, code="route_not_found")
    assert response.json()["detail"] == "No route matches /api/v1/nothing-here"


async def test_wrong_method_returns_405_method_not_allowed_with_allow_header(
    api: httpx.AsyncClient,
) -> None:
    response = await api.delete("/api/v1/clients")

    assert_problem(response, status=405, code="method_not_allowed")
    # Only present, not pinned: GET and POST /clients are two routes, and Starlette lists the
    # methods of the first route that matched the path.
    assert "allow" in response.headers


async def test_other_http_exception_returns_http_error_with_its_status(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    async def raise_http_exception() -> None:  # a test-only route
        raise HTTPException(status_code=400, detail="Bad thing")

    app.add_api_route("/test/raise", raise_http_exception)

    response = await api.get("/test/raise")

    # The title is not pinned: HTTPStatus phrases differ between Python versions.
    assert_problem(response, status=400, code="http_error")
    assert response.json()["detail"] == "Bad thing"


async def test_http_exception_with_unusual_status_gets_a_generic_title(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    async def raise_http_exception() -> None:  # a test-only route
        raise HTTPException(status_code=499, detail="Client closed request")

    app.add_api_route("/test/raise", raise_http_exception)

    response = await api.get("/test/raise")

    # 499 is not an HTTPStatus member, so there is no standard phrase to use.
    assert_problem(response, status=499, code="http_error")
    assert response.json()["title"] == "Error"


async def test_missing_field_returns_422_validation_error_with_errors(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post(
        "/api/v1/clients", json={"username": "ann.smith", "password": TEST_PASSWORD}
    )

    assert_problem(response, status=422, code="validation_error")
    assert response.json()["errors"] == [
        {"loc": ["body", "name"], "msg": "Field required", "type": "missing"}
    ]


async def test_validation_error_does_not_echo_the_input(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients", json={"name": 42})

    assert_problem(response, status=422, code="validation_error")
    errors = response.json()["errors"]
    assert errors  # at least one entry, so the next line checks something
    assert all("input" not in error for error in errors)


async def test_unexpected_error_returns_500_internal_error_without_details(app: FastAPI) -> None:
    async def raise_bug() -> None:  # a test-only route
        raise RuntimeError("internal detail")

    app.add_api_route("/test/raise", raise_bug)
    # By default ASGITransport re-raises the app's exception into the test; this client returns
    # the response instead, as a real server would after logging the traceback.
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
        response = await api.get("/test/raise")

    assert_problem(response, status=500, code="internal_error")
    assert "internal detail" not in response.text


@pytest.mark.parametrize("code", list(ErrorCode))
def test_every_error_code_is_documented(code: ErrorCode) -> None:
    page = API_ERRORS_PAGE.read_text(encoding="utf-8")

    # The heading's anchor is the code, which the problem type /problems/<code> names.
    assert f"### `{code}`" in page
