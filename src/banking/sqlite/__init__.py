"""SQLite storage: repositories and a unit of work on the SQLAlchemy async ORM and aiosqlite.

Data survives a restart. Only the composition root (the API's lifespan, and tests) builds
these; the rest of the code talks to the Protocols in ``banking.repositories`` and
``banking.unit_of_work``. Not re-exported from ``banking``: importing the domain must not
import SQLAlchemy.
"""

from banking.sqlite.account_repository import SqliteAccountRepository
from banking.sqlite.audit_log_repository import SqliteAuditLogRepository
from banking.sqlite.client_repository import SqliteClientRepository
from banking.sqlite.database import (
    DEFAULT_BUSY_TIMEOUT,
    SCHEMA_VERSION,
    create_schema,
    create_sqlite_engine,
    require_sqlite_url,
    session_maker,
)
from banking.sqlite.idempotency_repository import SqliteIdempotencyRepository
from banking.sqlite.transaction_repository import SqliteTransactionRepository
from banking.sqlite.unit_of_work import SqliteUnitOfWork
from banking.sqlite.user_repository import SqliteUserRepository

__all__ = [
    "DEFAULT_BUSY_TIMEOUT",
    "SCHEMA_VERSION",
    "SqliteAccountRepository",
    "SqliteAuditLogRepository",
    "SqliteClientRepository",
    "SqliteIdempotencyRepository",
    "SqliteTransactionRepository",
    "SqliteUnitOfWork",
    "SqliteUserRepository",
    "create_schema",
    "create_sqlite_engine",
    "require_sqlite_url",
    "session_maker",
]
