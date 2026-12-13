"""Passwords and tokens: the password rule, Argon2 hashing, JWT access tokens and login.

Module-level functions, not an AuthService class: they share no state but a few constants.
Only the API layer imports this module; the domain only ever sees a PasswordHash.
"""

import asyncio
import functools
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Final
from uuid import UUID

import jwt
import pwdlib
from pydantic import AfterValidator, SecretStr

from banking.bank import Bank
from banking.exceptions import AuthenticationError, UserNotFoundError
from banking.user import PasswordHash, User

MIN_PASSWORD_LENGTH: Final = 15
"""NIST SP 800-63B-4: at least 15 characters for a password that is the only factor."""

MAX_PASSWORD_LENGTH: Final = 128
"""A generous upper bound: long passphrases are welcome, megabyte bodies are not."""

ALGORITHM: Final = "HS256"
"""The one JWT algorithm we sign with and accept."""

# The detail texts of a 401 not_authenticated (see docs/project/api-errors.md).
NOT_AUTHENTICATED: Final = "Not authenticated"
INVALID_CREDENTIALS: Final = "Could not validate credentials"
TOKEN_EXPIRED: Final = "Token has expired"
INCORRECT_LOGIN: Final = "Incorrect username or password"

# pwdlib.PasswordHash, spelled with its module, so it can't be confused with our PasswordHash
# NewType. recommended() is Argon2id with pwdlib's parameters; building it hashes nothing.
_HASHER: Final = pwdlib.PasswordHash.recommended()


def _check_password_length(password: SecretStr) -> SecretStr:
    """Return the password if its length is allowed; no composition rules (NIST)."""
    if not MIN_PASSWORD_LENGTH <= len(password.get_secret_value()) <= MAX_PASSWORD_LENGTH:
        # The message never contains the password itself.
        raise ValueError(f"must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters")
    return password


type Password = Annotated[SecretStr, AfterValidator(_check_password_length)]
"""A password field: a SecretStr (masked in repr and logs) of 15 to 128 characters."""


def hash_password(password: str) -> PasswordHash:
    """Return the Argon2id hash of the password (salted: equal passwords, different hashes).

    CPU- and memory-heavy on purpose (tens of milliseconds). From async code, call it through
    ``await asyncio.to_thread(hash_password, password)`` so the event loop keeps running.
    """
    return PasswordHash(_HASHER.hash(password))


def verify_password(password: str, password_hash: PasswordHash) -> bool:
    """True if the password matches the hash. As slow as hash_password: use a thread.

    Raises:
        pwdlib.exceptions.UnknownHashError: If password_hash is not a hash pwdlib knows. A stored
            hash that can't be parsed is a data bug, not a wrong password, so it is not caught.
    """
    return _HASHER.verify(password, password_hash)


@functools.cache
def _dummy_hash() -> PasswordHash:
    """A hash of a random password, computed once: what an unknown username is checked against.

    Cached, not computed at import: importing this module must not do the work. warm_up()
    computes it at startup.
    """
    return hash_password(secrets.token_urlsafe(32))


def warm_up() -> None:
    """Compute the dummy hash now (the lifespan calls it in a thread at startup).

    Otherwise the first unknown-username login would pay for a hash *and* a verify, and be
    measurably slower than a wrong password.
    """
    _dummy_hash()


def _verify_against_dummy(password: str) -> None:
    """Spend the time of a real verify, so an unknown username isn't faster than a known one.

    A function of its own so that _dummy_hash() runs in the worker thread too: as an argument of
    to_thread it would be evaluated on the event loop, before the thread starts.
    """
    verify_password(password, _dummy_hash())


async def authenticate(bank: Bank, username: str, password: str) -> User:
    """Return the active user with these credentials.

    Raises:
        AuthenticationError: Unknown or malformed username, wrong password or inactive user,
            all with the one message "Incorrect username or password".
    """
    try:
        user = await bank.get_user_by_username(username)
    except UserNotFoundError:
        # Still verify (FastAPI's documented pattern): the response then takes as long as for a
        # wrong password, so its timing doesn't reveal which usernames exist.
        await asyncio.to_thread(_verify_against_dummy, password)
        raise AuthenticationError(INCORRECT_LOGIN) from None
    # The password first, then is_active, for the same reason: every failure costs one verify.
    if not await asyncio.to_thread(verify_password, password, user.password_hash):
        raise AuthenticationError(INCORRECT_LOGIN)
    if not user.is_active:
        raise AuthenticationError(INCORRECT_LOGIN)
    return user


def create_access_token(
    user_id: UUID, *, secret_key: str, lifetime: timedelta, now: datetime
) -> str:
    """Return a signed JWT for the user, valid from ``now`` for ``lifetime``.

    The claims are sub (the user ID as a str: PyJWT requires a str sub), iat and exp. No role:
    the user is loaded on every request, so a role change or deactivation applies at once.
    ``now`` is a parameter so callers pass the real time; PyJWT checks exp against it.
    """
    claims = {"sub": str(user_id), "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str, *, secret_key: str) -> UUID:
    """Return the user ID in a valid token.

    The algorithm list is pinned, never read from the token's own header: that stops the
    "alg: none" and algorithm-confusion attacks.

    Raises:
        AuthenticationError: "Token has expired" for an expired token; "Could not validate
            credentials" for any other invalid token, a missing claim, or a sub that is not a
            UUID.
    """
    try:
        claims = jwt.decode(
            token,
            secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
        )
        return UUID(claims["sub"])
    except jwt.ExpiredSignatureError:  # a subclass of InvalidTokenError: catch it first
        raise AuthenticationError(TOKEN_EXPIRED) from None
    except (jwt.InvalidTokenError, ValueError):  # ValueError: a sub that is not a UUID
        raise AuthenticationError(INVALID_CREDENTIALS) from None
