"""Routes under /accounts: get an account, deposit, withdraw and read its statement."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from banking.api.dependencies import BankDep
from banking.api.errors import problem_responses
from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.money import MoneyIn
from banking.api.schemas.problems import ErrorCode
from banking.api.schemas.statements import StatementOut, StatementQuery
from banking.api.schemas.transactions import TransactionOut
from banking.money import Money
from banking.transaction import SYSTEM_USER_ID

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get(
    "/{account_id}",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_account(account_id: UUID, bank: BankDep) -> AccountOut:
    """Return one account with its balance."""
    return AccountOut.from_domain(await bank.get_account(account_id))


# Money routes parse the amount with Money.parse (input conversion, as in open_account), so a
# malformed amount is a 422 before the account is looked up. Until CR 11 adds logged-in users,
# the system user performs every operation.


@router.post(
    "/{account_id}/deposits",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.INVALID_AMOUNT,
        ErrorCode.CURRENCY_MISMATCH,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def deposit(account_id: UUID, body: MoneyIn, bank: BankDep) -> TransactionOut:
    """Add money to the account; returns the DEPOSIT transaction."""
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.deposit(account_id, money, performed_by=SYSTEM_USER_ID)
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
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def withdraw(account_id: UUID, body: MoneyIn, bank: BankDep) -> TransactionOut:
    """Take money out of the account; returns the WITHDRAWAL transaction."""
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.withdraw(account_id, money, performed_by=SYSTEM_USER_ID)
    return TransactionOut.from_domain(transaction)


@router.get(
    "/{account_id}/statement",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_statement(
    account_id: UUID, period: Annotated[StatementQuery, Query()], bank: BankDep
) -> StatementOut:
    """Return the account's statement for [from, to); the full history without bounds."""
    # Query() makes FastAPI fill the model from the query string (?from=...&to=...).
    statement = await bank.statement(account_id, start=period.start, end=period.end)
    return StatementOut.from_domain(statement)
