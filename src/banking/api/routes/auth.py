"""Routes under /auth: log in with the OAuth2 password flow and get an access token."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.security import OAuth2PasswordRequestForm

from banking.api.dependencies import BankDep, SettingsDep
from banking.api.errors import problem_responses
from banking.api.schemas.auth import TokenOut
from banking.api.schemas.problems import ErrorCode
from banking.api.security import authenticate, create_access_token
from banking.transaction import utc_now

router = APIRouter(prefix="/auth", tags=["auth"])


# The one route without a token: this is where the token comes from.
@router.post(
    "/token",
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED, ErrorCode.VALIDATION_ERROR),
)
async def log_in(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    bank: BankDep,
    settings: SettingsDep,
    response: Response,
) -> TokenOut:
    """Exchange a username and password (an HTML form, as OAuth2 requires) for a bearer token.

    Wrong credentials, an unknown username and an inactive user all give the same 401.
    """
    # Depends() with no argument: FastAPI builds the form class from its __init__ parameters.
    user = await authenticate(bank, form.username, form.password)
    lifetime = settings.access_token_lifetime
    token = create_access_token(
        user.id,
        secret_key=settings.jwt_secret_key.get_secret_value(),
        lifetime=lifetime,
        now=utc_now(),  # the real time, never the Bank's clock: PyJWT checks exp against it
    )
    response.headers["Cache-Control"] = "no-store"  # RFC 6749 §5.1: a token is never cached
    return TokenOut(access_token=token, expires_in=lifetime // timedelta(seconds=1))
