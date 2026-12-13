"""Response schema of the login endpoint (OAuth2 password flow)."""

from typing import Literal

from pydantic import BaseModel


class TokenOut(BaseModel):
    """The access token response of RFC 6749 §5.1, as OAuth2 clients (and /docs) expect it."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # seconds until the token expires
