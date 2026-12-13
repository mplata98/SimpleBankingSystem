"""AuditEntry: the immutable record of one admin action, and the actions that are recorded."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final, override
from uuid import UUID, uuid4

AUDIT_LOG_DEFAULT_LIMIT: Final = 50
"""Entries per page when the caller gives no limit."""

AUDIT_LOG_MAX_LIMIT: Final = 100
"""The largest page a caller may ask for."""


class AuditAction(StrEnum):
    """An administrative action that changes the bank.

    Money operations are not here: the ledger records them, with performed_by.
    """

    CLIENT_CREATED = "CLIENT_CREATED"
    CLIENT_RENAMED = "CLIENT_RENAMED"
    ACCOUNT_OPENED = "ACCOUNT_OPENED"
    ACCOUNT_CLOSED = "ACCOUNT_CLOSED"  # CR 14
    CLIENT_CLOSED = "CLIENT_CLOSED"  # CR 14
    CLIENT_ANONYMISED = "CLIENT_ANONYMISED"  # CR 15


# frozen, slots and kw_only, like Transaction: an audit entry is a fact, never changed.
@dataclass(frozen=True, slots=True, kw_only=True)
class AuditEntry:
    """One admin action: who did what to which client or account, and when.

    details never hold personal data (names, usernames, titles): the log is append-only, so a
    hard close (CR 15) could not erase them. IDs and codes only.

    Raises (on construction):
        ValueError: If timestamp's tzinfo is not datetime.UTC.
        TypeError: If a details key or value is not a str.
    """

    id: UUID = field(default_factory=uuid4)
    timestamp: datetime  # UTC, from Bank's clock
    performed_by: UUID  # the admin user's ID
    action: AuditAction
    target_id: UUID  # the client or account acted on; the action names the kind
    # hash=False: the proxy hashes its underlying dict, which is unhashable; details still take
    # part in ==. The other fields, the unique id among them, keep equal entries' hashes equal.
    details: Mapping[str, str] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        """Check the timestamp and details; store details as a read-only copy."""
        # `is UTC`, as in Transaction: an offset of zero is not enough.
        if self.timestamp.tzinfo is not UTC:
            raise ValueError(f"Audit timestamp must be timezone-aware UTC, got {self.timestamp!r}")
        details = dict(self.details)  # a copy: the caller's dict can't change the entry later
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in details.items()):
            raise TypeError("Audit details must map str keys to str values")
        # frozen=True blocks self.details = ...; object.__setattr__ is the documented way to
        # finish initialising a frozen dataclass in __post_init__.
        object.__setattr__(self, "details", MappingProxyType(details))

    @override
    def __str__(self) -> str:
        """A log line: time, action, target, who, and the details if any.

        Example: ``2026-01-15 09:30:00 UTC ACCOUNT_OPENED <id> by <id> (currency=USD)``.
        """
        # The literal "UTC" is truthful because __post_init__ guarantees the zone.
        text = (
            f"{self.timestamp:%Y-%m-%d %H:%M:%S} UTC {self.action} {self.target_id} "
            f"by {self.performed_by}"
        )
        if self.details:  # an empty mapping is falsy
            pairs = ", ".join(f"{key}={value}" for key, value in self.details.items())
            text += f" ({pairs})"
        return text

    # __repr__ is the dataclass-generated one.


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditLogPage:
    """One page of the audit log, newest first, and how many entries the log holds."""

    entries: tuple[AuditEntry, ...]  # a tuple: frozen is shallow
    total: int
    limit: int
    offset: int
    # Generated repr (it includes every entry's repr); no __str__: the API returns JSON.
