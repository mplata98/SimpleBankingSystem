"""Response schema of the logged-in user (GET /me)."""

from typing import Self
from uuid import UUID

from pydantic import BaseModel

from banking.user import Role, User


class UserOut(BaseModel):
    """A user in responses: never the password hash, and not is_active (an inactive user
    can't call the API at all)."""

    id: UUID
    username: str
    role: Role
    client_id: UUID | None  # None for an admin, who has no client

    @classmethod
    def from_domain(cls, user: User) -> Self:
        """Build the response schema from a domain User."""
        return cls(id=user.id, username=user.username, role=user.role, client_id=user.client_id)
