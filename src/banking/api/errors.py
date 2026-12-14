"""Every error response, in one place: RFC 9457 problem details (application/problem+json).

Domain exceptions, FastAPI's own errors and unexpected bugs all become a ``Problem`` body with a
stable ``code``. The codes are documented in docs/project/api-errors.md.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from banking.api.schemas.problems import ErrorCode, FieldError, Problem
from banking.api.security import INVALID_CREDENTIALS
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

PROBLEM_JSON: Final = "application/problem+json"

PROBLEM_TYPE_PREFIX: Final = "/problems/"
"""A problem's ``type`` is this prefix plus its code: a relative URI reference (RFC 9457 §3.1.1).

It names the code's section in api-errors.md; it is an identifier, not a link to fetch. Change
this one constant to switch to an absolute URL later.
"""


@dataclass(frozen=True, slots=True)
class ProblemType:
    """The fixed parts of a problem type that we choose: HTTP status and short title."""

    status: HTTPStatus
    title: str


PROBLEM_TYPES: Final[Mapping[ErrorCode, ProblemType]] = {
    ErrorCode.VALIDATION_ERROR: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "Request validation failed"
    ),
    ErrorCode.INTERNAL_ERROR: ProblemType(
        HTTPStatus.INTERNAL_SERVER_ERROR, "Internal server error"
    ),
    ErrorCode.CLIENT_NOT_FOUND: ProblemType(HTTPStatus.NOT_FOUND, "Client not found"),
    ErrorCode.ACCOUNT_NOT_FOUND: ProblemType(HTTPStatus.NOT_FOUND, "Account not found"),
    ErrorCode.INSUFFICIENT_FUNDS: ProblemType(HTTPStatus.CONFLICT, "Insufficient funds"),
    ErrorCode.ACCOUNT_CLOSED: ProblemType(HTTPStatus.CONFLICT, "Account closed"),
    ErrorCode.INVALID_AMOUNT: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid amount"),
    ErrorCode.CURRENCY_MISMATCH: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Currency mismatch"),
    ErrorCode.INVALID_CLIENT_NAME: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid client name"
    ),
    ErrorCode.INVALID_TRANSFER_TITLE: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid transfer title"
    ),
    ErrorCode.SAME_ACCOUNT_TRANSFER: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "Same account transfer"
    ),
    ErrorCode.NOT_AUTHENTICATED: ProblemType(HTTPStatus.UNAUTHORIZED, "Not authenticated"),
    ErrorCode.FORBIDDEN: ProblemType(HTTPStatus.FORBIDDEN, "Forbidden"),
    ErrorCode.INVALID_USERNAME: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid username"),
    ErrorCode.USERNAME_TAKEN: ProblemType(HTTPStatus.CONFLICT, "Username taken"),
    ErrorCode.IDEMPOTENCY_KEY_REUSED: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "Idempotency key reused"
    ),
    ErrorCode.IDEMPOTENCY_KEY_IN_USE: ProblemType(HTTPStatus.CONFLICT, "Idempotency key in use"),
    ErrorCode.TRANSACTION_NOT_FOUND: ProblemType(HTTPStatus.NOT_FOUND, "Transaction not found"),
    ErrorCode.ACCOUNT_NOT_EMPTY: ProblemType(HTTPStatus.CONFLICT, "Account not empty"),
    ErrorCode.CLIENT_CLOSED: ProblemType(HTTPStatus.CONFLICT, "Client closed"),
    ErrorCode.CLIENT_NOT_CLOSED: ProblemType(HTTPStatus.CONFLICT, "Client not closed"),
    ErrorCode.CLIENT_ANONYMISED: ProblemType(HTTPStatus.CONFLICT, "Client anonymised"),
}
"""Codes whose status and title we choose.

422 is spelled UNPROCESSABLE_ENTITY: its newer name UNPROCESSABLE_CONTENT only exists from
Python 3.13. Titles are ours rather than HTTPStatus phrases, which differ between versions.
"""

FRAMEWORK_ERROR_CODES: Final = frozenset(
    {ErrorCode.ROUTE_NOT_FOUND, ErrorCode.METHOD_NOT_ALLOWED, ErrorCode.HTTP_ERROR}
)
"""Codes that keep the framework's status, so they are not in PROBLEM_TYPES.

