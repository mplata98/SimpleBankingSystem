"""InMemoryIdempotencyRepository: idempotency records in dicts, seen through one unit of work."""

from collections import ChainMap
from typing import Final, override
from uuid import UUID

from banking.idempotency import IdempotencyRecord

type _RecordKey = tuple[UUID, str]
"""(user ID, idempotency key): keys are scoped per user, so two users may send the same one."""


class InMemoryIdempotencyRepository:
    """IdempotencyRepository over committed data plus this unit of work's staged changes.

    Records are frozen, so they are stored and returned as they are, without copies. They are
    replaced, never deleted: a delete through the ChainMap would only reach the staged layer.
    """

    def __init__(
        self,
        *,
        committed: dict[_RecordKey, IdempotencyRecord],
        staged: dict[_RecordKey, IdempotencyRecord],
    ) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
        """Return the user's record for key, or None if there is none (expired ones too)."""
        # .get, not EAFP: "no record" is the normal case on almost every request, not an error.
        return self._view.get((user_id, key))

    async def save(self, record: IdempotencyRecord) -> None:
        """Stage the record, replacing any record of the same user and key.

        Raises:
            TypeError: If record is not an IdempotencyRecord.
        """
        if not isinstance(record, IdempotencyRecord):
            raise TypeError(f"record must be an IdempotencyRecord, not {type(record).__name__}")
        self._view[(record.user_id, record.key)] = record

    @override
    def __repr__(self) -> str:
        # Counts, never contents, like the other storage reprs.
        staged = len(self._view.maps[0])  # maps[0] is the writable layer: the staged dict
        return f"InMemoryIdempotencyRepository(records={len(self._view)}, staged={staged})"
