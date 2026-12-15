"""Tests for banking.in_memory.transaction_repository: what only the in-memory class has.

The TransactionRepository contract is tested for every backend in
tests/shared/test_shared_transaction_repository.py.
"""

from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from banking.in_memory import InMemoryTransactionRepository
from banking.transaction import Transaction, TransactionType
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME, TEST_USER_ID, usd

CLIENT_ID: Final = UUID(int=1)
ACCOUNT_ID: Final = UUID(int=2)
OTHER_CLIENT_ID: Final = UUID(int=4)
PLACEHOLDER: Final = "Anonymised client"

HOUR_0: Final = FIXED_TIME
HOUR_1: Final = FIXED_TIME + timedelta(hours=1)


def deposit_at(
    account_id: UUID,
    timestamp: datetime,
    *,
    client_id: UUID = CLIENT_ID,
    client_name: str = "Ann Smith",
) -> Transaction:
    """A 10.00 USD DEPOSIT on ``account_id`` at ``timestamp`` (Ann Smith unless told otherwise)."""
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


# redact_client_name (CR 15): only the repr shows that nothing was staged. The behaviour
# (entries keep their placeholder) is a shared test.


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


def test_transaction_repository_repr_shows_counts() -> None:
    first = deposit_at(ACCOUNT_ID, HOUR_0)
    second = deposit_at(ACCOUNT_ID, HOUR_1)
    repository = InMemoryTransactionRepository(
        committed={first.id: first, second.id: second}, staged={}
    )

    assert repr(repository) == "InMemoryTransactionRepository(transactions=2, staged=0)"
