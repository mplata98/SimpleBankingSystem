"""Routes under /accounts."""

from uuid import UUID

from fastapi import APIRouter

from banking.api.dependencies import BankDep
from banking.api.errors import problem_responses
from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.problems import ErrorCode

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get(
    "/{account_id}",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_account(account_id: UUID, bank: BankDep) -> AccountOut:
    """Return one account with its balance."""
    return AccountOut.from_domain(await bank.get_account(account_id))
