"""Idempotency: what Bank remembers about a keyed request, and how requests are compared.

A client that retries a money operation sends the same idempotency key again. Bank remembers
each successful keyed operation as an IdempotencyRecord: whose key, a fingerprint of what was
asked, and which ledger entry answered it. A retry with the same key and fingerprint gets that
entry back instead of moving the money again (CR 12; see docs/project/architecture.md).
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

MAX_IDEMPOTENCY_KEY_LENGTH: Final = 255  # Stripe's limit
"""The longest key a client may send."""

IDEMPOTENCY_KEY_PATTERN: Final = re.compile(rf"[!-~]{{1,{MAX_IDEMPOTENCY_KEY_LENGTH}}}")
"""A key: 1 to 255 visible ASCII characters (no spaces). Use with fullmatch()."""

IDEMPOTENCY_KEY_TTL: Final = timedelta(hours=24)
"""How long a key is remembered, counted from the original transaction's timestamp."""


def request_fingerprint(operation: str, *arguments: str | None) -> str:
    """Return a SHA-256 hex digest that is equal for equal requests and different otherwise.

    The parts are encoded as a JSON array before hashing, so the encoding is unambiguous: with a
    plain "|".join, a title containing "|" could make two different requests collide. json's
    default ensure_ascii=True escapes every non-ASCII character, so the text is pure ASCII and
    encoding it can't fail, not even for a lone surrogate such as "\\ud800".
    """
    payload = json.dumps([operation, *arguments], separators=(",", ":"))
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


# frozen and slots, like Transaction: a record is a fact, replaced as a whole, never changed.
@dataclass(frozen=True, slots=True, kw_only=True)
class IdempotencyRecord:
    """One remembered request: whose key, what was asked, which transaction answered it.

    Holds IDs, a digest and a time, and no personal data: the transaction itself stays in the
    ledger, the one source of truth, and a replay reads it from there.

    Raises (on construction):
        ValueError: If key breaks IDEMPOTENCY_KEY_PATTERN, or expires_at is not a UTC datetime.
    """

    user_id: UUID
    key: str  # opaque, chosen by the client; shown in the generated repr for debugging
    fingerprint: str  # request_fingerprint() of the request
    transaction_id: UUID  # the ledger entry that answered it
    expires_at: datetime  # the transaction's timestamp + IDEMPOTENCY_KEY_TTL, set by Bank

    def __post_init__(self) -> None:
        """Check the key and the expiry, so every comparison is between aware UTC datetimes."""
        if not IDEMPOTENCY_KEY_PATTERN.fullmatch(self.key):
            # The key is left out of the message: it is client input.
            raise ValueError(
                "Idempotency key must be 1 to 255 visible ASCII characters (no spaces)"
            )
        # `is UTC`, as in Transaction: an offset of zero is not enough.
        if self.expires_at.tzinfo is not UTC:
            raise ValueError(f"expires_at must be timezone-aware UTC, got {self.expires_at!r}")

    def is_expired(self, now: datetime) -> bool:
        """Return True from expires_at on (at exactly 24 hours the key is free again)."""
        return now >= self.expires_at

    # __repr__ is the dataclass-generated one; there is no __str__: nothing here is user-facing.
