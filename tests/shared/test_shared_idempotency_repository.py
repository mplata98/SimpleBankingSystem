"""Contract tests for every IdempotencyRepository (banking.repositories), on every backend.

Runs once per storage backend through the ``backend_uow`` fixture (tests/conftest.py): a test
that passes on all of them is a statement about the Protocol, not about one implementation.
Each test arranges in one ``async with backend_uow()`` block and asserts by reading in a fresh
one, so it checks what was committed, not what one unit of work happens to hold.
"""

import re
from datetime import timedelta
from typing import Final
from uuid import UUID, uuid4

import pytest

from banking.idempotency import IdempotencyRecord, request_fingerprint
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME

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


async def test_get_unknown_key_returns_none(backend_uow: UnitOfWorkFactory) -> None:
    async with backend_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "never-used")

    assert found is None


async def test_saved_record_is_visible_in_the_same_unit_of_work(
    backend_uow: UnitOfWorkFactory,
) -> None:
    record = make_record()

    async with backend_uow() as uow:
        await uow.idempotency.save(record)
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == record


async def test_committed_record_is_visible_to_a_later_unit_of_work(
    backend_uow: UnitOfWorkFactory,
) -> None:
    record = make_record()
    async with backend_uow() as uow:
        await uow.idempotency.save(record)

    async with backend_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == record


class SimulatedCrashError(Exception):
    """Stands in for any failure inside the unit of work."""


async def test_discarded_record_is_not_stored(backend_uow: UnitOfWorkFactory) -> None:
    async def save_then_crash() -> None:
        async with backend_uow() as uow:
            await uow.idempotency.save(make_record())
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await save_then_crash()

    async with backend_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")
    assert found is None


async def test_save_replaces_the_record_for_the_same_user_and_key(
    backend_uow: UnitOfWorkFactory,
) -> None:
    # How an expired record is overwritten: no delete is needed.
    async with backend_uow() as uow:
        await uow.idempotency.save(make_record(amount="10.00"))
    newer = make_record(amount="20.00")
    async with backend_uow() as uow:
        await uow.idempotency.save(newer)

    async with backend_uow() as uow:
        found = await uow.idempotency.get(USER_ID, "key-1")

    assert found == newer


async def test_records_are_kept_per_user(backend_uow: UnitOfWorkFactory) -> None:
    mine = make_record(user_id=USER_ID, amount="10.00")
    theirs = make_record(user_id=OTHER_USER_ID, amount="20.00")
    async with backend_uow() as uow:
        await uow.idempotency.save(mine)
        await uow.idempotency.save(theirs)

    async with backend_uow() as uow:
        found_mine = await uow.idempotency.get(USER_ID, "key-1")
        found_theirs = await uow.idempotency.get(OTHER_USER_ID, "key-1")

    assert found_mine == mine
    assert found_theirs == theirs


async def test_save_non_record_raises_type_error(backend_uow: UnitOfWorkFactory) -> None:
    async with backend_uow() as uow:
        with pytest.raises(
            TypeError, match=re.escape("record must be an IdempotencyRecord, not str")
        ):
            await uow.idempotency.save("key-1")  # type: ignore[arg-type]  # runtime guard
