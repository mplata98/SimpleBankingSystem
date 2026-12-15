"""Tests for banking.in_memory.unit_of_work: what only InMemoryStorage and its unit of work have.

The UnitOfWork contract (commit on normal exit, discard on any exception) is tested for every
backend in tests/shared/test_shared_unit_of_work.py.
"""

from uuid import uuid4

import banking.in_memory
from banking.account import Account
from banking.audit import AuditAction, AuditEntry
from banking.client import Client
from banking.idempotency import IDEMPOTENCY_KEY_TTL, IdempotencyRecord, request_fingerprint
from banking.in_memory import (
    InMemoryAccountRepository,
    InMemoryAuditLogRepository,
    InMemoryClientRepository,
    InMemoryIdempotencyRepository,
    InMemoryStorage,
    InMemoryTransactionRepository,
    InMemoryUnitOfWork,
    InMemoryUserRepository,
)
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import User
from helpers import FIXED_TIME, TEST_USER_ID, fixed_clock, usd

# Nested units of work: fine in memory, but forbidden on SQLite (lock invariant 3, see
# docs/project/architecture.md), so this test is not a shared one.


async def test_staged_changes_are_invisible_to_other_units_of_work_until_exit(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)

    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        loaded.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)
        async with new_uow() as other:
            seen_before_exit = await other.accounts.get(account.id)
    async with new_uow() as uow:
        seen_after_exit = await uow.accounts.get(account.id)

    assert seen_before_exit.balance == usd("100.00")
    assert seen_after_exit.balance == usd("130.00")


async def test_storage_repr_shows_counts_not_contents(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
        await uow.accounts.add(account)

    # Counts only: client names are personal data, and reprs end up in logs.
    assert repr(storage) == (
        "InMemoryStorage(clients=1, accounts=1, transactions=0, users=0, idempotency=0, "
        "audit_log=0)"
    )


async def test_storage_repr_counts_users(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    # A count, never usernames: they are personal data.
    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=1, idempotency=0, "
        "audit_log=0)"
    )


# User deletes (CR 15): tombstones, applied on commit and dropped with a failed block. The
# shared tests check the same through a new unit of work; these look at the storage itself.


async def test_deleted_user_is_gone_after_commit(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        await uow.users.delete(user.id)

    assert user.id not in storage.users
    # The committed storage never keeps tombstones: apply() turns them into removals.
    assert storage.deleted_users == set()


async def test_user_added_and_deleted_in_one_block_is_never_committed(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)
        await uow.users.delete(user.id)

    assert storage.users == {}


def test_apply_ignores_a_tombstone_for_an_unknown_user(
    storage: InMemoryStorage, user: User
) -> None:
    storage.users[user.id] = user

    storage.apply(InMemoryStorage(deleted_users={uuid4()}))

    assert storage.users == {user.id: user}


# Idempotency records (CR 12) and audit entries (CR 13) are counted in the storage repr.


def keyed_record() -> IdempotencyRecord:
    """A record for TEST_USER_ID's key "key-1"; the IDs are placeholders."""
    return IdempotencyRecord(
        user_id=TEST_USER_ID,
        key="key-1",
        fingerprint=request_fingerprint("DEPOSIT", "some-account", "10.00", "USD"),
        transaction_id=uuid4(),
        expires_at=FIXED_TIME + IDEMPOTENCY_KEY_TTL,
    )


async def test_storage_repr_counts_idempotency_records(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory
) -> None:
    async with new_uow() as uow:
        await uow.idempotency.save(keyed_record())

    # A count, never keys.
    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=1, "
        "audit_log=0)"
    )


def renamed_entry() -> AuditEntry:
    """A CLIENT_RENAMED entry by TEST_USER_ID on a placeholder target."""
    return AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=uuid4(),
    )


async def test_storage_repr_counts_audit_entries(
    storage: InMemoryStorage, new_uow: UnitOfWorkFactory
) -> None:
    async with new_uow() as uow:
        await uow.audit_log.append(renamed_entry())

    # A count, never contents.
    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=0, "
        "audit_log=1)"
    )


async def test_unit_of_work_repr_shows_whether_active(new_uow: UnitOfWorkFactory) -> None:
    uow = new_uow()

    before = repr(uow)
    async with uow:
        inside = repr(uow)

    assert before == "InMemoryUnitOfWork(active=False)"
    assert inside == "InMemoryUnitOfWork(active=True)"


def test_in_memory_names_are_importable_from_subpackage() -> None:
    # As in test_package.py: the import at the top proves the names are importable; __all__
    # declares exactly which names form the subpackage's public API.
    assert set(banking.in_memory.__all__) == {
        InMemoryAccountRepository.__name__,
        InMemoryAuditLogRepository.__name__,
        InMemoryClientRepository.__name__,
        InMemoryIdempotencyRepository.__name__,
        InMemoryStorage.__name__,
        InMemoryTransactionRepository.__name__,
        InMemoryUnitOfWork.__name__,
        InMemoryUserRepository.__name__,
    }
