"""Tests for banking.in_memory.audit_log_repository (the audit log), through its Protocol."""

import re
from datetime import datetime, timedelta
from typing import Final
from uuid import uuid4

import pytest

from banking.audit import AuditAction, AuditEntry
from banking.in_memory import InMemoryAuditLogRepository
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME, TEST_USER_ID

# As in the other repository tests: arrange in one `async with new_uow()` block and assert by
# reading in a fresh one, so the tests check what was committed.

HOUR_0: Final = FIXED_TIME
HOUR_1: Final = FIXED_TIME + timedelta(hours=1)
HOUR_2: Final = FIXED_TIME + timedelta(hours=2)


def entry_at(timestamp: datetime) -> AuditEntry:
    """A CLIENT_RENAMED entry at ``timestamp``, by TEST_USER_ID, on a fresh target."""
    return AuditEntry(
        timestamp=timestamp,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=uuid4(),
    )


class SimulatedCrashError(Exception):
    """Stands in for any failure inside the unit of work."""


async def test_appended_entry_is_visible_in_the_same_unit_of_work(
    new_uow: UnitOfWorkFactory,
) -> None:
    entry = entry_at(HOUR_0)

    async with new_uow() as uow:
        await uow.audit_log.append(entry)
        listed = await uow.audit_log.list_newest_first(limit=10, offset=0)

    assert listed == [entry]


async def test_committed_entry_is_visible_to_a_later_unit_of_work(
    new_uow: UnitOfWorkFactory,
) -> None:
    entry = entry_at(HOUR_0)
    async with new_uow() as uow:
        await uow.audit_log.append(entry)

    async with new_uow() as uow:
        listed = await uow.audit_log.list_newest_first(limit=10, offset=0)

    assert listed == [entry]


async def test_discarded_entry_is_not_stored(new_uow: UnitOfWorkFactory) -> None:
    async def append_then_crash() -> None:
        async with new_uow() as uow:
            await uow.audit_log.append(entry_at(HOUR_0))
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await append_then_crash()

    async with new_uow() as uow:
        total = await uow.audit_log.count()
    assert total == 0


async def test_append_existing_id_raises_value_error(new_uow: UnitOfWorkFactory) -> None:
    entry = entry_at(HOUR_0)
    async with new_uow() as uow:
        await uow.audit_log.append(entry)

    async with new_uow() as uow:
        with pytest.raises(
            ValueError, match=re.escape(f"Audit entry {entry.id} is already in the log")
        ):
            await uow.audit_log.append(entry)


@pytest.mark.parametrize("value", [None, "CLIENT_RENAMED", uuid4()], ids=["none", "str", "uuid"])
async def test_append_non_entry_raises_type_error(
    new_uow: UnitOfWorkFactory, value: object
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("entry must be an AuditEntry, not ")):
            await uow.audit_log.append(value)  # type: ignore[arg-type]  # runtime guard


async def test_list_newest_first_orders_by_timestamp_not_storage_order(
    new_uow: UnitOfWorkFactory,
) -> None:
    middle = entry_at(HOUR_1)
    newest = entry_at(HOUR_2)
    oldest = entry_at(HOUR_0)
    async with new_uow() as uow:
        await uow.audit_log.append(middle)
        await uow.audit_log.append(newest)
        await uow.audit_log.append(oldest)

    async with new_uow() as uow:
        listed = await uow.audit_log.list_newest_first(limit=10, offset=0)

    assert listed == [newest, middle, oldest]


async def test_entries_with_equal_timestamps_list_the_later_stored_first(
    new_uow: UnitOfWorkFactory,
) -> None:
    first = entry_at(FIXED_TIME)
    second = entry_at(FIXED_TIME)
    async with new_uow() as uow:
        await uow.audit_log.append(first)
        await uow.audit_log.append(second)
    third = entry_at(FIXED_TIME)

    # The third is staged in this unit of work: storage order is committed, then staged.
    async with new_uow() as uow:
        await uow.audit_log.append(third)
        listed = await uow.audit_log.list_newest_first(limit=10, offset=0)

    assert [entry.id for entry in listed] == [third.id, second.id, first.id]


async def test_list_pages_with_limit_and_offset(new_uow: UnitOfWorkFactory) -> None:
    oldest = entry_at(HOUR_0)
    middle = entry_at(HOUR_1)
    newest = entry_at(HOUR_2)
    async with new_uow() as uow:
        await uow.audit_log.append(oldest)
        await uow.audit_log.append(middle)
        await uow.audit_log.append(newest)

    async with new_uow() as uow:
        first_page = await uow.audit_log.list_newest_first(limit=2, offset=0)
        second_page = await uow.audit_log.list_newest_first(limit=2, offset=1)

    assert first_page == [newest, middle]
    assert second_page == [middle, oldest]


async def test_offset_past_the_end_gives_an_empty_page(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        await uow.audit_log.append(entry_at(HOUR_0))

    async with new_uow() as uow:
        listed = await uow.audit_log.list_newest_first(limit=10, offset=5)

    assert listed == []


async def test_count_includes_committed_and_staged_entries(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        await uow.audit_log.append(entry_at(HOUR_0))

    async with new_uow() as uow:
        await uow.audit_log.append(entry_at(HOUR_1))
        total = await uow.audit_log.count()

    assert total == 2


@pytest.mark.parametrize("name", ["update", "delete", "remove"])
def test_repository_has_no_update_or_delete(name: str) -> None:
    # Append-only by construction, like the ledger: the operation does not exist.
    assert not hasattr(InMemoryAuditLogRepository, name)


def test_repr_shows_counts_only() -> None:
    committed = entry_at(HOUR_0)
    staged = entry_at(HOUR_1)
    repository = InMemoryAuditLogRepository(
        committed={committed.id: committed}, staged={staged.id: staged}
    )

    assert repr(repository) == "InMemoryAuditLogRepository(entries=2, staged=1)"
