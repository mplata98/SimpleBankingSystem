"""Tests for banking.in_memory.transaction_repository (the ledger), through its Protocol."""

import dataclasses
import re
from datetime import date, datetime, timedelta, timezone
from typing import Final
from uuid import UUID, uuid4

import pytest

from banking.exceptions import TransactionNotFoundError
from banking.in_memory import InMemoryTransactionRepository
from banking.transaction import Transaction, TransactionType
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME, TEST_USER_ID, usd

CLIENT_ID: Final = UUID(int=1)
ACCOUNT_ID: Final = UUID(int=2)
OTHER_ACCOUNT_ID: Final = UUID(int=3)
OTHER_CLIENT_ID: Final = UUID(int=4)
PLACEHOLDER: Final = "Anonymised client"

HOUR_0: Final = FIXED_TIME
HOUR_1: Final = FIXED_TIME + timedelta(hours=1)
HOUR_2: Final = FIXED_TIME + timedelta(hours=2)
HOUR_3: Final = FIXED_TIME + timedelta(hours=3)


def deposit_at(
    account_id: UUID,
    timestamp: datetime,
    *,
    client_id: UUID = CLIENT_ID,
    client_name: str = "Ann Smith",
) -> Transaction:
    """A 10.00 USD DEPOSIT on ``account_id`` at ``timestamp``, by Ann Smith unless told otherwise.

    Built directly rather than through Account, because these tests are about timestamps, and
    a fixed clock gives every transaction the same one. The ledger does not check that
    balance_after adds up; that is Account's job.
    """
    return Transaction(
        account_id=account_id,
        client_id=client_id,
        client_name=client_name,
        type=TransactionType.DEPOSIT,
        amount=usd("10.00"),
        timestamp=timestamp,
        balance_after=usd("10.00"),
        performed_by=TEST_USER_ID,
    )


# get (CR 12): a replay reads its original transaction back by ID.


async def test_get_returns_committed_transaction(new_uow: UnitOfWorkFactory) -> None:
    deposit = deposit_at(ACCOUNT_ID, HOUR_0)
    async with new_uow() as uow:
        await uow.transactions.append(deposit)

    async with new_uow() as uow:
        loaded = await uow.transactions.get(deposit.id)

    assert loaded == deposit


async def test_get_returns_staged_transaction(new_uow: UnitOfWorkFactory) -> None:
    deposit = deposit_at(ACCOUNT_ID, HOUR_0)

    async with new_uow() as uow:
        await uow.transactions.append(deposit)
        loaded = await uow.transactions.get(deposit.id)

    assert loaded == deposit


async def test_get_unknown_transaction_raises_transaction_not_found(
    new_uow: UnitOfWorkFactory,
) -> None:
    unknown_id = uuid4()

    async with new_uow() as uow:
        with pytest.raises(
            TransactionNotFoundError, match=re.escape(f"Transaction {unknown_id} not found")
        ):
            await uow.transactions.get(unknown_id)


async def test_list_by_account_returns_only_that_accounts_transactions(
    new_uow: UnitOfWorkFactory,
) -> None:
    first = deposit_at(ACCOUNT_ID, HOUR_0)
    other = deposit_at(OTHER_ACCOUNT_ID, HOUR_1)
    second = deposit_at(ACCOUNT_ID, HOUR_2)
    async with new_uow() as uow:
        await uow.transactions.append(first)
        await uow.transactions.append(other)
        await uow.transactions.append(second)

    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID)

    assert listed == [first, second]


async def test_list_by_account_returns_oldest_first(new_uow: UnitOfWorkFactory) -> None:
    newest = deposit_at(ACCOUNT_ID, HOUR_2)
    middle = deposit_at(ACCOUNT_ID, HOUR_1)
    oldest = deposit_at(ACCOUNT_ID, HOUR_0)
    async with new_uow() as uow:
        await uow.transactions.append(newest)
        await uow.transactions.append(middle)
        await uow.transactions.append(oldest)

    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID)

    assert listed == [oldest, middle, newest]


