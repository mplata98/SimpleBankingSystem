"""Tests for banking.audit: AuditAction and the immutable AuditEntry."""

import dataclasses
import re
from datetime import datetime, timedelta, timezone
from typing import Final
from uuid import UUID

import pytest

from banking.audit import AuditAction, AuditEntry
from helpers import FIXED_TIME, TEST_USER_ID

TARGET_ID: Final = UUID("11111111-1111-4111-8111-111111111111")
CLIENT_ID: Final = UUID("22222222-2222-4222-8222-222222222222")
ENTRY_ID: Final = UUID("33333333-3333-4333-8333-333333333333")


@pytest.fixture
def entry() -> AuditEntry:
    """An ACCOUNT_OPENED entry by TEST_USER_ID at FIXED_TIME, with a fixed ID."""
    return AuditEntry(
        id=ENTRY_ID,
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.ACCOUNT_OPENED,
        target_id=TARGET_ID,
        details={"client_id": str(CLIENT_ID), "currency": "USD"},
    )


def test_audit_actions_are_the_six_admin_actions() -> None:
    # No money action: deposits, withdrawals and transfers are in the ledger (CR 13, AC 5).
    assert [action.value for action in AuditAction] == [
        "CLIENT_CREATED",
        "CLIENT_RENAMED",
        "ACCOUNT_OPENED",
        "ACCOUNT_CLOSED",
        "CLIENT_CLOSED",
        "CLIENT_ANONYMISED",
    ]


def test_entry_keeps_its_fields_and_gets_a_fresh_id() -> None:
    first = AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=TARGET_ID,
    )
    second = AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_RENAMED,
        target_id=TARGET_ID,
    )

    assert first.timestamp == FIXED_TIME
    assert first.performed_by == TEST_USER_ID
    assert first.action is AuditAction.CLIENT_RENAMED
    assert first.target_id == TARGET_ID
    assert first.details == {}
    assert first.id.version == 4
    assert first.id != second.id


def test_entry_is_frozen(entry: AuditEntry) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.target_id = CLIENT_ID  # type: ignore[misc]  # frozen dataclass


def test_entry_details_are_read_only(entry: AuditEntry) -> None:
    # frozen=True is shallow: it stops `entry.details = ...`, not a write into the mapping.
    with pytest.raises(TypeError, match=re.escape("does not support item assignment")):
        entry.details["currency"] = "EUR"  # type: ignore[index]  # Mapping has no __setitem__


def test_changing_the_source_dict_changes_no_entry() -> None:
    source = {"currency": "USD"}
    entry = AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.ACCOUNT_OPENED,
        target_id=TARGET_ID,
        details=source,
    )

    source["currency"] = "EUR"

    assert entry.details == {"currency": "USD"}


@pytest.mark.parametrize(
    "timestamp",
    [
        datetime(2026, 1, 15, 9, 30),
        datetime(2026, 1, 15, 9, 30, tzinfo=timezone(timedelta(hours=1))),
        datetime(2026, 1, 15, 9, 30, tzinfo=timezone(timedelta(0), "GMT")),  # offset 0, not UTC
    ],
    ids=["naive", "plus-one-hour", "gmt-zero-offset"],
)
def test_entry_rejects_a_non_utc_timestamp(entry: AuditEntry, timestamp: datetime) -> None:
    with pytest.raises(ValueError, match=re.escape("Audit timestamp must be timezone-aware UTC")):
        # replace() builds a new entry, so __post_init__ runs again.
        dataclasses.replace(entry, timestamp=timestamp)


@pytest.mark.parametrize(
    "details",
    [{1: "USD"}, {"currency": 1}],
    ids=["key", "value"],
)
def test_entry_rejects_non_str_details(entry: AuditEntry, details: dict[object, object]) -> None:
    with pytest.raises(TypeError, match=re.escape("Audit details must map str keys to str values")):
        dataclasses.replace(entry, details=details)  # type: ignore[arg-type]  # runtime guard


def test_entries_with_equal_fields_are_equal(entry: AuditEntry) -> None:
    # replace() copies every field, the id included; details are compared too.
    copy = dataclasses.replace(entry)
    other_details = dataclasses.replace(entry, details={"currency": "EUR"})

    assert copy == entry
    assert other_details != entry


def test_entry_is_hashable(entry: AuditEntry) -> None:
    # A read-only proxy hashes the dict it wraps, which is unhashable: details are left out.
    assert hash(entry) == hash(dataclasses.replace(entry))


def test_entry_str_is_a_log_line(entry: AuditEntry) -> None:
    without_details = dataclasses.replace(entry, action=AuditAction.CLIENT_RENAMED, details={})

    assert str(entry) == (
        "2026-01-15 09:30:00 UTC ACCOUNT_OPENED 11111111-1111-4111-8111-111111111111 "
        "by 00000000-0000-4000-8000-0000000000aa "
        "(client_id=22222222-2222-4222-8222-222222222222, currency=USD)"
    )
    assert str(without_details) == (
        "2026-01-15 09:30:00 UTC CLIENT_RENAMED 11111111-1111-4111-8111-111111111111 "
        "by 00000000-0000-4000-8000-0000000000aa"
    )


def test_entry_repr_shows_every_field(entry: AuditEntry) -> None:
    assert repr(entry) == (
        "AuditEntry("
        "id=UUID('33333333-3333-4333-8333-333333333333'), "
        "timestamp=datetime.datetime(2026, 1, 15, 9, 30, tzinfo=datetime.timezone.utc), "
        "performed_by=UUID('00000000-0000-4000-8000-0000000000aa'), "
        "action=<AuditAction.ACCOUNT_OPENED: 'ACCOUNT_OPENED'>, "
        "target_id=UUID('11111111-1111-4111-8111-111111111111'), "
        "details=mappingproxy({'client_id': '22222222-2222-4222-8222-222222222222', "
        "'currency': 'USD'}))"
    )
