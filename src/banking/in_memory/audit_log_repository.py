"""InMemoryAuditLogRepository: the append-only audit log, seen through one unit of work."""

from collections import ChainMap
from typing import Final, override
from uuid import UUID

from banking.audit import AuditEntry


class InMemoryAuditLogRepository:
    """AuditLogRepository over committed data plus this unit of work's staged changes.

    Append-only: there is deliberately no update or delete. Entries are frozen, so they are
    stored and returned as they are, without copies.
    """

    def __init__(
        self, *, committed: dict[UUID, AuditEntry], staged: dict[UUID, AuditEntry]
    ) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def append(self, entry: AuditEntry) -> None:
        """Stage a new entry.

        Raises:
            TypeError: If entry is not an AuditEntry.
            ValueError: If an entry with this ID is already in the log.
        """
        if not isinstance(entry, AuditEntry):
            raise TypeError(f"entry must be an AuditEntry, not {type(entry).__name__}")
        if entry.id in self._view:
            raise ValueError(f"Audit entry {entry.id} is already in the log")
        self._view[entry.id] = entry

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        """Return at most ``limit`` entries after skipping ``offset``, newest first.

        Newest by timestamp; equal timestamps list the later-stored entry first (committed
        entries in commit order, then this unit of work's staged ones).
        """
        # A ChainMap iterates its last map first, so this is storage order: committed (in commit
        # order, as dicts keep insertion order), then staged. Its values view is not reversible,
        # hence the list.
        entries = list(self._view.values())
        # reversed() first, then a stable sort: entries with equal timestamps stay later-first.
        # Python's sort keeps the input order of equal keys even with reverse=True.
        newest_first = sorted(reversed(entries), key=lambda entry: entry.timestamp, reverse=True)
        return newest_first[offset : offset + limit]

    async def count(self) -> int:
        """Return the number of entries (this unit of work's staged ones included)."""
        return len(self._view)

    @override
    def __repr__(self) -> str:
        # Counts, never contents, like the other storage reprs.
        staged = len(self._view.maps[0])  # maps[0] is the writable layer: the staged dict
        return f"InMemoryAuditLogRepository(entries={len(self._view)}, staged={staged})"
