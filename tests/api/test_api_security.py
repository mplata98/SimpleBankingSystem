"""Tests for api/security.py: password hashing, access tokens and authenticate()."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pwdlib.exceptions import UnknownHashError

# _dummy_hash is private, and imported on purpose: it pins a security property (unknown
# usernames cost a real verify) that no public behaviour shows.
from banking.api.security import (
    _dummy_hash,
    authenticate,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
    warm_up,
)
from banking.bank import Bank
from banking.exceptions import AuthenticationError
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import PasswordHash, User
from helpers import FIXED_TIME, TEST_PASSWORD, TEST_PASSWORD_HASH, TEST_SECRET_KEY, keep_active

LIFETIME = timedelta(minutes=30)


def now() -> datetime:
    """The real time: PyJWT checks exp against it, so a token stamped earlier is expired."""
    return datetime.now(UTC)


# Hashing. Argon2 is slow on purpose (tens of ms): these tests reuse TEST_PASSWORD_HASH where
# they can.


def test_hash_password_returns_an_argon2id_hash() -> None:
    assert TEST_PASSWORD_HASH.startswith("$argon2id$")


def test_hash_password_never_returns_the_password() -> None:
    assert TEST_PASSWORD not in TEST_PASSWORD_HASH


def test_hash_password_salts_every_hash() -> None:
    # A random salt per hash: equal passwords don't give equal hashes.
    assert hash_password(TEST_PASSWORD) != TEST_PASSWORD_HASH


def test_verify_password_accepts_the_right_password() -> None:
    assert verify_password(TEST_PASSWORD, TEST_PASSWORD_HASH) is True


def test_verify_password_rejects_a_wrong_password() -> None:
    assert verify_password("wrong-password-0000", TEST_PASSWORD_HASH) is False


def test_verify_password_with_unknown_hash_format_raises() -> None:
    # A corrupt stored hash is a data bug, not a wrong password: it must not look like False.
    with pytest.raises(UnknownHashError):
        verify_password(TEST_PASSWORD, PasswordHash("not-a-hash"))


# Tokens. Decoding with the key and a pinned algorithm list is the pattern to copy; never
# decode with verify_signature=False.


def test_access_token_round_trips_the_user_id() -> None:
    user_id = uuid4()
    token = create_access_token(user_id, secret_key=TEST_SECRET_KEY, lifetime=LIFETIME, now=now())

    assert decode_access_token(token, secret_key=TEST_SECRET_KEY) == user_id


def test_access_token_holds_only_sub_iat_and_exp() -> None:
    user_id = uuid4()
    issued = now()
    token = create_access_token(user_id, secret_key=TEST_SECRET_KEY, lifetime=LIFETIME, now=issued)

    claims = jwt.decode(token, TEST_SECRET_KEY, algorithms=["HS256"])

    # No role: the user is loaded on every request, so a role change takes effect at once.
    assert claims == {
        "sub": str(user_id),
        "iat": int(issued.timestamp()),
        "exp": int((issued + LIFETIME).timestamp()),
    }
    assert jwt.get_unverified_header(token)["alg"] == "HS256"


def test_expired_access_token_raises_token_has_expired() -> None:
    # Stamped at the tests' fixed 2026-01-15 clock: long expired by the real time.
    token = create_access_token(
        uuid4(), secret_key=TEST_SECRET_KEY, lifetime=LIFETIME, now=FIXED_TIME
    )

    with pytest.raises(AuthenticationError, match=re.escape("Token has expired")):
        decode_access_token(token, secret_key=TEST_SECRET_KEY)


def test_access_token_signed_with_another_key_raises() -> None:
    token = create_access_token(
        uuid4(), secret_key="another-secret-key-" + "1" * 45, lifetime=LIFETIME, now=now()
    )

    with pytest.raises(AuthenticationError, match=re.escape("Could not validate credentials")):
        decode_access_token(token, secret_key=TEST_SECRET_KEY)


@pytest.mark.parametrize(
    ("key", "algorithm"),
    [(TEST_SECRET_KEY, "HS384"), (TEST_SECRET_KEY, "HS512"), (None, "none")],
    ids=["HS384", "HS512", "alg-none"],
)
def test_access_token_signed_with_another_algorithm_raises(key: str | None, algorithm: str) -> None:
    # The right key and valid claims: only the algorithm is wrong. Decoding pins ["HS256"] and
    # never trusts the token's own "alg" header.
    issued = now()
    claims = {"sub": str(uuid4()), "iat": issued, "exp": issued + LIFETIME}
    token = jwt.encode(claims, key, algorithm=algorithm)

    with pytest.raises(AuthenticationError, match=re.escape("Could not validate credentials")):
        decode_access_token(token, secret_key=TEST_SECRET_KEY)


@pytest.mark.parametrize("missing", ["sub", "iat", "exp"])
def test_access_token_without_a_required_claim_raises(missing: str) -> None:
    issued = now()
    claims = {"sub": str(uuid4()), "iat": issued, "exp": issued + LIFETIME}
    del claims[missing]
    token = jwt.encode(claims, TEST_SECRET_KEY, algorithm="HS256")

    with pytest.raises(AuthenticationError, match=re.escape("Could not validate credentials")):
        decode_access_token(token, secret_key=TEST_SECRET_KEY)


def test_access_token_with_non_uuid_sub_raises() -> None:
    issued = now()
    claims = {"sub": "ann.smith", "iat": issued, "exp": issued + LIFETIME}
    token = jwt.encode(claims, TEST_SECRET_KEY, algorithm="HS256")

    with pytest.raises(AuthenticationError, match=re.escape("Could not validate credentials")):
        decode_access_token(token, secret_key=TEST_SECRET_KEY)


# authenticate(): the users are stored directly through the unit of work, with the real hash.


async def stored(new_uow: UnitOfWorkFactory, user: User) -> User:
    """Store ``user`` and return it."""
    async with new_uow() as uow:
        await uow.users.add(user)
    return user


async def test_authenticate_returns_the_active_user(
    bank: Bank, new_uow: UnitOfWorkFactory, user: User
) -> None:
    await stored(new_uow, user)

    authenticated = await authenticate(bank, "ann.smith", TEST_PASSWORD)

    assert authenticated.id == user.id


async def test_authenticate_ignores_the_case_of_the_username(
    bank: Bank, new_uow: UnitOfWorkFactory, user: User
) -> None:
    await stored(new_uow, user)

    authenticated = await authenticate(bank, "Ann.Smith", TEST_PASSWORD)

    assert authenticated.id == user.id


@pytest.mark.parametrize(
    ("username", "password", "arrange"),
    [
        ("ann.smith", "wrong-password-0000", keep_active),
        ("nobody", TEST_PASSWORD, keep_active),
        ("ann smith", TEST_PASSWORD, keep_active),
        ("ann.smith", TEST_PASSWORD, User.deactivate),
    ],
    ids=["wrong-password", "unknown-user", "malformed-username", "inactive-user"],
)
async def test_authenticate_rejects_wrong_password_unknown_user_and_inactive_user_alike(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    user: User,
    username: str,
    password: str,
    arrange: Callable[[User], None],
) -> None:
    arrange(user)
    await stored(new_uow, user)

    # One message for every case: the answer never tells which usernames exist.
    with pytest.raises(AuthenticationError, match=re.escape("Incorrect username or password")):
        await authenticate(bank, username, password)


async def test_authenticate_unknown_username_verifies_against_the_dummy_hash(bank: Bank) -> None:
    before = _dummy_hash.cache_info()

    with pytest.raises(AuthenticationError):
        await authenticate(bank, "nobody", TEST_PASSWORD)

    # Hits plus misses: holds whether or not an earlier test already computed the hash.
    after = _dummy_hash.cache_info()
    assert after.hits + after.misses == before.hits + before.misses + 1


def test_warm_up_computes_the_dummy_hash_once() -> None:
    _dummy_hash.cache_clear()  # the cache is process-wide: start from "not computed"

    warm_up()
    warm_up()

    info = _dummy_hash.cache_info()
    assert (info.misses, info.currsize) == (1, 1)
    assert _dummy_hash().startswith("$argon2id$")


def test_dummy_hash_is_not_a_known_password() -> None:
    # Random per process: no password literal hides in the code.
    assert verify_password(TEST_PASSWORD, _dummy_hash()) is False
