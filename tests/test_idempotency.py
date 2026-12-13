"""Tests for banking.idempotency: request fingerprints and idempotency records."""

import re
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from banking.idempotency import (
    IDEMPOTENCY_KEY_PATTERN,
    IDEMPOTENCY_KEY_TTL,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    IdempotencyRecord,
    request_fingerprint,
)
from helpers import FIXED_TIME

# The parts of one request: a deposit of 10.00 USD to some account.
BASE_PARTS = ("DEPOSIT", "4f1c2a3b-0000-4000-8000-000000000001", "10.00", "USD")


def make_record(*, key: str = "key-1", expires_at: datetime = FIXED_TIME) -> IdempotencyRecord:
    """A record with placeholder IDs; only the key and the expiry vary between tests."""
    return IdempotencyRecord(
        user_id=uuid4(),
        key=key,
        fingerprint=request_fingerprint(*BASE_PARTS),
        transaction_id=uuid4(),
        expires_at=expires_at,
    )


def test_fingerprint_is_equal_for_equal_parts() -> None:
    assert request_fingerprint(*BASE_PARTS) == request_fingerprint(*BASE_PARTS)


def test_fingerprint_is_a_sha256_hex_digest() -> None:
    assert re.fullmatch(r"[0-9a-f]{64}", request_fingerprint(*BASE_PARTS))


@pytest.mark.parametrize(
    "parts",
    [
        ("WITHDRAWAL", *BASE_PARTS[1:]),
        (BASE_PARTS[0], "4f1c2a3b-0000-4000-8000-000000000002", *BASE_PARTS[2:]),
        (*BASE_PARTS[:2], "10.01", BASE_PARTS[3]),
        (*BASE_PARTS[:3], "EUR"),
        (*BASE_PARTS, "Rent"),
        (*BASE_PARTS, None),
    ],
    ids=["operation", "account", "amount", "currency", "extra-title", "extra-none"],
)
def test_fingerprint_changes_with_every_part(parts: tuple[str | None, ...]) -> None:
    operation, *arguments = parts

    assert request_fingerprint(str(operation), *arguments) != request_fingerprint(*BASE_PARTS)


def test_fingerprint_encoding_is_unambiguous() -> None:
    # With a plain "|".join both would be "TRANSFER_OUT|a|b": a title must not fake a separator.
    assert request_fingerprint("TRANSFER_OUT", "a|b", None) != request_fingerprint(
        "TRANSFER_OUT", "a", "b"
    )


def test_fingerprint_tells_none_from_the_text_null() -> None:
    assert request_fingerprint("TRANSFER_OUT", None) != request_fingerprint("TRANSFER_OUT", "null")


@pytest.mark.parametrize("title", ["Czynsz za maj ż", "Miete für Mai €"], ids=["pl", "de"])
def test_fingerprint_accepts_non_ascii_text(title: str) -> None:
    assert request_fingerprint("TRANSFER_OUT", title) != request_fingerprint("TRANSFER_OUT", "")


def test_fingerprint_accepts_a_lone_surrogate() -> None:
    # Pydantic lets a lone surrogate through in a JSON string ("\ud800"); it can't be UTF-8
    # encoded, so the fingerprint must not try (json's ensure_ascii escapes it instead).
    assert request_fingerprint("TRANSFER_OUT", "\ud800") != request_fingerprint(
        "TRANSFER_OUT", "\ud801"
    )


@pytest.mark.parametrize(
    "key",
    ["a", "!", "~", "550e8400-e29b-41d4-a716-446655440000", "x" * MAX_IDEMPOTENCY_KEY_LENGTH],
    ids=["one-character", "lowest", "highest", "uuid", "longest"],
)
def test_key_pattern_accepts_visible_ascii_keys(key: str) -> None:
    assert IDEMPOTENCY_KEY_PATTERN.fullmatch(key)


@pytest.mark.parametrize(
    "key",
    ["", "a b", "tab\there", "klucz-ż", "x" * (MAX_IDEMPOTENCY_KEY_LENGTH + 1)],
    ids=["empty", "space", "tab", "non-ascii", "too-long"],
)
def test_key_pattern_rejects_other_keys(key: str) -> None:
    assert not IDEMPOTENCY_KEY_PATTERN.fullmatch(key)


def test_key_is_remembered_for_24_hours() -> None:
    assert timedelta(hours=24) == IDEMPOTENCY_KEY_TTL


@pytest.mark.parametrize(
    "key", ["", "a b", "x" * (MAX_IDEMPOTENCY_KEY_LENGTH + 1)], ids=["empty", "space", "too-long"]
)
def test_record_rejects_a_malformed_key(key: str) -> None:
    with pytest.raises(ValueError, match=re.escape("Idempotency key must be 1 to 255")):
        make_record(key=key)


def test_record_rejects_a_naive_expiry() -> None:
    with pytest.raises(ValueError, match=re.escape("expires_at must be timezone-aware UTC")):
        make_record(expires_at=datetime(2026, 1, 16, 9, 30))  # naive: no tzinfo


@pytest.mark.parametrize(
    "zone",
    [timezone(timedelta(hours=1)), timezone(timedelta(0), "GMT")],
    ids=["plus-one-hour", "gmt-zero-offset"],
)
def test_record_rejects_an_expiry_in_another_zone(zone: timezone) -> None:
    # The same rule as Transaction.timestamp: an offset of zero is not enough, it must be UTC.
    with pytest.raises(ValueError, match=re.escape("expires_at must be timezone-aware UTC")):
        make_record(expires_at=datetime(2026, 1, 16, 9, 30, tzinfo=zone))


def test_record_is_not_expired_just_before_expires_at() -> None:
    record = make_record(expires_at=FIXED_TIME)

    assert not record.is_expired(FIXED_TIME - timedelta(microseconds=1))


def test_record_is_expired_exactly_at_expires_at() -> None:
    record = make_record(expires_at=FIXED_TIME)

    assert record.is_expired(FIXED_TIME)


def test_record_is_expired_after_expires_at() -> None:
    record = make_record(expires_at=FIXED_TIME)

    assert record.is_expired(datetime(2027, 1, 1, tzinfo=UTC))
