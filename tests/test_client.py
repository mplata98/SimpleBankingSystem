"""Tests for banking.client: ClientStatus and Client."""

import re
from collections.abc import Callable
from uuid import UUID

import pytest

from banking.client import ANONYMISED_CLIENT_NAME, Client, ClientStatus
from banking.exceptions import (
    ClientAnonymisedError,
    ClientClosedError,
    ClientNotClosedError,
    InvalidClientNameError,
)

# ---------- ClientStatus ----------


def test_client_status_has_exactly_active_closed_and_anonymised() -> None:
    assert list(ClientStatus) == [
        ClientStatus.ACTIVE,
        ClientStatus.CLOSED,
        ClientStatus.ANONYMISED,
    ]
    assert [status.value for status in ClientStatus] == ["ACTIVE", "CLOSED", "ANONYMISED"]


# ---------- Construction: ID, status, name ----------


def test_new_client_gets_uuid4_id() -> None:
    client = Client("Ann Smith")

    assert isinstance(client.id, UUID)
    assert client.id.version == 4


def test_two_clients_get_different_ids() -> None:
    first = Client("Ann Smith")
    second = Client("Bob Jones")

    assert first.id != second.id


def test_new_client_is_active() -> None:
    client = Client("Ann Smith")

    assert client.status is ClientStatus.ACTIVE


@pytest.mark.parametrize(
    "name",
    ["Ann Smith", "  Ann Smith  ", "\tAnn Smith\n", " Ann Smith"],
    ids=["already_stripped", "spaces_both_sides", "tab_and_newline", "leading_space"],
)
def test_client_name_is_stripped_of_surrounding_whitespace(name: str) -> None:
    client = Client(name)

    assert client.name == "Ann Smith"


def test_client_name_keeps_inner_whitespace() -> None:
    client = Client("Ann  Smith")

    assert client.name == "Ann  Smith"


def test_clients_with_same_name_get_different_ids() -> None:
    first = Client("Ann Smith")
    second = Client("Ann Smith")

    assert first.name == second.name
    assert first.id != second.id


# ---------- Name validation ----------


@pytest.mark.parametrize("name", ["", " ", "\t\n"], ids=["empty", "space", "tab_and_newline"])
def test_client_empty_or_blank_name_raises_invalid_client_name(name: str) -> None:
    with pytest.raises(
        InvalidClientNameError, match=re.escape("Invalid client name: must not be empty")
    ):
        Client(name)


@pytest.mark.parametrize(
    "name",
    ["a" * 101, " " + "a" * 101 + " "],
    ids=["101_characters", "101_characters_with_surrounding_spaces"],
)
def test_client_name_longer_than_100_characters_raises_invalid_client_name(name: str) -> None:
    with pytest.raises(
        InvalidClientNameError,
        match=re.escape("Invalid client name: must be at most 100 characters"),
    ):
        Client(name)


@pytest.mark.parametrize(
    "name",
    ["a" * 100, " " + "a" * 100 + " "],
    ids=["100_characters", "100_characters_with_surrounding_spaces"],
)
def test_client_name_of_exactly_100_characters_is_accepted(name: str) -> None:
    client = Client(name)

    assert client.name == "a" * 100


@pytest.mark.parametrize("value", [None, 123, b"Ann"], ids=["none", "int", "bytes"])
def test_client_non_string_name_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("Client name must be a str")):
        Client(value)  # type: ignore[arg-type]  # runtime guard against untyped callers


# ---------- Rename ----------


def test_rename_changes_name() -> None:
    client = Client("Ann Smith")

    client.rename("Ann Jones")

    assert client.name == "Ann Jones"


def test_rename_strips_surrounding_whitespace() -> None:
    client = Client("Ann Smith")

    client.rename("  Ann Jones\n")

    assert client.name == "Ann Jones"


