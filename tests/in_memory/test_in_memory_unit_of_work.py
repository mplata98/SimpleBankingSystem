"""Tests for banking.in_memory.unit_of_work: commit on normal exit, discard on any exception."""

import asyncio
import re
from uuid import uuid4

import pytest

import banking.in_memory
from banking.account import Account
from banking.audit import AuditAction, AuditEntry
from banking.client import Client
from banking.exceptions import UserNotFoundError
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
from banking.money import Currency
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import User
from helpers import FIXED_TIME, TEST_USER_ID, fixed_clock, usd

OUTSIDE_BLOCK_MESSAGE = "Use the repositories inside 'async with uow:'"


class SimulatedCrashError(Exception):
    """Stands in for any failure inside a unit of work (a bug, a lost connection, ...)."""


# Tests that need an exception to escape a whole `async with` block name that block as a local
# coroutine and await it under pytest.raises, which then holds a single statement (ruff PT012).


async def test_exception_after_staging_two_updates_and_two_transactions_changes_nothing(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    # Arrange: a client with two USD accounts of 100.00 each, committed.
    source = Account(client.id, Currency.USD)
    source_opening = source.deposit(
        usd("100.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    target = Account(client.id, Currency.USD)
    target_opening = target.deposit(
        usd("100.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    async with new_uow() as uow:
        await uow.clients.add(client)
        await uow.accounts.add(source)
        await uow.accounts.add(target)
        await uow.transactions.append(source_opening)
        await uow.transactions.append(target_opening)

    async def transfer_then_crash() -> None:
        """The shape of a CR 07 transfer, failing after every change is staged."""
        async with new_uow() as uow:
            owner = await uow.clients.get(client.id)
            loaded_source = await uow.accounts.get(source.id)
            loaded_target = await uow.accounts.get(target.id)
            debit = loaded_source.withdraw(
                usd("30.00"), client=owner, performed_by=TEST_USER_ID, clock=fixed_clock
            )
            credit = loaded_target.deposit(
                usd("30.00"), client=owner, performed_by=TEST_USER_ID, clock=fixed_clock
            )
            await uow.accounts.update(loaded_source)
            await uow.accounts.update(loaded_target)
            await uow.transactions.append(debit)
            await uow.transactions.append(credit)
            raise SimulatedCrashError

    # Act
    with pytest.raises(SimulatedCrashError):
        await transfer_then_crash()

    # Assert
    async with new_uow() as uow:
        source_after = await uow.accounts.get(source.id)
        target_after = await uow.accounts.get(target.id)
        source_ledger = await uow.transactions.list_by_account(source.id)
        target_ledger = await uow.transactions.list_by_account(target.id)
    assert source_after.balance == usd("100.00")
    assert target_after.balance == usd("100.00")
    assert source_ledger == [source_opening]
    assert target_ledger == [target_opening]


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


async def test_reads_inside_block_see_own_staged_changes(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)

    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")
        await uow.clients.update(loaded)
        seen_in_block = await uow.clients.get(client.id)

    assert seen_in_block.name == "Ann Jones"


async def test_cancellation_inside_block_discards_staged_changes(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async def stage_then_get_cancelled() -> None:
        async with new_uow() as uow:
            await uow.clients.add(client)
            # What a timeout or a task.cancel() delivers at an `await` inside the block.
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await stage_then_get_cancelled()

    async with new_uow() as uow:
        clients = await uow.clients.list_all()
    assert clients == []


async def test_entering_an_active_unit_of_work_raises_runtime_error(
    new_uow: UnitOfWorkFactory,
) -> None:
    uow = new_uow()

    async with uow:
        with pytest.raises(
            RuntimeError,
            match=re.escape("InMemoryUnitOfWork is already active; create one per operation"),
        ):
            async with uow:
                pass


@pytest.mark.parametrize(
    "name", ["clients", "accounts", "transactions", "users", "idempotency", "audit_log"]
)
def test_repositories_before_entering_raise_runtime_error(
    new_uow: UnitOfWorkFactory, name: str
) -> None:
    uow = new_uow()

    with pytest.raises(RuntimeError, match=re.escape(OUTSIDE_BLOCK_MESSAGE)):
        getattr(uow, name)


@pytest.mark.parametrize(
    "name", ["clients", "accounts", "transactions", "users", "idempotency", "audit_log"]
)
async def test_repositories_after_exit_raise_runtime_error(
    new_uow: UnitOfWorkFactory, name: str
) -> None:
    uow = new_uow()
    async with uow:
        pass

    with pytest.raises(RuntimeError, match=re.escape(OUTSIDE_BLOCK_MESSAGE)):
        getattr(uow, name)


async def test_unit_of_work_can_be_reused_after_rollback(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    uow = new_uow()

    async def stage_then_crash() -> None:
        async with uow:
            await uow.clients.add(client)
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await stage_then_crash()

    async with uow:
        clients = await uow.clients.list_all()
    assert clients == []


async def test_concurrent_units_of_work_keep_their_changes_apart(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    first = Account(client.id, Currency.USD)
    second = Account(client.id, Currency.USD)
    async with new_uow() as uow:
        await uow.clients.add(client)
        await uow.accounts.add(first)
        await uow.accounts.add(second)

    async def deposit_and_commit() -> None:
        async with new_uow() as uow:
            loaded = await uow.accounts.get(first.id)
            loaded.deposit(
                usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
            )
            await uow.accounts.update(loaded)
            await asyncio.sleep(0)  # a yield point, not a delay: lets the other coroutine run

    async def deposit_and_crash() -> None:
        async with new_uow() as uow:
            loaded = await uow.accounts.get(second.id)
            loaded.deposit(
                usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
            )
            await uow.accounts.update(loaded)
            await asyncio.sleep(0)  # a yield point, not a delay: lets the other coroutine run
            raise SimulatedCrashError

    results = await asyncio.gather(
        deposit_and_commit(), deposit_and_crash(), return_exceptions=True
    )

    async with new_uow() as uow:
        first_after = await uow.accounts.get(first.id)
        second_after = await uow.accounts.get(second.id)
    assert results[0] is None
    assert isinstance(results[1], SimulatedCrashError)
    assert first_after.balance == usd("30.00")
    assert second_after.balance == usd("0")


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


async def test_users_are_committed_on_normal_exit(new_uow: UnitOfWorkFactory, user: User) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        loaded = await uow.users.get(user.id)
    assert loaded.id == user.id


async def test_users_are_discarded_on_error(new_uow: UnitOfWorkFactory, user: User) -> None:
    async def add_then_crash() -> None:
        async with new_uow() as uow:
            await uow.users.add(user)
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await add_then_crash()

    async with new_uow() as uow:
        with pytest.raises(UserNotFoundError):
            await uow.users.get(user.id)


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


# Ledger redaction (CR 15): staged and committed like every other write.


async def test_redaction_is_committed_on_exit(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    opening = account.deposit(
        usd("10.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    async with new_uow() as uow:
        await uow.transactions.append(opening)

    async with new_uow() as uow:
        await uow.transactions.redact_client_name(client.id, placeholder="Anonymised client")

    async with new_uow() as uow:
        loaded = await uow.transactions.get(opening.id)
    assert loaded.client_name == "Anonymised client"


async def test_redaction_is_discarded_when_the_block_fails(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    opening = account.deposit(
        usd("10.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    async with new_uow() as uow:
        await uow.transactions.append(opening)

    async def redact_then_crash() -> None:
        async with new_uow() as uow:
            await uow.transactions.redact_client_name(client.id, placeholder="Anonymised client")
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await redact_then_crash()

    async with new_uow() as uow:
        loaded = await uow.transactions.get(opening.id)
    assert loaded.client_name == "Ann Smith"


# User deletes (CR 15): tombstones, applied on commit and dropped with a failed block.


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


async def test_delete_is_discarded_when_the_block_fails(
    new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async def delete_then_crash() -> None:
        async with new_uow() as uow:
            await uow.users.delete(user.id)
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await delete_then_crash()

    async with new_uow() as uow:
        loaded = await uow.users.get(user.id)
    assert loaded.id == user.id


def test_apply_ignores_a_tombstone_for_an_unknown_user(
    storage: InMemoryStorage, user: User
) -> None:
    storage.users[user.id] = user

    storage.apply(InMemoryStorage(deleted_users={uuid4()}))

    assert storage.users == {user.id: user}


# Idempotency records (CR 12): staged and committed like every other write.


def keyed_record() -> IdempotencyRecord:
    """A record for TEST_USER_ID's key "key-1"; the IDs are placeholders."""
    return IdempotencyRecord(
        user_id=TEST_USER_ID,
        key="key-1",
        fingerprint=request_fingerprint("DEPOSIT", "some-account", "10.00", "USD"),
        transaction_id=uuid4(),
        expires_at=FIXED_TIME + IDEMPOTENCY_KEY_TTL,
    )


async def test_idempotency_records_are_committed_on_normal_exit(
    new_uow: UnitOfWorkFactory,
) -> None:
    record = keyed_record()
    async with new_uow() as uow:
        await uow.idempotency.save(record)

    async with new_uow() as uow:
        loaded = await uow.idempotency.get(TEST_USER_ID, "key-1")
    assert loaded == record


async def test_idempotency_records_are_discarded_on_error(new_uow: UnitOfWorkFactory) -> None:
    async def save_then_crash() -> None:
        async with new_uow() as uow:
            await uow.idempotency.save(keyed_record())
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await save_then_crash()

    async with new_uow() as uow:
        loaded = await uow.idempotency.get(TEST_USER_ID, "key-1")
    assert loaded is None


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


# Audit entries (CR 13): staged and committed like every other write.


def renamed_entry() -> AuditEntry:
    """A CLIENT_RENAMED entry by TEST_USER_ID on a placeholder target."""
    return AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=uuid4(),
    )


async def test_audit_entries_are_committed_on_normal_exit(new_uow: UnitOfWorkFactory) -> None:
    entry = renamed_entry()
    async with new_uow() as uow:
        await uow.audit_log.append(entry)

    async with new_uow() as uow:
        listed = await uow.audit_log.list_newest_first(limit=10, offset=0)
    assert listed == [entry]


async def test_audit_entries_are_discarded_on_error(new_uow: UnitOfWorkFactory) -> None:
    async def append_then_crash() -> None:
        async with new_uow() as uow:
            await uow.audit_log.append(renamed_entry())
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await append_then_crash()

    async with new_uow() as uow:
        total = await uow.audit_log.count()
    assert total == 0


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
