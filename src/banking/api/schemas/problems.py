"""The error contract: RFC 9457 problem details and our stable error codes."""

from enum import StrEnum

from pydantic import BaseModel


class ErrorCode(StrEnum):
    """Stable, machine-readable reasons for an error response.

    Each code is documented in docs/project/api-errors.md. Clients should branch on ``code``,
    never on ``title`` or ``detail``, which are for people and may change.
    """

    # Framework errors: raised by FastAPI or Starlette, before or around our routes.
    ROUTE_NOT_FOUND = "route_not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    HTTP_ERROR = "http_error"
    VALIDATION_ERROR = "validation_error"
    INTERNAL_ERROR = "internal_error"
    # Domain errors: one per BankingError subclass.
    CLIENT_NOT_FOUND = "client_not_found"
    ACCOUNT_NOT_FOUND = "account_not_found"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    ACCOUNT_CLOSED = "account_closed"
    INVALID_AMOUNT = "invalid_amount"
    CURRENCY_MISMATCH = "currency_mismatch"
    INVALID_CLIENT_NAME = "invalid_client_name"
    INVALID_TRANSFER_TITLE = "invalid_transfer_title"
    SAME_ACCOUNT_TRANSFER = "same_account_transfer"
    # Users and logins (CR 11).
    NOT_AUTHENTICATED = "not_authenticated"
    FORBIDDEN = "forbidden"
    INVALID_USERNAME = "invalid_username"
    USERNAME_TAKEN = "username_taken"
    # Idempotency keys and the ledger (CR 12).
    IDEMPOTENCY_KEY_REUSED = "idempotency_key_reused"
    IDEMPOTENCY_KEY_IN_USE = "idempotency_key_in_use"
    TRANSACTION_NOT_FOUND = "transaction_not_found"
    # Closing accounts and clients (CR 14).
    ACCOUNT_NOT_EMPTY = "account_not_empty"
    CLIENT_CLOSED = "client_closed"
    # Hard close (CR 15).
    CLIENT_NOT_CLOSED = "client_not_closed"
    CLIENT_ANONYMISED = "client_anonymised"


class FieldError(BaseModel):
    """One request validation problem: where (loc), what (msg) and Pydantic's error type.

    Pydantic's ``input`` and ``ctx`` are left out on purpose: ``input`` echoes what the caller
    sent (names are personal data), and ``ctx`` may hold values that are not JSON.
    """

    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """An RFC 9457 problem details body, plus our stable ``code``."""

    # A field named `type` only shadows the builtin inside this class body, which is harmless.
    type: str  # relative URI reference "/problems/<code>"; each code is documented in api-errors.md
    title: str
    status: int
    detail: str
    code: ErrorCode
    errors: list[FieldError] | None = None  # validation_error only; left out of the JSON otherwise
