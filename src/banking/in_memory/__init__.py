"""In-memory storage: repositories and a unit of work backed by plain dicts.

Only the composition root (tests, and from CR 09 the API's lifespan) builds these; the rest of
the code talks to the Protocols in ``banking.repositories`` and ``banking.unit_of_work``.
"""

from banking.in_memory.account_repository import InMemoryAccountRepository
from banking.in_memory.audit_log_repository import InMemoryAuditLogRepository
from banking.in_memory.client_repository import InMemoryClientRepository
from banking.in_memory.idempotency_repository import InMemoryIdempotencyRepository
from banking.in_memory.transaction_repository import InMemoryTransactionRepository
from banking.in_memory.unit_of_work import InMemoryStorage, InMemoryUnitOfWork
from banking.in_memory.user_repository import InMemoryUserRepository

__all__ = [
    "InMemoryAccountRepository",
    "InMemoryAuditLogRepository",
    "InMemoryClientRepository",
    "InMemoryIdempotencyRepository",
    "InMemoryStorage",
    "InMemoryTransactionRepository",
    "InMemoryUnitOfWork",
    "InMemoryUserRepository",
]
