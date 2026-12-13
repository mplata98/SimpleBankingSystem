"""Routes under /transfers: move money between two accounts."""

from fastapi import APIRouter, status

from banking.api.dependencies import BankDep, CurrentUserDep
from banking.api.errors import problem_responses
from banking.api.idempotency import IdempotencyKeyHeader
from banking.api.schemas.problems import ErrorCode
from banking.api.schemas.transactions import TransactionOut
from banking.api.schemas.transfers import TransferCreate
from banking.money import Money

router = APIRouter(
    prefix="/transfers",
    tags=["transfers"],
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED),
)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.SAME_ACCOUNT_TRANSFER,
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.INVALID_TRANSFER_TITLE,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.CURRENCY_MISMATCH,
        ErrorCode.INVALID_AMOUNT,
        ErrorCode.INSUFFICIENT_FUNDS,
        ErrorCode.IDEMPOTENCY_KEY_REUSED,
        ErrorCode.IDEMPOTENCY_KEY_IN_USE,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def create_transfer(
    body: TransferCreate,
    bank: BankDep,
    user: CurrentUserDep,
    idempotency_key: IdempotencyKeyHeader,
) -> TransactionOut:
    """Move money between two accounts in one currency; returns the sender's TRANSFER_OUT.

    The sender must be the logged-in user's own account (any account for an admin); the
    receiver may be any open account. Its transfer_id is also on the receiver's TRANSFER_IN.
    That entry is not returned: it shows the receiver's balance, which is not the sender's
    business. A retry with the same Idempotency-Key and body returns the same TRANSFER_OUT.
    """
    money = Money.parse(body.amount, body.currency)
    outgoing = await bank.transfer(
        body.from_account_id,
        body.to_account_id,
        money,
        actor=user,
        title=body.title,
        idempotency_key=idempotency_key,
    )
    return TransactionOut.from_domain(outgoing)
