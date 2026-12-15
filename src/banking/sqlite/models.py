"""The database schema: one ``*Row`` class per table, all on one ``Base.metadata``.

These are not the domain classes. ``Client``, ``Account`` and ``User`` use ``__slots__`` and
``Final``, and the repositories must hand out copies, while SQLAlchemy would make every loaded
object a session-bound, instrumented one. So the rows are a separate persistence model (the
"data mapper" pattern), and each repository translates in both directions. In JPA terms these
are the ``@Entity`` classes; the domain stays free of any database import.

Small related classes stay together (see docs/project/architecture.md): the row classes
together *are* the schema, and a reader wants to see all of it at once.

No foreign keys and no relationships: the repository contract says repositories don't check
references (Bank does), and the domain links by ID. Unique keys are used where the contract has
a matching rule.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import JSON, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from banking.account import AccountStatus
from banking.audit import AuditAction
from banking.client import ClientStatus
from banking.money import Currency
from banking.sqlite.types import DecimalText, UtcDateTime
from banking.transaction import TransactionType
from banking.user import Role


class Base(DeclarativeBase):
    """The declarative base: every row class below registers its table on Base.metadata."""

    # Which column type each Python annotation gets, for every Mapped[...] below. Money and time
    # can't take SQLAlchemy's defaults (NUMERIC is a float on SQLite; DATETIME has no zone), so
    # every Decimal and datetime column gets the exact types, without repeating them per column.
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        Decimal: DecimalText,
        datetime: UtcDateTime,
        dict[str, str]: JSON,
    }


# Enums use SQLAlchemy's default mapping: the member *name* in a VARCHAR. Every enum here is a
# StrEnum whose names equal its values, so the database text is the API text.
# UUIDs use the default Uuid type: 32 hex characters on SQLite.

# `seq INTEGER PRIMARY KEY` only where the contract promises an order (creation, opening,
# append or storage order). In SQLite such a column *is* the rowid, assigned in insert order.
# The UUID stays the domain identity, as a unique column.

# `version` (on the rows that are updated) is an optimistic lock, like JPA's @Version.
# SQLAlchemy writes `UPDATE ... SET ..., version = :new WHERE seq = :seq AND version = :old`
# and raises StaleDataError when no row matches. `= mapped_column()` is required: a bare
# `version: Mapped[int]` declares a type but creates no class attribute, so __mapper_args__
# could not name it.


class ClientRow(Base):
    """A client: ``clients``."""

    __tablename__ = "clients"

    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    name: Mapped[str]
    status: Mapped[ClientStatus]
    version: Mapped[int] = mapped_column()

    __mapper_args__ = {"version_id_col": version}


class AccountRow(Base):
    """An account: ``accounts``. The balance is text, exact to the last digit and exponent."""

    __tablename__ = "accounts"

    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    client_id: Mapped[UUID] = mapped_column(index=True)
    currency: Mapped[Currency]
    balance: Mapped[Decimal]
    status: Mapped[AccountStatus]
    version: Mapped[int] = mapped_column()

    __mapper_args__ = {"version_id_col": version}


class TransactionRow(Base):
    """A ledger entry: ``transactions``. Appended, never updated, except a name redaction.

    One currency column: Transaction guarantees that amount and balance_after share it.
    """

    __tablename__ = "transactions"
    __table_args__ = (
        # list_by_account: one account's entries, in time order, often within a period.
        Index("ix_transactions_account_id_timestamp", "account_id", "timestamp"),
    )

    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    account_id: Mapped[UUID]
    client_id: Mapped[UUID] = mapped_column(index=True)  # redact_client_name finds them
    client_name: Mapped[str]
    type: Mapped[TransactionType]
    amount: Mapped[Decimal]
    balance_after: Mapped[Decimal]
    currency: Mapped[Currency]
    timestamp: Mapped[datetime]
    performed_by: Mapped[UUID]
    transfer_id: Mapped[UUID | None]  # `| None` makes the column nullable
    title: Mapped[str | None]


class UserRow(Base):
    """A login: ``users``. The unique index on username is the real guard against duplicates."""

    __tablename__ = "users"

    # No seq: the contract promises no order for users.
    id: Mapped[UUID] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[Role]
    client_id: Mapped[UUID | None] = mapped_column(index=True)
    is_active: Mapped[bool]
    version: Mapped[int] = mapped_column()

    __mapper_args__ = {"version_id_col": version}


class IdempotencyRow(Base):
    """A remembered keyed request: ``idempotency_records``. One per user and key."""

    __tablename__ = "idempotency_records"

    # A composite primary key: keys are scoped per user (CR 12).
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    transaction_id: Mapped[UUID]
    expires_at: Mapped[datetime]


class AuditEntryRow(Base):
    """An audit entry: ``audit_log``. Appended, never updated or deleted."""

    __tablename__ = "audit_log"

    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    timestamp: Mapped[datetime] = mapped_column(index=True)
    performed_by: Mapped[UUID]
    action: Mapped[AuditAction]
    target_id: Mapped[UUID]
    # A plain dict as JSON text. AuditEntry holds a read-only MappingProxyType, which json
    # can't serialise, so the repository converts with dict(entry.details) on the way in.
    details: Mapped[dict[str, str]]
