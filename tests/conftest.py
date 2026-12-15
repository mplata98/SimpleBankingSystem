"""Fixtures shared by several test files. pytest discovers this module automatically.

The API fixtures live here too, not in ``tests/api/conftest.py``: test folders have no
``__init__.py``, so mypy would see two top-level modules named ``conftest`` and stop.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from banking.account import Account
from banking.api.dependencies import get_bank, get_settings
from banking.api.main import create_app
from banking.api.settings import Settings
from banking.bank import Bank
from banking.client import Client
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.money import Currency
from banking.sqlite import SqliteUnitOfWork, create_schema, create_sqlite_engine, session_maker
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User
from helpers import (
    TEST_PASSWORD,
    TEST_PASSWORD_HASH,
    TEST_SECRET_KEY,
    TEST_USER_ID,
    add_client,
    bearer,
    fixed_clock,
    sqlite_url,
    usd,
)


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No exported BANKING_* variable and no developer .env may change the test.

    Not autouse: only the tests that read the environment (settings, lifespan) need it, and
    they name it, so the reader sees why.
    """
    for name in list(os.environ):  # a copy: delenv changes os.environ while we loop
        if name.upper().startswith("BANKING_"):  # pydantic-settings matches case-insensitively
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)  # env_file=".env" is relative to the working directory


@pytest.fixture
def client() -> Client:
    return Client("Ann Smith")


@pytest.fixture
def account(client: Client) -> Account:
    """An open USD account of ``client`` holding 100.00 USD (not stored anywhere yet)."""
    account, _ = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    return account


@pytest.fixture
def user(client: Client) -> User:
    """Ann Smith's customer login ``ann.smith`` (not stored anywhere yet)."""
    return User(
        username="ann.smith",
        password_hash=TEST_PASSWORD_HASH,
        role=Role.CUSTOMER,
        client_id=client.id,
    )


@pytest.fixture
def storage() -> InMemoryStorage:
    """Empty committed storage: what a fresh database would hold."""
    return InMemoryStorage()


@pytest.fixture
def new_uow(storage: InMemoryStorage) -> UnitOfWorkFactory:
    """Creates units of work over ``storage``, the way Bank receives them.

    Typed with the Protocol alias, so tests talk to the interfaces and mypy checks that
    InMemoryUnitOfWork satisfies UnitOfWork. The contract tests run on every backend through
    ``backend_uow`` instead; tests that reach into ``storage`` use this one.
    """
    return lambda: InMemoryUnitOfWork(storage)


# The backends the shared contract tests run on (tests/shared/). Each param becomes part of the
# test ID, so a failure names its backend: test_get_unknown_client_raises_client_not_found[memory].
BACKENDS = ["memory", "sqlite"]


@pytest.fixture(params=BACKENDS)
async def backend_uow(
    request: pytest.FixtureRequest, tmp_path: Path
) -> AsyncIterator[UnitOfWorkFactory]:
    """Creates units of work over an empty store of each backend in turn (contract tests).

    ``params`` makes pytest run every test that uses this fixture once per backend: the pytest
    counterpart of a JUnit abstract test class with one subclass per implementation, without
    the inheritance. Separate from ``new_uow``, which many tests use to reach InMemoryStorage.
    """
    if request.param == "memory":
        storage = InMemoryStorage()
        yield lambda: InMemoryUnitOfWork(storage)
    else:
        # A new file per test, under tmp_path: never in the repository, never shared.
        engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"))
        await create_schema(engine)
        sessions = session_maker(engine)
        yield lambda: SqliteUnitOfWork(sessions)
        await engine.dispose()  # the teardown: close the pooled connections


# SQLite-only tests (tests/sqlite/): a real database file per test, under tmp_path.


@pytest.fixture
async def sqlite_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """An engine on a new SQLite file with the schema created; disposed after the test."""
    engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"))
    await create_schema(engine)
    yield engine
    await engine.dispose()


@pytest.fixture
def sqlite_new_uow(sqlite_engine: AsyncEngine) -> UnitOfWorkFactory:
    """Creates SqliteUnitOfWorks over ``sqlite_engine``, the way Bank receives them."""
    sessions = session_maker(sqlite_engine)
    return lambda: SqliteUnitOfWork(sessions)


@pytest.fixture
def sqlite_bank(sqlite_new_uow: UnitOfWorkFactory) -> Bank:
    """A Bank on SQLite, with a fixed clock: the same Bank class, another storage."""
    return Bank(new_uow=sqlite_new_uow, clock=fixed_clock)


@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:
    """A Bank over the test's ``storage``, with a fixed clock.

    A sync fixture: building a Bank awaits nothing, and async tests can use it all the same.
    """
    return Bank(new_uow=new_uow, clock=fixed_clock)


# Stored accounts: the `opened_` prefix means "opened through ``bank``", unlike the unstored
# `account` above (and `other_account` in test_account.py and test_statement.py).


@pytest.fixture
async def opened_account(bank: Bank) -> Account:
    """Ann Smith's USD account, opened through ``bank`` with 100.00 USD."""
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    return await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )


@pytest.fixture
async def opened_other_account(bank: Bank) -> Account:
    """Ben Jones's USD account, opened through ``bank`` with 100.00 USD."""
    client = await add_client(bank, "Ben Jones", username="ben.jones")
    return await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )


# Users. Every stored test user has the password TEST_PASSWORD.


@pytest.fixture
async def admin(bank: Bank) -> User:
    """The admin login ``admin``, stored through ``bank``."""
    return await bank.create_admin("admin", TEST_PASSWORD_HASH)


@pytest.fixture
async def customer(bank: Bank, opened_account: Account) -> User:
    """Ann Smith's customer login ``ann.smith``: the owner of ``opened_account``."""
    return await bank.get_user_by_username("ann.smith")


# The API. The app uses the test's ``bank`` and ``settings``; the three clients differ only in
# who they are logged in as.


@pytest.fixture
def settings() -> Settings:
    """Test settings: every field explicit, so no environment variable or .env can change them."""
    return Settings(
        jwt_secret_key=SecretStr(TEST_SECRET_KEY),
        admin_username="admin",
        admin_password=SecretStr(TEST_PASSWORD),
        access_token_minutes=30,
    )


@pytest.fixture
def app(bank: Bank, settings: Settings) -> FastAPI:
    """A fresh app whose routes use the test's ``bank`` (fixed clock, empty storage)."""
    app = create_app()
    app.dependency_overrides[get_bank] = lambda: bank
    app.dependency_overrides[get_settings] = lambda: settings
    return app


def http_client(app: FastAPI, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    """An HTTP client that calls ``app`` in-process (no server, no network, no lifespan)."""
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers)


@pytest.fixture
async def api(app: FastAPI, admin: User, settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client logged in as the **admin**, who may call every endpoint.

    Most API tests use it: they test what an endpoint does, not who may call it.
    """
    async with http_client(app, bearer(admin, settings)) as client:
        yield client


@pytest.fixture
async def customer_api(
    app: FastAPI, customer: User, settings: Settings
) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client logged in as the customer Ann Smith (owner of ``opened_account``)."""
    async with http_client(app, bearer(customer, settings)) as client:
        yield client


@pytest.fixture
async def anonymous_api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client without a token."""
    async with http_client(app) as client:
        yield client
