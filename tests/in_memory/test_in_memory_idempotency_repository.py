"""Tests for banking.in_memory.idempotency_repository, through its Protocol."""

import re
from datetime import timedelta
from typing import Final
from uuid import UUID, uuid4

import pytest

from banking.idempotency import IdempotencyRecord, request_fingerprint
from banking.in_memory import InMemoryIdempotencyRepository
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME

# As in the other repository tests: arrange in one `async with new_uow()` block and assert by
# reading in a fresh one, so the tests check what was committed.

USER_ID: Final = UUID(int=1)
OTHER_USER_ID: Final = UUID(int=2)


def make_record(
    *, user_id: UUID = USER_ID, key: str = "key-1", amount: str = "10.00"
) -> IdempotencyRecord:
    """A record of a 10.00 USD deposit (or ``amount``), answered by a fresh transaction ID."""
    return IdempotencyRecord(
        user_id=user_id,
        key=key,
        fingerprint=request_fingerprint("DEPOSIT", "some-account", amount, "USD"),
        transaction_id=uuid4(),
        expires_at=FIXED_TIME + timedelta(hours=24),
    )


async def test_get_unknown_key_returns_none(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "never-used")

    assert found is None


async def test_saved_record_is_visible_in_the_same_unit_of_work(
    new_uow: UnitOfWorkFactory,
) -> None:
    record = make_record()

    async with new_uow() as uow:
        await uow.idempotency.save(record)
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == record


async def test_committed_record_is_visible_to_a_later_unit_of_work(
    new_uow: UnitOfWorkFactory,
) -> None:
    record = make_record()
    async with new_uow() as uow:
        await uow.idempotency.save(record)

    async with new_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == record


class SimulatedCrashError(Exception):
    """Stands in for any failure inside the unit of work."""


async def test_discarded_record_is_not_stored(new_uow: UnitOfWorkFactory) -> None:
    async def save_then_crash() -> None:
        async with new_uow() as uow:
            await uow.idempotency.save(make_record())
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await save_then_crash()

    async with new_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")
    assert found is None


async def test_save_replaces_the_record_for_the_same_user_and_key(
    new_uow: UnitOfWorkFactory,
) -> None:
    # How an expired record is overwritten: no delete is needed.
    async with new_uow() as uow:
        await uow.idempotency.save(make_record(amount="10.00"))
    newer = make_record(amount="20.00")
    async with new_uow() as uow:
        await uow.idempotency.save(newer)

    async with new_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == newer


async def test_records_are_kept_per_user(new_uow: UnitOfWorkFactory) -> None:
    mine = make_record(user_id=USER_ID, amount="10.00")
    theirs = make_record(user_id=OTHER_USER_ID, amount="20.00")
    async with new_uow() as uow:
        await uow.idempotency.save(mine)
        await uow.idempotency.save(theirs)

    async with new_uow() as uow:
        found_mine = await uow.idempotency.get(USER_ID, "key-1")
        found_theirs = await uow.idempotency.get(OTHER_USER_ID, "key-1")

    assert found_mine == mine
    assert found_theirs == theirs


async def test_save_non_record_raises_type_error(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        with pytest.raises(
            TypeError, match=re.escape("record must be an IdempotencyRecord, not str")
        ):
            await uow.idempotency.save("key-1")  # type: ignore[arg-type]  # runtime guard


def test_repr_shows_counts_only() -> None:
    committed = make_record(key="committed-key")
    staged = make_record(key="staged-key")
    repository = InMemoryIdempotencyRepository(
        committed={(USER_ID, committed.key): committed},
        staged={(USER_ID, staged.key): staged},
    )

    assert repr(repository) == "InMemoryIdempotencyRepository(records=2, staged=1)"
    assert "staged-key" not in repr(repository)