async def test_equal_timestamps_keep_append_order(new_uow: UnitOfWorkFactory) -> None:
    first = deposit_at(ACCOUNT_ID, FIXED_TIME)
    second = deposit_at(ACCOUNT_ID, FIXED_TIME)
    third = deposit_at(ACCOUNT_ID, FIXED_TIME)
    async with new_uow() as uow:
        await uow.transactions.append(first)
        await uow.transactions.append(second)
        await uow.transactions.append(third)

    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID)

    assert [transaction.id for transaction in listed] == [first.id, second.id, third.id]


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (HOUR_1, None, [HOUR_1, HOUR_2, HOUR_3]),
        (None, HOUR_2, [HOUR_0, HOUR_1]),
        (HOUR_1, HOUR_3, [HOUR_1, HOUR_2]),
    ],
    ids=["start-only", "end-only", "both"],
)
async def test_list_by_account_filters_by_half_open_range(
    new_uow: UnitOfWorkFactory,
    start: datetime | None,
    end: datetime | None,
    expected: list[datetime],
) -> None:
    # One transaction per hour: one exactly at `start` (included), one exactly at `end` (excluded).
    async with new_uow() as uow:
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_0))
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_1))
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_2))
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_3))

    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID, start=start, end=end)

    assert [transaction.timestamp for transaction in listed] == expected


async def test_bounds_in_other_time_zones_compare_as_instants(new_uow: UnitOfWorkFactory) -> None:
    before = deposit_at(ACCOUNT_ID, HOUR_0)  # 09:30 UTC
    at_end = deposit_at(ACCOUNT_ID, HOUR_1)  # 10:30 UTC
    async with new_uow() as uow:
        await uow.transactions.append(before)
        await uow.transactions.append(at_end)
    end_in_cet = datetime(2026, 1, 15, 11, 30, tzinfo=timezone(timedelta(hours=1)))  # 10:30 UTC

    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID, end=end_in_cet)

    assert listed == [before]


@pytest.mark.parametrize("bound", ["start", "end"])
async def test_list_by_account_with_naive_bound_raises_value_error(
    new_uow: UnitOfWorkFactory, bound: str
) -> None:
    naive = datetime(2026, 1, 15, 9, 30)

    # An empty ledger on purpose: without the guard, a naive bound would only fail once there
    # was a transaction to compare it with.
    async with new_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"{bound} must be timezone-aware")):
            await uow.transactions.list_by_account(ACCOUNT_ID, **{bound: naive})


@pytest.mark.parametrize("bound", ["start", "end"])
@pytest.mark.parametrize("value", [date(2026, 1, 15), "2026-01-15"], ids=["date", "str"])
async def test_list_by_account_with_non_datetime_bound_raises_type_error(
    new_uow: UnitOfWorkFactory, bound: str, value: object
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape(f"{bound} must be a datetime, not ")):
            await uow.transactions.list_by_account(
                ACCOUNT_ID,
                **{bound: value},  # type: ignore[arg-type]  # runtime guard
            )


async def test_list_by_account_with_start_after_end_raises_value_error(
    new_uow: UnitOfWorkFactory,
) -> None:
    async with new_uow() as uow:
        with pytest.raises(ValueError, match=re.escape("start must not be after end")):
            await uow.transactions.list_by_account(ACCOUNT_ID, start=HOUR_2, end=HOUR_1)


async def test_append_same_transaction_twice_raises_value_error(
    new_uow: UnitOfWorkFactory,
) -> None:
    transaction = deposit_at(ACCOUNT_ID, HOUR_0)
    async with new_uow() as uow:
        await uow.transactions.append(transaction)

    async with new_uow() as uow:
        with pytest.raises(
            ValueError, match=re.escape(f"Transaction {transaction.id} is already in the ledger")
        ):
            await uow.transactions.append(transaction)


@pytest.mark.parametrize("value", [None, "DEPOSIT", uuid4()], ids=["none", "str", "uuid"])
async def test_append_non_transaction_raises_type_error(
    new_uow: UnitOfWorkFactory, value: object
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("transaction must be a Transaction, not ")):
            await uow.transactions.append(value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("name", ["update", "delete", "remove"])
def test_ledger_has_no_update_or_delete(name: str) -> None:
    # Append-only by construction: the cleanest way to forbid an operation is not to have it.
    assert not hasattr(InMemoryTransactionRepository, name)


async def test_changing_returned_list_does_not_change_ledger(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_0))
    async with new_uow() as uow:
        listed = await uow.transactions.list_by_account(ACCOUNT_ID)
        listed.clear()

    async with new_uow() as uow:
        relisted = await uow.transactions.list_by_account(ACCOUNT_ID)

    assert len(relisted) == 1


