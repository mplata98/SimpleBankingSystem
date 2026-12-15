"""SqliteClientRepository: clients in the ``clients`` table, seen through one session."""

from typing import Final, override
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from banking.client import Client
from banking.exceptions import ClientNotFoundError
from banking.sqlite.models import ClientRow


class SqliteClientRepository:
    """ClientRepository over one AsyncSession (one unit of work's transaction).

    Rows stay inside; callers get new Client objects. So, as in memory, changing a loaded
    client changes nothing until ``update()`` is called and the unit of work commits.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session
        # The rows this transaction has read or added, by ID. The session's identity map holds
        # rows only weakly: once get() has turned a row into a Client, nothing refers to the row,
        # so Python frees it, and update()'s select would load it afresh with the *current*
        # version. The optimistic check would then compare a version with itself. Holding the
        # rows here keeps the version that was read, for as long as the unit of work lasts.
        self._rows: Final[dict[UUID, ClientRow]] = {}

    async def add(self, client: Client) -> None:
        """Stage a new client.

        Raises:
            TypeError: If client is not a Client.
            ValueError: If a client with this ID is already stored.
        """
        _require_client(client)
        if await self._row(client.id) is not None:
            raise ValueError(f"Client {client.id} already exists")
        row = ClientRow(id=client.id, name=client.name, status=client.status)
        # Pending until the next flush: the next query (autoflush) or the commit inserts it.
        self._session.add(row)
        self._rows[row.id] = row

    async def get(self, client_id: UUID) -> Client:
        """Return a copy of the client.

        Raises:
            ClientNotFoundError: If no client has this ID.
        """
        row = await self._row(client_id)
        if row is None:
            raise ClientNotFoundError(client_id)
        return _to_client(row)

    async def update(self, client: Client) -> None:
        """Stage the client's new state (replaces the stored one).

        Raises:
            TypeError: If client is not a Client.
            ClientNotFoundError: If no client has this ID.
        """
        _require_client(client)
        row = await self._row(client.id)
        if row is None:
            raise ClientNotFoundError(client.id)
        # A row read earlier in this transaction is the same (identity-mapped) object and
        # still holds the version read then: the flush's `WHERE version = :old` checks it.
        row.name = client.name
        row.status = client.status

    async def list_all(self) -> list[Client]:
        """Return copies of all clients, in the order they were added."""
        rows = await self._session.scalars(select(ClientRow).order_by(ClientRow.seq))
        return [_to_client(self._keep(row)) for row in rows]

    async def _row(self, client_id: UUID) -> ClientRow | None:
        """The client's row, or None.

        A select, never session.get(): get() may answer from the identity map without SQL,
        while a select first flushes this session's pending changes (autoflush), so the
        block always reads its own writes.
        """
        row = await self._session.scalar(select(ClientRow).where(ClientRow.id == client_id))
        return None if row is None else self._keep(row)

    def _keep(self, row: ClientRow) -> ClientRow:
        """Hold on to a row read in this transaction (see __init__), and return it."""
        self._rows[row.id] = row
        return row

    @override
    def __repr__(self) -> str:
        # Nothing from the rows: client names are personal data, and reprs end up in logs.
        return "SqliteClientRepository()"


def _to_client(row: ClientRow) -> Client:
    """A new Client from its row: every read hands out its own copy."""
    return Client.restore(id=row.id, name=row.name, status=row.status)


def _require_client(client: Client) -> None:
    """Raise TypeError if ``client`` is not a Client (guards untyped callers)."""
    if not isinstance(client, Client):
        raise TypeError(f"client must be a Client, not {type(client).__name__}")
