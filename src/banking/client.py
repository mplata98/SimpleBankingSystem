"""Client: a bank customer, and the statuses a client can have."""

from enum import StrEnum
from typing import Final, override
from uuid import UUID, uuid4

from banking.exceptions import ClientClosedError, InvalidClientNameError

MAX_NAME_LENGTH: Final = 100
"""Maximum length of a client name, counted after stripping surrounding whitespace."""


class ClientStatus(StrEnum):
    """Lifecycle status of a client. CR 15 adds ANONYMISED."""

    # Explicit values, as in Currency: in a StrEnum, auto() would give lower-case "active".
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Client:
    """A bank customer, identified by a random UUID.

    The client holds no money; its accounts do (see Account).

    Raises (on construction):
        TypeError: If name is not a str.
        InvalidClientNameError: If name is empty after stripping or longer than
            MAX_NAME_LENGTH (100) characters.
    """

    # __slots__ fixes the attribute set, so a typo like `client.stauts = ...` raises
    # AttributeError. `name` and `status` are not listed: they are properties that read `_name`
    # and `_status` (a name can't be both a slot and a property).
    __slots__ = ("_name", "_status", "id")

    def __init__(self, name: str) -> None:
        self._name = _validated_name(name)
        # A random UUID, not a class-level counter: no shared state, unique without coordination.
        # Final: mypy rejects any reassignment (Python does not enforce it at runtime).
        self.id: Final[UUID] = uuid4()
        self._status = ClientStatus.ACTIVE

    @property
    def name(self) -> str:
        """The client's name, stripped. Changes only through ``rename()``."""
        return self._name

    # A plain attribute until CR 14; a read-only property now that close() governs it. Every
    # reader still writes `client.status`: turning an attribute into a property changes none.
    @property
    def status(self) -> ClientStatus:
        """ACTIVE, or CLOSED after close(). Changes only through close()."""
        return self._status

    def close(self) -> None:
        """Mark the client closed, for good (there is no reopening).

        The client holds no money: Bank pays out and closes its accounts, and disables its
        login, in the same unit of work.

        Raises:
            ClientClosedError: If the client is not active.
        """
        self._require_active()
        self._status = ClientStatus.CLOSED

    def rename(self, new_name: str) -> None:
        """Change the name, with the same validation as on construction.

        Raises:
            ClientClosedError: If the client is closed (checked before the name).
            TypeError: If new_name is not a str.
            InvalidClientNameError: If new_name is empty after stripping or longer than
                MAX_NAME_LENGTH (100) characters. The current name is kept.
        """
        self._require_active()  # a closed client's record is frozen; CR 15 anonymises instead
        # Validate first, assign after: a failed rename leaves the old name, nothing to undo.
        self._name = _validated_name(new_name)

    def _require_active(self) -> None:
        """Raise ClientClosedError unless the client is ACTIVE (CR 15 adds ANONYMISED)."""
        # `is not ACTIVE` rather than `is CLOSED`: a status added later is rejected too.
        if self._status is not ClientStatus.ACTIVE:
            raise ClientClosedError(self.id)

    @override
    def __repr__(self) -> str:
        # !r quotes the name and gives UUID('...'), so the output is unambiguous.
        return f"Client(id={self.id!r}, name={self.name!r}, status=ClientStatus.{self.status.name})"

    @override
    def __str__(self) -> str:
        # The ID is included because names can repeat.
        return f"{self.name} ({self.status}, id {self.id})"

    # __eq__ and __hash__ are inherited from object: two clients are equal only if they are
    # the same object (an entity, unlike the Money value object).


def _validated_name(name: str) -> str:
    """Return the name stripped of surrounding whitespace, or raise if it is not acceptable.

    Raises:
        TypeError: If name is not a str.
        InvalidClientNameError: If name is empty after stripping or longer than
            MAX_NAME_LENGTH (100) characters.
    """
    # Type hints are not enforced at runtime, so guard untyped callers (JSON, REPL).
    if not isinstance(name, str):
        raise TypeError(f"Client name must be a str, not {type(name).__name__}")
    stripped = name.strip()  # no argument: strips all Unicode whitespace
    if not stripped:
        raise InvalidClientNameError("must not be empty")
    if len(stripped) > MAX_NAME_LENGTH:
        raise InvalidClientNameError(f"must be at most {MAX_NAME_LENGTH} characters")
    return stripped