Every ErrorCode is in exactly one of the two (a test checks it).
"""

_HTTP_ERROR_CODES: Final[Mapping[int, ErrorCode]] = {
    HTTPStatus.NOT_FOUND: ErrorCode.ROUTE_NOT_FOUND,
    HTTPStatus.METHOD_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
}
"""The code of a framework HTTPException by status; any other status is HTTP_ERROR."""

DOMAIN_ERROR_CODES: Final[Mapping[type[BankingError], ErrorCode]] = {
    ClientNotFoundError: ErrorCode.CLIENT_NOT_FOUND,
    AccountNotFoundError: ErrorCode.ACCOUNT_NOT_FOUND,
    InsufficientFundsError: ErrorCode.INSUFFICIENT_FUNDS,
    AccountClosedError: ErrorCode.ACCOUNT_CLOSED,
    InvalidAmountError: ErrorCode.INVALID_AMOUNT,
    CurrencyMismatchError: ErrorCode.CURRENCY_MISMATCH,
    InvalidClientNameError: ErrorCode.INVALID_CLIENT_NAME,
    InvalidTransferTitleError: ErrorCode.INVALID_TRANSFER_TITLE,
    SameAccountTransferError: ErrorCode.SAME_ACCOUNT_TRANSFER,
    AuthenticationError: ErrorCode.NOT_AUTHENTICATED,
    # A safe fallback: get_current_user and authenticate catch it first and raise
    # AuthenticationError, so an unknown user never becomes a 404 that confirms a guess.
    UserNotFoundError: ErrorCode.NOT_AUTHENTICATED,
    PermissionDeniedError: ErrorCode.FORBIDDEN,
    InvalidUsernameError: ErrorCode.INVALID_USERNAME,
    UsernameTakenError: ErrorCode.USERNAME_TAKEN,
    IdempotencyKeyReusedError: ErrorCode.IDEMPOTENCY_KEY_REUSED,
    IdempotencyKeyInUseError: ErrorCode.IDEMPOTENCY_KEY_IN_USE,
    # No request reaches it today: a record and its transaction are committed together.
    TransactionNotFoundError: ErrorCode.TRANSACTION_NOT_FOUND,
    AccountNotEmptyError: ErrorCode.ACCOUNT_NOT_EMPTY,
    ClientClosedError: ErrorCode.CLIENT_CLOSED,
    ClientNotClosedError: ErrorCode.CLIENT_NOT_CLOSED,
    ClientAnonymisedError: ErrorCode.CLIENT_ANONYMISED,
}
"""The code of each domain exception (exact class; a test checks that every subclass is here)."""

DOMAIN_ERROR_DETAILS: Final[Mapping[type[BankingError], str]] = {
    # UserNotFoundError's message can hold a user ID. get_current_user and authenticate catch
    # it, so no request reaches this today; if one ever does, its 401 reads like any other.
    UserNotFoundError: INVALID_CREDENTIALS,
}
"""A fixed detail for the few exceptions whose message must not reach a client."""

PROBLEM_HEADERS: Final[Mapping[ErrorCode, Mapping[str, str]]] = {
    # RFC 6750 §3: a 401 from a resource protected by bearer tokens names the scheme.
    ErrorCode.NOT_AUTHENTICATED: {"WWW-Authenticate": "Bearer"},
}
"""Extra response headers for a code; most codes have none."""


class ProblemResponse(JSONResponse):
    """A JSON response labelled application/problem+json (RFC 9457)."""

    media_type = PROBLEM_JSON


def register_exception_handlers(app: FastAPI) -> None:
    """Turn every error into a problem response: domain errors, FastAPI's own, and bugs."""

    # Starlette looks a handler up along type(exc).__mro__, so this one handler catches every
    # BankingError subclass. Routes never raise HTTPException: they raise a domain error.
    @app.exception_handler(BankingError)
    async def handle_banking_error(request: Request, exc: BankingError) -> ProblemResponse:
        # The domain's messages hold no personal data (only IDs and amounts), so they are the
        # detail, except for the few with a fixed one. An unmapped subclass raises KeyError
        # here, which becomes a 500.
        detail = DOMAIN_ERROR_DETAILS.get(type(exc), str(exc))
        return _known_problem(DOMAIN_ERROR_CODES[type(exc)], detail)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> ProblemResponse:
        errors = [
            FieldError(loc=list(e["loc"]), msg=e["msg"], type=e["type"]) for e in exc.errors()
        ]
        return _known_problem(
            ErrorCode.VALIDATION_ERROR, "The request is not valid; see errors.", errors=errors
        )

    # Starlette's HTTPException, not FastAPI's subclass: the router raises Starlette's for an
    # unknown route (404) and a wrong method (405), and a handler only matches its class or a
    # subclass of it.
    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> ProblemResponse:
        status = exc.status_code
        code = _HTTP_ERROR_CODES.get(status, ErrorCode.HTTP_ERROR)
        match code:
            case ErrorCode.ROUTE_NOT_FOUND:
                detail = f"No route matches {request.url.path}"
            case ErrorCode.METHOD_NOT_ALLOWED:
                detail = f"Method {request.method} is not allowed for {request.url.path}"
            case _:
                detail = exc.detail
        # Unusual codes such as 499 are not HTTPStatus members, so they get a generic title.
        title = HTTPStatus(status).phrase if status in HTTPStatus else "Error"
        # exc.headers keeps the 405's Allow header.
        return _problem_response(
            status=status, code=code, title=title, detail=detail, headers=exc.headers
        )

    # A handler for Exception runs in Starlette's ServerErrorMiddleware, outside the handlers
    # above, so it never swallows a domain error. That middleware sends this response and then
    # re-raises the exception, so the server still logs the traceback: the bug is not hidden.
    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> ProblemResponse:
        # Never str(exc): it may hold internals.
        return _known_problem(ErrorCode.INTERNAL_ERROR, "An unexpected error occurred.")


