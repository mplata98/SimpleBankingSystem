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
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build everything the app needs at startup (the composition root).

    Reads the settings from the environment, creates the one storage and one Bank, and the
    first admin from BANKING_ADMIN_USERNAME / BANKING_ADMIN_PASSWORD. A missing or invalid
    setting stops the server here, with a ValidationError that never prints the secret.

    Raises:
        pydantic.ValidationError: If a BANKING_* variable is missing or invalid.
    """
    # Read here, never at import: importing this module (fastapi dev, the tests) needs no
    # environment. mypy sees required fields without arguments; pydantic-settings fills them
    # from the environment. The pydantic mypy plugin would know that, but it also loosens the
    # constructor checks of every schema, so one ignore is the smaller change.
    settings = Settings()  # type: ignore[call-arg]
    storage = InMemoryStorage()
    bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))  # clock: utc_now
    # Storage starts empty at every start, so the admin is always created, never "ensured".
    # Argon2 runs in a worker thread, as everywhere: it would block the event loop.
    admin_hash = await asyncio.to_thread(hash_password, settings.admin_password.get_secret_value())
    await bank.create_admin(settings.admin_username, admin_hash)
    # The dummy hash now, so the first unknown-username login isn't slower than a wrong password.
    await asyncio.to_thread(warm_up)
    app.state.settings = settings
    app.state.bank = bank
    yield
    # Shutdown: nothing to close for in-memory storage.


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
