"""InMemoryClientRepository: clients kept in dicts, seen through one unit of work."""

import copy
from collections import ChainMap
from typing import Final, override
from uuid import UUID

from banking.client import Client
from banking.exceptions import ClientNotFoundError


class InMemoryClientRepository:
    """ClientRepository over committed data plus this unit of work's staged changes.

    It stores and hands out deep copies, so a caller's object and the stored one never share
    state: changing a loaded client changes nothing until ``update()`` is called and the unit
    of work commits.
    """

    def __init__(self, *, committed: dict[UUID, Client], staged: dict[UUID, Client]) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    # The methods are async without awaiting anything: they implement an async interface, so the
    # database-backed repositories (banking.sqlite, CR 16) swap in without changing any caller.

    async def add(self, client: Client) -> None:
        """Stage a new client.

        Raises:
            TypeError: If client is not a Client.
            ValueError: If a client with this ID is already stored.
        """
        _require_client(client)
        if client.id in self._view:
            raise ValueError(f"Client {client.id} already exists")
        self._view[client.id] = copy.deepcopy(client)

    async def get(self, client_id: UUID) -> Client:
        """Return a copy of the client.

        Raises:
            ClientNotFoundError: If no client has this ID.
        """
        try:
            client = self._view[client_id]
        except KeyError:
            # `from None`: the KeyError adds nothing to the domain error.
            raise ClientNotFoundError(client_id) from None
        return copy.deepcopy(client)

    async def update(self, client: Client) -> None:
        """Stage the client's new state (replaces the stored one).

        Raises:
            TypeError: If client is not a Client.
            ClientNotFoundError: If no client has this ID.
        """
        _require_client(client)
        if client.id not in self._view:
            raise ClientNotFoundError(client.id)
        self._view[client.id] = copy.deepcopy(client)

    async def list_all(self) -> list[Client]:
        """Return copies of all clients, in the order they were added."""
        # ChainMap iterates the committed keys first, then the newly staged ones, and takes
        # each value from the staged dict when it has one.
        return [copy.deepcopy(client) for client in self._view.values()]

    @override
    def __repr__(self) -> str:
        # Counts, never contents: client names are personal data, and reprs end up in logs.
        staged = len(self._view.maps[0])  # maps[0] is the writable layer: the staged dict
        return f"InMemoryClientRepository(clients={len(self._view)}, staged={staged})"


def _require_client(client: Client) -> None:
    """Raise TypeError if ``client`` is not a Client (guards untyped callers)."""
    if not isinstance(client, Client):
        raise TypeError(f"client must be a Client, not {type(client).__name__}")
