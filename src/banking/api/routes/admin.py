"""Routes under /admin: reports across all clients, and the audit log of admin actions.

For admins only, for the whole router at once (APIRouter(dependencies=[...])).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from banking.api.dependencies import BankDep, require_admin
from banking.api.errors import problem_responses
from banking.api.schemas.audit import AuditLogPageOut, AuditLogQuery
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


@router.get("/audit-log", responses=problem_responses(ErrorCode.VALIDATION_ERROR))
async def audit_log(page: Annotated[AuditLogQuery, Query()], bank: BankDep) -> AuditLogPageOut:
    """Return admin actions, newest first, a page at a time (?limit=&offset=)."""
    # Query() makes FastAPI fill the model from the query string, as for the statement.
    return AuditLogPageOut.from_domain(await bank.audit_log(limit=page.limit, offset=page.offset))
