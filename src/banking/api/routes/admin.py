"""Routes under /admin: reports across all clients.

For admins only, for the whole router at once (APIRouter(dependencies=[...])).
"""

from fastapi import APIRouter, Depends

from banking.api.dependencies import BankDep, require_admin
from banking.api.errors import problem_responses
from banking.api.schemas.problems import ErrorCode
from banking.api.schemas.reports import BalancesReportOut

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED, ErrorCode.FORBIDDEN),
)


@router.get("/balances")  # no parameters, so no validation_error (like GET /clients)
async def balances_report(bank: BankDep) -> BalancesReportOut:
    """Return every client's accounts and balances, with the total per currency."""
    return BalancesReportOut.from_domain(await bank.balances_report())