# redact_client_name (CR 15): the one sanctioned change to the ledger, made by a hard close.


async def test_redact_client_name_changes_only_the_name(new_uow: UnitOfWorkFactory) -> None:
    # Equal timestamps on one account: the order can only come from the ledger's own order.
    before = [deposit_at(ACCOUNT_ID, FIXED_TIME) for _ in range(3)]
    async with new_uow() as uow:
        for transaction in before:
            await uow.transactions.append(transaction)

    async with new_uow() as uow:
        await uow.transactions.redact_client_name(CLIENT_ID, placeholder=PLACEHOLDER)

    async with new_uow() as uow:
        after = await uow.transactions.list_by_account(ACCOUNT_ID)
    # Same entries in the same order, each equal to its old self but for client_name.
    assert after == [dataclasses.replace(t, client_name=PLACEHOLDER) for t in before]


async def test_redact_client_name_leaves_other_clients_untouched(
    new_uow: UnitOfWorkFactory,
) -> None:
    own = deposit_at(ACCOUNT_ID, HOUR_0)
    others = deposit_at(
        OTHER_ACCOUNT_ID, HOUR_0, client_id=OTHER_CLIENT_ID, client_name="Ben Jones"
    )
    async with new_uow() as uow:
        await uow.transactions.append(own)
        await uow.transactions.append(others)

    async with new_uow() as uow:
        await uow.transactions.redact_client_name(CLIENT_ID, placeholder=PLACEHOLDER)

    async with new_uow() as uow:
        loaded = await uow.transactions.get(others.id)
    assert loaded == others  # still "Ben Jones"


async def test_redact_client_name_includes_entries_staged_in_this_block(
    new_uow: UnitOfWorkFactory,
) -> None:
    async with new_uow() as uow:
        staged = deposit_at(ACCOUNT_ID, HOUR_0)
        await uow.transactions.append(staged)  # only staged, and still redacted
        await uow.transactions.redact_client_name(CLIENT_ID, placeholder=PLACEHOLDER)

    async with new_uow() as uow:
        loaded = await uow.transactions.get(staged.id)
    assert loaded.client_name == PLACEHOLDER


async def test_redact_client_name_without_entries_stages_nothing(
    new_uow: UnitOfWorkFactory,
) -> None:
    async with new_uow() as uow:
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_0))

    async with new_uow() as uow:
        await uow.transactions.redact_client_name(OTHER_CLIENT_ID, placeholder=PLACEHOLDER)
        seen = repr(uow.transactions)

    assert seen == "InMemoryTransactionRepository(transactions=1, staged=0)"


async def test_redact_client_name_leaves_entries_showing_the_placeholder_alone(
    new_uow: UnitOfWorkFactory,
) -> None:
    async with new_uow() as uow:
        await uow.transactions.append(deposit_at(ACCOUNT_ID, HOUR_0, client_name=PLACEHOLDER))

    async with new_uow() as uow:
        await uow.transactions.redact_client_name(CLIENT_ID, placeholder=PLACEHOLDER)
        seen = repr(uow.transactions)

    assert seen == "InMemoryTransactionRepository(transactions=1, staged=0)"


@pytest.mark.parametrize(
    ("client_id", "placeholder", "message"),
    [
        (str(CLIENT_ID), PLACEHOLDER, "client_id must be a UUID, not str"),
        (CLIENT_ID, None, "placeholder must be a str, not NoneType"),
    ],
    ids=["str-client-id", "none-placeholder"],
)
async def test_redact_client_name_with_wrong_types_raises_type_error(
    new_uow: UnitOfWorkFactory, client_id: object, placeholder: object, message: str
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape(message)):
            await uow.transactions.redact_client_name(
                client_id,  # type: ignore[arg-type]  # runtime guard
                placeholder=placeholder,  # type: ignore[arg-type]  # runtime guard
            )


def test_transaction_repository_repr_shows_counts() -> None:
    first = deposit_at(ACCOUNT_ID, HOUR_0)
    second = deposit_at(ACCOUNT_ID, HOUR_1)
    repository = InMemoryTransactionRepository(
        committed={first.id: first, second.id: second}, staged={}
    )

    assert repr(repository) == "InMemoryTransactionRepository(transactions=2, staged=0)"
