"""Routes under /clients: create, list, get and rename clients, and open their accounts."""

from uuid import UUID

from fastapi import APIRouter, status

from banking.api.dependencies import BankDep
from banking.api.errors import problem_responses
from banking.api.schemas.accounts import AccountOpen, AccountOut
from banking.api.schemas.clients import ClientCreate, ClientOut, ClientRename
from banking.api.schemas.problems import ErrorCode
from banking.money import Money

router = APIRouter(prefix="/clients", tags=["clients"])

# Paths are "" rather than "/": with the prefix, "" is /clients, while "/" would be /clients/
# and FastAPI would answer /clients with a redirect.
# Every route with parameters or a body lists validation_error in responses=; otherwise FastAPI
# documents its own 422 schema, which is not what the API returns (a test checks this).


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(ErrorCode.INVALID_CLIENT_NAME, ErrorCode.VALIDATION_ERROR),
)
async def create_client(body: ClientCreate, bank: BankDep) -> ClientOut:
    """Register a new client."""
    return ClientOut.from_domain(await bank.create_client(body.name))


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
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.INVALID_CLIENT_NAME, ErrorCode.VALIDATION_ERROR
    ),
)
async def rename_client(client_id: UUID, body: ClientRename, bank: BankDep) -> ClientOut:
    """Change the client's name; a rejected name keeps the old one."""
    return ClientOut.from_domain(await bank.rename_client(client_id, body.name))


# No currency_mismatch: the initial balance is built in the account's own currency.
@router.post(
    "/{client_id}/accounts",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.INVALID_AMOUNT, ErrorCode.VALIDATION_ERROR
    ),
)
async def open_account(client_id: UUID, body: AccountOpen, bank: BankDep) -> AccountOut:
    """Open an account for the client, with an optional initial balance (default 0.00)."""
    # Parsing the text into Money is input conversion, not a business rule. It runs before the
    # client lookup, so a bad amount for an unknown client is a 422, not a 404.
    initial_balance = Money.parse(body.initial_balance, body.currency)
    account = await bank.open_account(client_id, body.currency, initial_balance)
    return AccountOut.from_domain(account)
