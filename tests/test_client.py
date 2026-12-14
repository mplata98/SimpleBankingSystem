"""Tests for banking.client: ClientStatus and Client."""

import re
from uuid import UUID

import pytest

from banking.client import Client, ClientStatus
from banking.exceptions import ClientClosedError, InvalidClientNameError

# ---------- ClientStatus ----------


def test_client_status_has_exactly_active_and_closed() -> None:
    assert list(ClientStatus) == [ClientStatus.ACTIVE, ClientStatus.CLOSED]
    assert [status.value for status in ClientStatus] == ["ACTIVE", "CLOSED"]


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


# ---------- repr and str ----------


def test_repr_shows_id_name_and_status() -> None:
    client = Client("Ann Smith")

    assert repr(client) == f"Client(id={client.id!r}, name='Ann Smith', status=ClientStatus.ACTIVE)"


def test_str_shows_name_status_and_id() -> None:
    client = Client("Ann Smith")

    assert str(client) == f"Ann Smith (ACTIVE, id {client.id})"