@pytest.mark.parametrize(
    "new_name", ["", "   ", "a" * 101], ids=["empty", "blank", "101_characters"]
)
def test_rename_invalid_name_raises_invalid_client_name(new_name: str) -> None:
    client = Client("Ann Smith")

    with pytest.raises(InvalidClientNameError, match=re.escape("Invalid client name:")):
        client.rename(new_name)


def test_failed_rename_leaves_name_unchanged() -> None:
    client = Client("Ann Smith")

    with pytest.raises(InvalidClientNameError):
        client.rename("")

    assert client.name == "Ann Smith"


@pytest.mark.parametrize("value", [None, 123, b"Ann"], ids=["none", "int", "bytes"])
def test_rename_non_string_raises_type_error(value: object) -> None:
    client = Client("Ann Smith")

    with pytest.raises(TypeError, match=re.escape("Client name must be a str")):
        client.rename(value)  # type: ignore[arg-type]  # runtime guard against untyped callers


def test_name_cannot_be_assigned_directly() -> None:
    client = Client("Ann Smith")

    with pytest.raises(AttributeError):
        client.name = "Bob"  # type: ignore[misc]  # read-only property: writes go through rename()


# ---------- Close ----------


def test_close_active_client_marks_it_closed() -> None:
    client = Client("Ann Smith")

    client.close()

    assert client.status is ClientStatus.CLOSED


def test_close_closed_client_raises_client_closed() -> None:
    client = Client("Ann Smith")
    client.close()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {client.id} is closed")):
        client.close()


def test_rename_closed_client_raises_client_closed_and_keeps_name() -> None:
    client = Client("Ann Smith")
    client.close()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {client.id} is closed")):
        client.rename("Ann Jones")

    assert client.name == "Ann Smith"


def test_client_status_is_read_only() -> None:
    client = Client("Ann Smith")

    with pytest.raises(AttributeError):
        client.status = ClientStatus.CLOSED  # type: ignore[misc]  # read-only on purpose: the test proves it

    assert client.status is ClientStatus.ACTIVE


def test_rename_closed_client_checks_the_status_before_the_name() -> None:
    client = Client("Ann Smith")
    client.close()

    with pytest.raises(ClientClosedError):
        client.rename("")


# ---------- Anonymise (CR 15: hard close) ----------


@pytest.fixture
def closed_client(client: Client) -> Client:
    """Ann Smith, closed: the only state that can be anonymised."""
    client.close()
    return client


def test_anonymised_client_name_is_a_valid_client_name() -> None:
    # The placeholder passes the same rules as any name: 17 characters, nothing to strip.
    assert Client(ANONYMISED_CLIENT_NAME).name == "Anonymised client"


def test_anonymise_closed_client_replaces_name_and_marks_it_anonymised(
    closed_client: Client,
) -> None:
    closed_client.anonymise()

    assert closed_client.name == "Anonymised client"
    assert closed_client.status is ClientStatus.ANONYMISED


def test_anonymise_active_client_raises_client_not_closed_and_keeps_name(client: Client) -> None:
    with pytest.raises(
        ClientNotClosedError,
        match=re.escape(f"Client {client.id} is not closed; close it before anonymising"),
    ):
        client.anonymise()

    assert client.name == "Ann Smith"
    assert client.status is ClientStatus.ACTIVE


def test_anonymise_twice_raises_client_anonymised(closed_client: Client) -> None:
    closed_client.anonymise()

    with pytest.raises(
        ClientAnonymisedError, match=re.escape(f"Client {closed_client.id} is already anonymised")
    ):
        closed_client.anonymise()

    assert closed_client.status is ClientStatus.ANONYMISED


@pytest.mark.parametrize(
    "action",
    [lambda client: client.rename("Ann Jones"), lambda client: client.close()],
    ids=["rename", "close"],
)
def test_anonymised_client_cannot_be_renamed_or_closed(
    closed_client: Client, action: Callable[[Client], None]
) -> None:
    closed_client.anonymise()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {closed_client.id} is closed")):
        action(closed_client)

    assert (closed_client.name, closed_client.status) == (
        "Anonymised client",
        ClientStatus.ANONYMISED,
    )


