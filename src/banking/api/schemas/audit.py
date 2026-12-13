"""Query and response schemas of the audit-log endpoint."""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from banking.audit import (
    AUDIT_LOG_DEFAULT_LIMIT,
    AUDIT_LOG_MAX_LIMIT,
    AuditAction,
    AuditEntry,
    AuditLogPage,
)


class AuditLogQuery(BaseModel):
    """Query parameters of GET /admin/audit-log: one page, newest first."""

    model_config = ConfigDict(extra="forbid")  # ?limt=5 is a 422, not a silent default

    # The bounds come from banking.audit, which Bank checks too: the rule is stated once.
    limit: int = Field(
        default=AUDIT_LOG_DEFAULT_LIMIT,
        ge=1,
        le=AUDIT_LOG_MAX_LIMIT,
        description=f"Entries per page: 1 to {AUDIT_LOG_MAX_LIMIT}.",
    )
    offset: int = Field(default=0, ge=0, description="Entries to skip, newest first.")


class AuditEntryOut(BaseModel):
    """One audit entry in responses (UTC timestamp, written with a trailing Z)."""

    id: UUID
    timestamp: datetime
    performed_by: UUID  # the admin's user ID: the endpoint is admin-only
    action: AuditAction
    target_id: UUID  # a client's or an account's ID; the action says which
    details: dict[str, str]  # IDs and codes, never personal data

    @classmethod
    def from_domain(cls, entry: AuditEntry) -> Self:
        """Build the response schema from a domain AuditEntry."""
        return cls(
            id=entry.id,
            timestamp=entry.timestamp,
            performed_by=entry.performed_by,
            action=entry.action,
            target_id=entry.target_id,
            details=dict(entry.details),  # the read-only proxy, as a plain dict for Pydantic
        )


class AuditLogPageOut(BaseModel):
    """A page of the audit log, newest first, and the total number of entries.

    An envelope rather than a bare array: total tells a client when to stop paging, and more
    fields can be added later without breaking anyone.
    """

    items: list[AuditEntryOut]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_domain(cls, page: AuditLogPage) -> Self:
        """Build the response schema from a domain AuditLogPage."""
        return cls(
            items=[AuditEntryOut.from_domain(entry) for entry in page.entries],  # entries: items
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )
