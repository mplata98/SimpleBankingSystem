"""The FastAPI app: composition root (lifespan) and app factory.

Run locally with ``fastapi dev src/banking/api/main.py`` (docs at ``/docs``).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import FastAPI

from banking import __version__
from banking.api.errors import (
    problem_responses,
    register_exception_handlers,
    use_problem_media_type,
)
from banking.api.routes import accounts, admin, clients, transfers
from banking.api.schemas.problems import ErrorCode
from banking.bank import Bank
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork

API_PREFIX: Final = "/api/v1"
"""Every API route starts with this; /docs and /openapi.json stay at the root."""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the app's one storage and one Bank at startup (the composition root)."""
    storage = InMemoryStorage()
    app.state.bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))  # clock: utc_now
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
