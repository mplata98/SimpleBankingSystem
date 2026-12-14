"""Routes under /clients: create, list, get, rename, close and anonymise clients; open accounts.

For admins only: the router's dependency checks the role for every route, including routes
added later, so no route can forget it.
"""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, status

from banking.api.dependencies import AdminDep, BankDep, require_admin
from banking.api.errors import problem_responses
from banking.api.schemas.accounts import AccountOpen, AccountOut
from banking.api.schemas.clients import ClientCreate, ClientOut, ClientRename
from banking.api.schemas.problems import ErrorCode
from banking.api.security import hash_password
from banking.money import Money

router = APIRouter(
    prefix="/clients",
    tags=["clients"],
    dependencies=[Depends(require_admin)],  # 401 without a token, 403 for a customer
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED, ErrorCode.FORBIDDEN),
)

# Paths are "" rather than "/": with the prefix, "" is /clients, while "/" would be /clients/
# and FastAPI would answer /clients with a redirect.
# Every route with parameters or a body lists validation_error in responses=; otherwise FastAPI
# documents its own 422 schema, which is not what the API returns (a test checks this).


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.INVALID_CLIENT_NAME,
        ErrorCode.INVALID_USERNAME,
        ErrorCode.USERNAME_TAKEN,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def create_client(body: ClientCreate, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Register a new client together with its customer login (username and password)."""
    # Argon2 takes tens of milliseconds of CPU on purpose: in a worker thread, the event loop
    # keeps serving other requests meanwhile. Only the hash goes on to Bank.
    password_hash = await asyncio.to_thread(hash_password, body.password.get_secret_value())
    client = await bank.create_client(
        body.name, username=body.username, password_hash=password_hash, performed_by=admin.id
    )
    return ClientOut.from_domain(client)


@router.get("")
async def list_clients(bank: BankDep) -> list[ClientOut]:
    """Return all clients, in the order they were created."""
    return [ClientOut.from_domain(client) for client in await bank.list_clients()]


@router.get(
    "/{client_id}",
    responses=problem_responses(ErrorCode.CLIENT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_client(client_id: UUID, bank: BankDep) -> ClientOut:
    """Return one client."""
    return ClientOut.from_domain(await bank.get_client(client_id))


@router.patch(
    "/{client_id}",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND,
        ErrorCode.CLIENT_CLOSED,
        ErrorCode.INVALID_CLIENT_NAME,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def rename_client(
    client_id: UUID, body: ClientRename, bank: BankDep, admin: AdminDep
) -> ClientOut:
    """Change the client's name; a rejected name keeps the old one."""
    client = await bank.rename_client(client_id, body.name, performed_by=admin.id)
    return ClientOut.from_domain(client)


# No currency_mismatch: the initial balance is built in the account's own currency.
@router.post(
    "/{client_id}/accounts",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND,
        ErrorCode.CLIENT_CLOSED,
        ErrorCode.INVALID_AMOUNT,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def open_account(
    client_id: UUID, body: AccountOpen, bank: BankDep, admin: AdminDep
) -> AccountOut:
    """Open an account for the client, with an optional initial balance (default 0.00)."""
    # Parsing the text into Money is input conversion, not a business rule. It runs before the
    # client lookup, so a bad amount for an unknown client is a 422, not a 404.
    initial_balance = Money.parse(body.initial_balance, body.currency)
    # The admin who opens the account is recorded on its opening deposit. AdminDep is the same
    # require_admin as the router's: FastAPI caches a dependency per request, so it runs once.
    account = await bank.open_account(
        client_id, body.currency, initial_balance, performed_by=admin.id
    )
    return AccountOut.from_domain(account)


@router.post(
    "/{client_id}/close",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.CLIENT_CLOSED, ErrorCode.VALIDATION_ERROR
    ),
)
async def close_client(client_id: UUID, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Close the client: pay out and close every account, and disable its login."""
    # 200 with the closed client, not 204: the new status is worth showing. The payouts are in
    # each account's statement.
    return ClientOut.from_domain(await bank.close_client(client_id, performed_by=admin.id))


@router.post(
    "/{client_id}/anonymise",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND,
        ErrorCode.CLIENT_NOT_CLOSED,
        ErrorCode.CLIENT_ANONYMISED,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def anonymise_client(client_id: UUID, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Hard close: erase a closed client's personal data; the ledger is kept. Irreversible."""
    # 200 with the anonymised client, like the close endpoints: nothing is created, and the
    # new state ("Anonymised client", ANONYMISED) is worth showing.
    return ClientOut.from_domain(await bank.anonymise_client(client_id, performed_by=admin.id))
