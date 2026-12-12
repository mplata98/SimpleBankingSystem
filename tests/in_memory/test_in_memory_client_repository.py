"""Tests for banking.in_memory.client_repository, through the ClientRepository Protocol."""

import re
from uuid import uuid4

import pytest

from banking.client import Client, ClientStatus
from banking.exceptions import ClientNotFoundError
from banking.in_memory import InMemoryClientRepository
from banking.unit_of_work import UnitOfWorkFactory

# Each test arranges in one `async with new_uow()` block and asserts by reading in a fresh one,
# so it checks what was committed, not what one unit of work happens to hold.


async def test_added_client_can_be_read_after_commit(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)

    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)

    assert loaded.id == client.id
    assert loaded.name == "Ann Smith"
    assert loaded.status is ClientStatus.ACTIVE


async def test_get_unknown_client_raises_client_not_found(new_uow: UnitOfWorkFactory) -> None:
    unknown_id = uuid4()

    async with new_uow() as uow:
        with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
            await uow.clients.get(unknown_id)


async def test_list_all_returns_clients_in_added_order(new_uow: UnitOfWorkFactory) -> None:
    ann, bob, cara = Client("Ann Smith"), Client("Bob Jones"), Client("Cara Lee")
    async with new_uow() as uow:
        await uow.clients.add(ann)
        await uow.clients.add(bob)
    async with new_uow() as uow:
        await uow.clients.add(cara)

    async with new_uow() as uow:
        clients = await uow.clients.list_all()

    assert [loaded.id for loaded in clients] == [ann.id, bob.id, cara.id]


async def test_list_all_on_empty_storage_returns_empty_list(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        clients = await uow.clients.list_all()

    assert clients == []


async def test_add_existing_client_raises_value_error(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)

    async with new_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"Client {client.id} already exists")):
            await uow.clients.add(client)


async def test_add_same_client_twice_in_one_block_raises_value_error(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
        # The first add is only staged, not committed, and still counts as stored.
        with pytest.raises(ValueError, match=re.escape(f"Client {client.id} already exists")):
            await uow.clients.add(client)


async def test_update_persists_rename(new_uow: UnitOfWorkFactory, client: Client) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")
        await uow.clients.update(loaded)

    async with new_uow() as uow:
        renamed = await uow.clients.get(client.id)

    assert renamed.name == "Ann Jones"


async def test_update_unknown_client_raises_client_not_found(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {client.id} not found")):
            await uow.clients.update(client)


async def test_changing_a_loaded_client_without_update_changes_nothing(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")  # no update(): the change stays on this copy

    async with new_uow() as uow:
        reloaded = await uow.clients.get(client.id)

    assert reloaded.name == "Ann Smith"


async def test_changing_a_client_after_add_changes_nothing(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
        client.rename("Ann Jones")  # the repository stored a copy, not this object

    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)

    assert loaded.name == "Ann Smith"


async def test_changing_a_client_after_update_changes_nothing(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)
    async with new_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")
        await uow.clients.update(loaded)
        loaded.rename("Ann Brown")  # after update(): the repository keeps its own copy

    async with new_uow() as uow:
        reloaded = await uow.clients.get(client.id)

    assert reloaded.name == "Ann Jones"


async def test_get_returns_a_new_copy_each_time(new_uow: UnitOfWorkFactory, client: Client) -> None:
    async with new_uow() as uow:
        await uow.clients.add(client)

    async with new_uow() as uow:
        first = await uow.clients.get(client.id)
        second = await uow.clients.get(client.id)

    assert first is not second
    assert first is not client


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
async def test_add_non_client_raises_type_error(new_uow: UnitOfWorkFactory, value: object) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("client must be a Client, not ")):
            await uow.clients.add(value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
async def test_update_non_client_raises_type_error(
    new_uow: UnitOfWorkFactory, value: object
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("client must be a Client, not ")):
            await uow.clients.update(value)  # type: ignore[arg-type]  # runtime guard


def test_client_repository_repr_shows_counts() -> None:
    ann, bob, cara = Client("Ann Smith"), Client("Bob Jones"), Client("Cara Lee")
    repository = InMemoryClientRepository(
        committed={ann.id: ann, bob.id: bob}, staged={cara.id: cara}
    )

    # Counts only: client names are personal data, and reprs end up in logs.
    assert repr(repository) == "InMemoryClientRepository(clients=3, staged=1)"
