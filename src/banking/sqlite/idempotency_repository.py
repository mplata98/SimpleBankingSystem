"""SqliteIdempotencyRepository: keyed requests in ``idempotency_records``, through one session."""

from typing import Final, override
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from banking.idempotency import IdempotencyRecord
from banking.sqlite.models import IdempotencyRow


class SqliteIdempotencyRepository:
    """IdempotencyRepository over one AsyncSession (one unit of work's transaction).

    The primary key ``(user_id, key)`` guarantees one record per user and key. Records are
    replaced, never deleted.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session

    async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
        """Return the user's record for key, or None if there is none (expired ones too)."""
        row = await self._row(user_id, key)
        return None if row is None else _to_record(row)

    async def save(self, record: IdempotencyRecord) -> None:
        """Stage the record, replacing any record of the same user and key.

        Raises:
            TypeError: If record is not an IdempotencyRecord.
        """
        if not isinstance(record, IdempotencyRecord):
            raise TypeError(f"record must be an IdempotencyRecord, not {type(record).__name__}")
        # Select, then update or add: never two INSERTs for one key in a block. (Not
        # session.merge(), JPA's merge: its interplay with a pending row is less obvious.)
        row = await self._row(record.user_id, record.key)
        if row is None:
            self._session.add(
                IdempotencyRow(
                    user_id=record.user_id,
                    key=record.key,
                    fingerprint=record.fingerprint,
                    transaction_id=record.transaction_id,
                    expires_at=record.expires_at,
                )
            )
        else:
            row.fingerprint = record.fingerprint
            row.transaction_id = record.transaction_id
            row.expires_at = record.expires_at

    async def _row(self, user_id: UUID, key: str) -> IdempotencyRow | None:
        """The row for this user and key, or None (a select: pending changes are flushed)."""
        return await self._session.scalar(
            select(IdempotencyRow).where(
                IdempotencyRow.user_id == user_id, IdempotencyRow.key == key
            )
        )

    @override
    def __repr__(self) -> str:
        return "SqliteIdempotencyRepository()"


def _to_record(row: IdempotencyRow) -> IdempotencyRecord:
    """A new IdempotencyRecord from its row (frozen; __post_init__ checks the UTC expiry)."""
    return IdempotencyRecord(
        user_id=row.user_id,
        key=row.key,
        fingerprint=row.fingerprint,
        transaction_id=row.transaction_id,
        expires_at=row.expires_at,
    )
