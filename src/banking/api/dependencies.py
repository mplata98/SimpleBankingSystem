"""Dependencies that routes receive through ``Depends``: the Bank, the settings, the user."""

from typing import Annotated, Final

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer

from banking.api.paths import TOKEN_URL
from banking.api.security import INVALID_CREDENTIALS, NOT_AUTHENTICATED, decode_access_token
from banking.api.settings import Settings
from banking.bank import Bank
from banking.exceptions import AuthenticationError, PermissionDeniedError, UserNotFoundError
from banking.user import Role, User


def get_bank(request: Request) -> Bank:
    """Return the Bank that the lifespan created for this app."""
    bank: Bank = request.app.state.bank  # request.app is typed Any: name the type once, here
    return bank


type BankDep = Annotated[Bank, Depends(get_bank)]
"""A route parameter ``bank: BankDep`` receives the app's Bank (tests override ``get_bank``)."""


def get_settings(request: Request) -> Settings:
    """Return the Settings that the lifespan read from the environment."""
    settings: Settings = request.app.state.settings
    return settings


type SettingsDep = Annotated[Settings, Depends(get_settings)]
"""A parameter ``settings: SettingsDep`` receives the app's Settings (tests override it)."""

# auto_error=False: by default a missing header raises FastAPI's own HTTPException(401), which
# would be reported as http_error. Returning None lets get_current_user raise our
# AuthenticationError, so every 401 comes from one table. The scheme still shows in OpenAPI,
# which gives /docs its Authorize button.
oauth2_scheme: Final = OAuth2PasswordBearer(tokenUrl=TOKEN_URL, auto_error=False)


async def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme)], bank: BankDep, settings: SettingsDep
) -> User:
    """Return the active user the bearer token belongs to.

    The user is loaded on every request, so a deactivated user is locked out at once, even
    with a token that has not expired yet.

    Raises:
        AuthenticationError: No token, an invalid or expired one, or an unknown or inactive
            user (401 not_authenticated).
    """
    if not token:  # None without a Bearer header; "" for "Bearer " with nothing after it
        raise AuthenticationError(NOT_AUTHENTICATED)
    user_id = decode_access_token(token, secret_key=settings.jwt_secret_key.get_secret_value())
    try:
        user = await bank.get_user(user_id)
    except UserNotFoundError:
        raise AuthenticationError(INVALID_CREDENTIALS) from None
    if not user.is_active:
        raise AuthenticationError(INVALID_CREDENTIALS)
    return user


type CurrentUserDep = Annotated[User, Depends(get_current_user)]
"""A parameter ``user: CurrentUserDep`` receives the logged-in user, or the request gets a 401."""


# async although it awaits nothing: FastAPI runs a plain `def` dependency in a worker thread,
# a thread hop for one comparison.
async def require_admin(user: CurrentUserDep) -> User:
    """Return the current user if they are an admin.

    Raises:
        PermissionDeniedError: If the user is not an admin (403 forbidden).
    """
    if user.role is not Role.ADMIN:
        raise PermissionDeniedError()
    return user


type AdminDep = Annotated[User, Depends(require_admin)]
"""A parameter ``admin: AdminDep`` receives the logged-in admin; others get a 401 or 403."""
