"""Tests for banking.in_memory.idempotency_repository: what only the in-memory class has.

The IdempotencyRepository contract is tested for every backend in
tests/shared/test_shared_idempotency_repository.py.
"""

from datetime import timedelta
from typing import Final
from uuid import UUID, uuid4

from banking.idempotency import IdempotencyRecord, request_fingerprint
from banking.in_memory import InMemoryIdempotencyRepository
from helpers import FIXED_TIME

USER_ID: Final = UUID(int=1)


def make_record(*, key: str) -> IdempotencyRecord:
    """A record of a 10.00 USD deposit under ``key``, answered by a fresh transaction ID."""
    return IdempotencyRecord(
        user_id=USER_ID,
        key=key,
        fingerprint=request_fingerprint("DEPOSIT", "some-account", "10.00", "USD"),
        transaction_id=uuid4(),
        expires_at=FIXED_TIME + timedelta(hours=24),
    )


def test_repr_shows_counts_only() -> None:
    committed = make_record(key="committed-key")
    staged = make_record(key="staged-key")
    repository = InMemoryIdempotencyRepository(
        committed={(USER_ID, committed.key): committed},
        staged={(USER_ID, staged.key): staged},
    )

    assert repr(repository) == "InMemoryIdempotencyRepository(records=2, staged=1)"
    assert "staged-key" not in repr(repository)
