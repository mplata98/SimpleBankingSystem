"""Tests for banking.in_memory.audit_log_repository: what only the in-memory class has.

The AuditLogRepository contract is tested for every backend in
tests/shared/test_shared_audit_log_repository.py.
"""

from datetime import datetime, timedelta
from typing import Final
from uuid import uuid4

from banking.audit import AuditAction, AuditEntry
from banking.in_memory import InMemoryAuditLogRepository
from helpers import FIXED_TIME, TEST_USER_ID

HOUR_0: Final = FIXED_TIME
HOUR_1: Final = FIXED_TIME + timedelta(hours=1)


def entry_at(timestamp: datetime) -> AuditEntry:
    """A CLIENT_RENAMED entry at ``timestamp``, by TEST_USER_ID, on a fresh target."""
    return AuditEntry(
        timestamp=timestamp,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=uuid4(),
    )


def test_repr_shows_counts_only() -> None:
    committed = entry_at(HOUR_0)
    staged = entry_at(HOUR_1)
    repository = InMemoryAuditLogRepository(
        committed={committed.id: committed}, staged={staged.id: staged}
    )

    assert repr(repository) == "InMemoryAuditLogRepository(entries=2, staged=1)"
