"""Contract tests for every ClientRepository (banking.repositories), on every backend.

Runs once per storage backend through the ``backend_uow`` fixture (tests/conftest.py): a test
that passes on all of them is a statement about the Protocol, not about one implementation.
Each test arranges in one ``async with backend_uow()`` block and asserts by reading in a fresh
one, so it checks what was committed, not what one unit of work happens to hold.
"""

import re
from uuid import uuid4

import pytest

from banking.client import ANONYMISED_CLIENT_NAME, Client, ClientStatus
from banking.exceptions import ClientNotFoundError
from banking.unit_of_work import UnitOfWorkFactory


async def test_added_client_can_be_read_after_commit(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)

    async with backend_uow() as uow:
        loaded = await uow.clients.get(client.id)

    assert loaded.id == client.id
    assert loaded.name == "Ann Smith"
    assert loaded.status is ClientStatus.ACTIVE


async def test_get_unknown_client_raises_client_not_found(backend_uow: UnitOfWorkFactory) -> None:
    unknown_id = uuid4()

    async with backend_uow() as uow:
        with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
            await uow.clients.get(unknown_id)


async def test_list_all_returns_clients_in_added_order(backend_uow: UnitOfWorkFactory) -> None:
    ann, bob, cara = Client("Ann Smith"), Client("Bob Jones"), Client("Cara Lee")
    async with backend_uow() as uow:
        await uow.clients.add(ann)
        await uow.clients.add(bob)
    async with backend_uow() as uow:
        await uow.clients.add(cara)

    async with backend_uow() as uow:
        clients = await uow.clients.list_all()

    assert [loaded.id for loaded in clients] == [ann.id, bob.id, cara.id]


async def test_list_all_on_empty_storage_returns_empty_list(backend_uow: UnitOfWorkFactory) -> None:
    async with backend_uow() as uow:
        clients = await uow.clients.list_all()

    assert clients == []


async def test_add_existing_client_raises_value_error(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)

    async with backend_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"Client {client.id} already exists")):
            await uow.clients.add(client)


async def test_add_same_client_twice_in_one_block_raises_value_error(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)
        # The first add is only staged, not committed, and still counts as stored.
        with pytest.raises(ValueError, match=re.escape(f"Client {client.id} already exists")):
            await uow.clients.add(client)


async def test_update_persists_rename(backend_uow: UnitOfWorkFactory, client: Client) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)
    async with backend_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")
        await uow.clients.update(loaded)

    async with backend_uow() as uow:
        renamed = await uow.clients.get(client.id)

    assert renamed.name == "Ann Jones"


async def test_update_unknown_client_raises_client_not_found(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {client.id} not found")):
            await uow.clients.update(client)


async def test_changing_a_loaded_client_without_update_changes_nothing(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)
    async with backend_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")  # no update(): the change stays on this copy

    async with backend_uow() as uow:
        reloaded = await uow.clients.get(client.id)

    assert reloaded.name == "Ann Smith"


async def test_changing_a_client_after_add_changes_nothing(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)
        client.rename("Ann Jones")  # the repository stored a copy, not this object

    async with backend_uow() as uow:
        loaded = await uow.clients.get(client.id)

    assert loaded.name == "Ann Smith"


async def test_changing_a_client_after_update_changes_nothing(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)
    async with backend_uow() as uow:
        loaded = await uow.clients.get(client.id)
        loaded.rename("Ann Jones")
        await uow.clients.update(loaded)
        loaded.rename("Ann Brown")  # after update(): the repository keeps its own copy

    async with backend_uow() as uow:
        reloaded = await uow.clients.get(client.id)

    assert reloaded.name == "Ann Jones"


async def test_get_returns_a_new_copy_each_time(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.clients.add(client)

    async with backend_uow() as uow:
        first = await uow.clients.get(client.id)
        second = await uow.clients.get(client.id)

    assert first is not second
    assert first is not client


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
async def test_add_non_client_raises_type_error(
    backend_uow: UnitOfWorkFactory, value: object
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("client must be a Client, not ")):
            await uow.clients.add(value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
async def test_update_non_client_raises_type_error(
    backend_uow: UnitOfWorkFactory, value: object
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("client must be a Client, not ")):
            await uow.clients.update(value)  # type: ignore[arg-type]  # runtime guard


# Round trips (CR 16): every state a client can reach must come back exactly as stored.


async def test_closed_and_anonymised_client_round_trip(backend_uow: UnitOfWorkFactory) -> None:
    closed = Client("Ann Smith")
    closed.close()
    anonymised = Client("Ben Jones")
    anonymised.close()
    anonymised.anonymise()
    async with backend_uow() as uow:
        await uow.clients.add(closed)
        await uow.clients.add(anonymised)

    async with backend_uow() as uow:
        loaded_closed = await uow.clients.get(closed.id)
        loaded_anonymised = await uow.clients.get(anonymised.id)

    assert (loaded_closed.name, loaded_closed.status) == ("Ann Smith", ClientStatus.CLOSED)
    assert (loaded_anonymised.name, loaded_anonymised.status) == (
        ANONYMISED_CLIENT_NAME,
        ClientStatus.ANONYMISED,
    )
