"""Routes under /accounts: get an account, deposit, withdraw, read its statement, close it.

Open to every logged-in user, except closing (admins only). Bank checks that the user may
operate the account (an admin any, a customer only their own); "not yours" is the same 404 as
"not found".
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from banking.api.dependencies import AdminDep, BankDep, CurrentUserDep
from banking.api.errors import problem_responses
from banking.api.idempotency import IdempotencyKeyHeader
from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.money import MoneyIn
from banking.api.schemas.problems import ErrorCode
from banking.api.schemas.statements import StatementOut, StatementQuery
from banking.api.schemas.transactions import TransactionOut
from banking.money import Money

router = APIRouter(
    prefix="/accounts",
    tags=["accounts"],
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED),  # every route needs a token
)


@router.get(
    "/{account_id}",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_account(account_id: UUID, bank: BankDep, user: CurrentUserDep) -> AccountOut:
    """Return one account with its balance."""
    return AccountOut.from_domain(await bank.get_account(account_id, actor=user))


# Money routes parse the amount with Money.parse (input conversion, as in open_account), so a
# malformed amount is a 422 before the account is looked up. The logged-in user is the actor:
# Bank checks their access and records their ID as performed_by. The Idempotency-Key header is
# required (CR 12) and passed to Bank, which replays a retry instead of moving money again.


@router.post(
    "/{account_id}/deposits",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.INVALID_AMOUNT,
        ErrorCode.CURRENCY_MISMATCH,
        ErrorCode.IDEMPOTENCY_KEY_REUSED,
        ErrorCode.IDEMPOTENCY_KEY_IN_USE,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def deposit(
    account_id: UUID,
    body: MoneyIn,
    bank: BankDep,
    user: CurrentUserDep,
    idempotency_key: IdempotencyKeyHeader,
) -> TransactionOut:
    """Add money to the account; returns the DEPOSIT transaction (or, on a retry, the same one)."""
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.deposit(account_id, money, actor=user, idempotency_key=idempotency_key)
    return TransactionOut.from_domain(transaction)


@router.post(
    "/{account_id}/withdrawals",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.INVALID_AMOUNT,
        ErrorCode.CURRENCY_MISMATCH,
        ErrorCode.INSUFFICIENT_FUNDS,
        ErrorCode.IDEMPOTENCY_KEY_REUSED,
        ErrorCode.IDEMPOTENCY_KEY_IN_USE,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def withdraw(
    account_id: UUID,
    body: MoneyIn,
    bank: BankDep,
    user: CurrentUserDep,
    idempotency_key: IdempotencyKeyHeader,
) -> TransactionOut:
    """Take money out of the account; returns the WITHDRAWAL transaction (or the same one)."""
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.withdraw(
        account_id, money, actor=user, idempotency_key=idempotency_key
    )
    return TransactionOut.from_domain(transaction)


@router.get(
    "/{account_id}/statement",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_statement(
    account_id: UUID,
    period: Annotated[StatementQuery, Query()],
    bank: BankDep,
    user: CurrentUserDep,
) -> StatementOut:
    """Return the account's statement for [from, to); the full history without bounds."""
    # Query() makes FastAPI fill the model from the query string (?from=...&to=...).
    statement = await bank.statement(account_id, actor=user, start=period.start, end=period.end)
    return StatementOut.from_domain(statement)


@router.post(
    "/{account_id}/close",
    responses=problem_responses(
        ErrorCode.FORBIDDEN,
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.ACCOUNT_NOT_EMPTY,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def close_account(account_id: UUID, bank: BankDep, admin: AdminDep) -> AccountOut:
    """Close an empty account (admins only); its history stays readable."""
    # AdminDep on this one route: the /accounts router is open to customers, so the role is
    # checked here. FastAPI resolves it before the path parameter, so a customer gets a 403.
    account = await bank.close_account(account_id, performed_by=admin.id)
    return AccountOut.from_domain(account)
