"""The FastAPI app: composition root (lifespan) and app factory.

Run locally with ``fastapi dev src/banking/api/main.py`` (docs at ``/docs``).
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from banking import __version__
from banking.api.errors import (
    problem_responses,
    register_exception_handlers,
    use_problem_media_type,
)
from banking.api.paths import API_PREFIX
from banking.api.routes import accounts, admin, auth, clients, me, transfers
from banking.api.schemas.problems import ErrorCode
from banking.api.security import hash_password, warm_up
from banking.api.settings import Settings
from banking.bank import Bank
from banking.exceptions import UserNotFoundError
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.sqlite import SqliteUnitOfWork, create_schema, create_sqlite_engine, session_maker
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role


@asynccontextmanager
async def _open_storage(database_url: str | None) -> AsyncIterator[UnitOfWorkFactory]:
    """Open the storage and yield its unit-of-work factory; close it again on exit.

    In memory when database_url is None (the data is lost at shutdown). Otherwise a SQLite
    engine on that file: the schema is created if missing, and the engine is disposed (every
    pooled connection closed) when the block exits, also after a failed startup.

    Raises:
        RuntimeError: If the database has another schema version (create_schema).
    """
    if database_url is None:
        storage = InMemoryStorage()
        yield lambda: InMemoryUnitOfWork(storage)
    else:
        engine = create_sqlite_engine(database_url)
        try:
            await create_schema(engine)
            sessions = session_maker(engine)  # one factory per engine, like JPA's EMF
            yield lambda: SqliteUnitOfWork(sessions)
        finally:
            await engine.dispose()


async def _ensure_admin(bank: Bank, settings: Settings) -> None:
    """Create the first admin from the settings unless a user with that name exists.

    "Ensure", not "create": stored data survives a restart, and so does the admin. An existing
    admin is kept as stored, so BANKING_ADMIN_PASSWORD does not rotate its password, and the
    Argon2 hash is computed only when the admin is created (no needless work at each start).

    Raises:
        RuntimeError: If BANKING_ADMIN_USERNAME belongs to a customer login.
    """
    try:
        existing = await bank.get_user_by_username(settings.admin_username)
    except UserNotFoundError:
        # Argon2 runs in a worker thread, as everywhere: it would block the event loop.
        admin_hash = await asyncio.to_thread(
            hash_password, settings.admin_password.get_secret_value()
        )
        await bank.create_admin(settings.admin_username, admin_hash)
        return
    if existing.role is not Role.ADMIN:
        # The username stays out of the message: it is personal data, and this one is logged.
        raise RuntimeError(
            "BANKING_ADMIN_USERNAME belongs to a customer login; choose another admin username"
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build everything the app needs at startup (the composition root); close it at shutdown.

    Reads the settings from the environment, opens the storage (in memory, or the SQLite file
    of BANKING_DATABASE_URL), creates the one Bank, and ensures the first admin from
    BANKING_ADMIN_USERNAME / BANKING_ADMIN_PASSWORD. A missing or invalid setting stops the
    server here, with a ValidationError that never prints the secret.

    Raises:
        pydantic.ValidationError: If a BANKING_* variable is missing or invalid.
        RuntimeError: If the database has another schema version, or the admin username
            belongs to a customer.
    """
    # Read here, never at import: importing this module (fastapi dev, the tests) needs no
    # environment. mypy sees required fields without arguments; pydantic-settings fills them
    # from the environment. The pydantic mypy plugin would know that, but it also loosens the
    # constructor checks of every schema, so one ignore is the smaller change.
    settings = Settings()  # type: ignore[call-arg]
    # The storage stays open for the whole `async with`: the server runs at the yield, and
    # leaving the block at shutdown closes the database (nothing to close in memory).
    async with _open_storage(settings.database_url) as new_uow:
        bank = Bank(new_uow=new_uow)  # clock: utc_now
        await _ensure_admin(bank, settings)
        # The dummy hash now, so the first unknown-username login isn't slower than a wrong
        # password.
        await asyncio.to_thread(warm_up)
        app.state.settings = settings
        app.state.bank = bank
        yield


def create_app() -> FastAPI:
    """Build a new, fully configured app (tests build one per test)."""
    app = FastAPI(
        title="Simple Banking System",
        version=__version__,
        lifespan=lifespan,
        # App-wide: every operation documents a possible 500 internal_error.
        responses=problem_responses(ErrorCode.INTERNAL_ERROR),
    )
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(me.router, prefix=API_PREFIX)
    app.include_router(clients.router, prefix=API_PREFIX)
    app.include_router(accounts.router, prefix=API_PREFIX)
    app.include_router(transfers.router, prefix=API_PREFIX)
    app.include_router(admin.router, prefix=API_PREFIX)
    register_exception_handlers(app)
    # FastAPI caches the generated document in app.openapi_schema, so fixing it once here
    # changes what /openapi.json and /docs serve.
    use_problem_media_type(app.openapi())
    return app


# For `fastapi dev src/banking/api/main.py`, which imports a module-level app. Building it does
# no I/O; the Bank only exists once the server runs the lifespan. Tests never use this object.
app = create_app()
