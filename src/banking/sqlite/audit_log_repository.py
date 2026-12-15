"""SqliteAuditLogRepository: the append-only audit log in ``audit_log``, through one session."""

from typing import Final, override

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from banking.audit import AuditEntry
from banking.sqlite.models import AuditEntryRow


class SqliteAuditLogRepository:
    """AuditLogRepository over one AsyncSession (one unit of work's transaction).

    Append-only: there is deliberately no update or delete.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session

    async def append(self, entry: AuditEntry) -> None:
        """Stage a new entry.

        Raises:
            TypeError: If entry is not an AuditEntry.
            ValueError: If an entry with this ID is already in the log.
        """
        if not isinstance(entry, AuditEntry):
            raise TypeError(f"entry must be an AuditEntry, not {type(entry).__name__}")
        found = await self._session.scalar(
            select(AuditEntryRow.seq).where(AuditEntryRow.id == entry.id)
        )
        if found is not None:
            raise ValueError(f"Audit entry {entry.id} is already in the log")
        self._session.add(
            AuditEntryRow(
                id=entry.id,
                timestamp=entry.timestamp,
                performed_by=entry.performed_by,
                action=entry.action,
                target_id=entry.target_id,
                # A plain dict: the entry's read-only MappingProxyType is not JSON serialisable.
                details=dict(entry.details),
            )
        )

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        """Return at most ``limit`` entries after skipping ``offset``, newest first.

        Newest by timestamp; equal timestamps list the later-stored entry first (seq is the
        storage order: committed entries in commit order, then this transaction's own).
        """
        rows = await self._session.scalars(
            select(AuditEntryRow)
            .order_by(AuditEntryRow.timestamp.desc(), AuditEntryRow.seq.desc())
            .limit(limit)
            .offset(offset)
        )
        return [_to_entry(row) for row in rows]

    async def count(self) -> int:
        """Return the number of entries (this unit of work's staged ones included)."""
        # count(*) runs after autoflush, so this transaction's pending entries are counted.
        return await self._session.scalar(select(func.count()).select_from(AuditEntryRow)) or 0

    @override
    def __repr__(self) -> str:
        return "SqliteAuditLogRepository()"


def _to_entry(row: AuditEntryRow) -> AuditEntry:
    """A new AuditEntry from its row; __post_init__ wraps the details read-only again."""
    return AuditEntry(
        id=row.id,
        timestamp=row.timestamp,
        performed_by=row.performed_by,
        action=row.action,
        target_id=row.target_id,
        details=row.details,
    )
