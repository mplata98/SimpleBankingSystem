"""Request and response schemas of the client endpoints."""

from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from banking.api.security import Password
from banking.client import Client, ClientStatus

# The name rules (1 to 100 characters after stripping) live in Client only. Pydantic's
# min_length/max_length count before stripping, so a second copy here would disagree with it.
_NAME_DESCRIPTION = "1 to 100 characters after stripping surrounding whitespace."


class ClientCreate(BaseModel):
    """Request body of POST /clients: the client and its customer login."""

    # Unknown fields are an error: Pydantic ignores them by default, so a typo would pass.
    # hide_input_in_errors keeps the password out of a ValidationError's text (logs); HTTP
    # responses never show input anyway (errors.py copies only loc, msg and type).
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: str = Field(description=_NAME_DESCRIPTION, examples=["Ann Smith"])
    # The username rules live in User only, like the name rules in Client.
    username: str = Field(
        description=(
            "The customer's login: 3 to 32 characters, ASCII letters, digits, '.', '_' or '-', "
            "starting with a letter or digit. Case-insensitive; stored in lower case."
        ),
        examples=["ann.smith"],
    )
    # A SecretStr: repr and str show '**********'. The length rule is in the Password type.
    password: Password = Field(description="The initial password: 15 to 128 characters.")


class ClientRename(BaseModel):
    """Request body of PATCH /clients/{client_id}.

    A separate class from ClientCreate: they change for different reasons (registration grew
    login fields in CR 11; a rename didn't).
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