def _known_problem(
    code: ErrorCode, detail: str, *, errors: list[FieldError] | None = None
) -> ProblemResponse:
    """Build the problem response for a code in PROBLEM_TYPES."""
    problem_type = PROBLEM_TYPES[code]
    return _problem_response(
        status=problem_type.status,
        code=code,
        title=problem_type.title,
        detail=detail,
        headers=PROBLEM_HEADERS.get(code),
        errors=errors,
    )


def _problem_response(
    *,
    status: int,
    code: ErrorCode,
    title: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
    errors: list[FieldError] | None = None,
) -> ProblemResponse:
    """Build a problem response; the one place a problem body is made."""
    problem = Problem(
        type=f"{PROBLEM_TYPE_PREFIX}{code}",
        title=title,
        status=status,
        detail=detail,
        code=code,
        errors=errors,
    )
    # exclude_none drops "errors" from every problem that isn't a validation error.
    content = problem.model_dump(mode="json", exclude_none=True)
    return ProblemResponse(status_code=status, content=content, headers=headers)


def problem_responses(*codes: ErrorCode) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses=`` for a route: one entry per status, with the codes it can return.

    Takes codes from PROBLEM_TYPES (framework codes have no fixed status). The return type is
    FastAPI's own type for ``responses=``; its values are free-form OpenAPI, hence ``Any``.
    """
    codes_by_status: defaultdict[int, list[ErrorCode]] = defaultdict(list)
    for code in codes:
        codes_by_status[PROBLEM_TYPES[code].status].append(code)
    return {
        status: {"model": Problem, "description": _describe(status_codes)}
        for status, status_codes in codes_by_status.items()
    }


def _describe(codes: list[ErrorCode]) -> str:
    """The OpenAPI description of one status: its codes and titles, shown at /docs."""
    listed = ", ".join(f"`{code}` ({PROBLEM_TYPES[code].title})" for code in codes)
    return f"Problem response. Codes: {listed}. See docs/project/api-errors.md."


def use_problem_media_type(openapi_schema: dict[str, Any]) -> None:
    """Move every 4xx/5xx response body in the OpenAPI document to application/problem+json.

    FastAPI documents a ``model=`` response under the route's media type, application/json.
    The move is blind, which is safe because every error response is a Problem (a test checks
    that FastAPI's own HTTPValidationError never appears).
    """
    for path_item in openapi_schema["paths"].values():
        for operation in path_item.values():
            for status, response in operation["responses"].items():
                if status.startswith(("4", "5")) and "content" in response:
                    response["content"] = {PROBLEM_JSON: response["content"]["application/json"]}
