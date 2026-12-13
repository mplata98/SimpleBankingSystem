"""Request and response schemas of the client endpoints."""

from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from banking.client import Client, ClientStatus

# The name rules (1 to 100 characters after stripping) live in Client only. Pydantic's
# min_length/max_length count before stripping, so a second copy here would disagree with it.
_NAME_DESCRIPTION = "1 to 100 characters after stripping surrounding whitespace."


class ClientCreate(BaseModel):
    """Request body of POST /clients."""

    # Unknown fields are an error: Pydantic ignores them by default, so a typo would pass.
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description=_NAME_DESCRIPTION, examples=["Ann Smith"])


class ClientRename(BaseModel):
    """Request body of PATCH /clients/{client_id}.

    The same field as ClientCreate today, but a separate class: they change for different
    reasons (registration will grow login fields; a rename won't).
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description=_NAME_DESCRIPTION, examples=["Ann Jones"])


class ClientOut(BaseModel):
    """A client in responses. A client holds no money, so there is no balance."""

    id: UUID
    name: str
    status: ClientStatus

    @classmethod
    def from_domain(cls, client: Client) -> Self:
        """Build the response schema from a domain Client."""
        return cls(id=client.id, name=client.name, status=client.status)
