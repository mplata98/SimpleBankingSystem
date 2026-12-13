"""Routes under /admin: reports across all clients.

Open to anyone until CR 11, which adds the admin role here, for the whole router at once
(APIRouter(dependencies=[...])).
"""

from fastapi import APIRouter

from banking.api.dependencies import BankDep
from banking.api.schemas.reports import BalancesReportOut

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/balances")  # no parameters, so no validation_error (like GET /clients)
async def balances_report(bank: BankDep) -> BalancesReportOut:
    """Return every client's accounts and balances, with the total per currency."""
    return BalancesReportOut.from_domain(await bank.balances_report())