# ---------- repr and str ----------


def test_repr_shows_id_name_and_status() -> None:
    client = Client("Ann Smith")

    assert repr(client) == f"Client(id={client.id!r}, name='Ann Smith', status=ClientStatus.ACTIVE)"


def test_str_shows_name_status_and_id() -> None:
    client = Client("Ann Smith")

    assert str(client) == f"Ann Smith (ACTIVE, id {client.id})"


# ---------- Given ID and restore (CR 16: rebuilding a stored client) ----------

CLIENT_ID = UUID("33333333-3333-4333-8333-333333333333")


def test_client_with_given_id_keeps_it() -> None:
    client = Client("Ann Smith", id=CLIENT_ID)

    assert client.id == CLIENT_ID


@pytest.mark.parametrize("value", [str(CLIENT_ID), 42], ids=["str", "int"])
def test_client_with_non_uuid_id_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match=re.escape("Client id must be a UUID or None, not ")):
        Client("Ann Smith", id=value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize(
    ("status", "name"),
    [
        (ClientStatus.ACTIVE, "Ann Smith"),
        (ClientStatus.CLOSED, "Ann Smith"),
        (ClientStatus.ANONYMISED, ANONYMISED_CLIENT_NAME),
    ],
    ids=["active", "closed", "anonymised"],
)
def test_client_restore_keeps_id_name_and_status(status: ClientStatus, name: str) -> None:
    restored = Client.restore(id=CLIENT_ID, name=name, status=status)

    assert restored.id == CLIENT_ID
    assert restored.name == name
    assert restored.status is status


def test_client_restore_anonymised_with_another_name_raises_value_error() -> None:
    # A corrupt or hand-edited row must not bring an erased name back (CR 15).
    with pytest.raises(
        ValueError, match=re.escape("An ANONYMISED client must bear the anonymised name")
    ):
        Client.restore(id=CLIENT_ID, name="Ann Smith", status=ClientStatus.ANONYMISED)


def test_client_restore_anonymised_with_another_name_keeps_the_name_out_of_the_message() -> None:
    with pytest.raises(ValueError, match="anonymised name") as raised:
        Client.restore(id=CLIENT_ID, name="Ann Smith", status=ClientStatus.ANONYMISED)

    assert "Ann Smith" not in str(raised.value)


def test_client_restore_active_client_may_bear_the_placeholder_name() -> None:
    # Only one direction is checked: a living person may well be called "Anonymised client".
    restored = Client.restore(id=CLIENT_ID, name=ANONYMISED_CLIENT_NAME, status=ClientStatus.ACTIVE)

    assert restored.status is ClientStatus.ACTIVE


@pytest.mark.parametrize(
    ("client_id", "status", "message"),
    [
        (str(CLIENT_ID), ClientStatus.ACTIVE, "Client id must be a UUID, not str"),
        (CLIENT_ID, "ACTIVE", "Client status must be a ClientStatus, not str"),
    ],
    ids=["str-id", "str-status"],
)
def test_client_restore_with_wrong_types_raises_type_error(
    client_id: object, status: object, message: str
) -> None:
    with pytest.raises(TypeError, match=re.escape(message)):
        Client.restore(
            id=client_id,  # type: ignore[arg-type]  # runtime guard
            name="Ann Smith",
            status=status,  # type: ignore[arg-type]  # runtime guard
        )


def test_client_restore_with_invalid_name_raises_invalid_client_name() -> None:
    # restore() runs __init__, so a stored name is validated like a new one.
    with pytest.raises(InvalidClientNameError):
        Client.restore(id=CLIENT_ID, name="   ", status=ClientStatus.ACTIVE)
