"""Routes under /me: the logged-in user's own profile and accounts."""

from fastapi import APIRouter

from banking.api.dependencies import BankDep, CurrentUserDep
from banking.api.errors import problem_responses
from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.problems import ErrorCode
from banking.api.schemas.users import UserOut

router = APIRouter(
    prefix="/me",
    tags=["me"],
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED),
)


@router.get("")
async def get_me(user: CurrentUserDep) -> UserOut:
    """Return the logged-in user."""
    return UserOut.from_domain(user)


@router.get("/accounts")
async def list_my_accounts(user: CurrentUserDep, bank: BankDep) -> list[AccountOut]:
    """Return the logged-in customer's accounts in opening order ([] for an admin)."""
    # A fact about the data, not a rule: an admin has no client, so no accounts of their own.
    if user.client_id is None:
        return []
    return [AccountOut.from_domain(account) for account in await bank.list_accounts(user.client_id)]
