"""Tests for banking.user: the User login, its username rules and its access rule."""

import re
from collections.abc import Callable
from typing import Final

import pytest

from banking.account import Account
from banking.client import Client
from banking.exceptions import InvalidUsernameError
from banking.money import Currency
from banking.user import MAX_USERNAME_LENGTH, PasswordHash, Role, User, normalize_username
from helpers import keep_active

# User knows no cryptography: any non-empty str is a hash to it. The tests that log in use the
# real TEST_PASSWORD_HASH from helpers; here a readable placeholder is enough.
HASH: Final = PasswordHash("test-password-hash")

USERNAME_RULE: Final = (
    "Invalid username: must be 3 to 32 characters: ASCII letters, digits, '.', '_' or '-', "
    "starting with a letter or digit"
)


def customer_of(client: Client, username: str = "ann.smith") -> User:
    """A customer login for ``client``."""
    return User(username=username, password_hash=HASH, role=Role.CUSTOMER, client_id=client.id)


def test_customer_user_has_role_client_and_is_active(client: Client) -> None:
    user = customer_of(client)

    assert user.username == "ann.smith"
    assert user.password_hash == HASH
    assert user.role is Role.CUSTOMER
    assert user.client_id == client.id
    assert user.is_active is True


def test_admin_user_has_no_client() -> None:
    user = User(username="admin", password_hash=HASH, role=Role.ADMIN)

    assert user.role is Role.ADMIN
    assert user.client_id is None


def test_users_get_distinct_ids(client: Client) -> None:
    first = customer_of(client)
    second = customer_of(client)

    assert first.id != second.id


@pytest.mark.parametrize(
    "username",
    ["Ann.Smith", "ANN.SMITH", "ann.smith"],
    ids=["mixed-case", "upper-case", "lower-case"],
)
def test_username_is_stored_in_lower_case(client: Client, username: str) -> None:
    user = customer_of(client, username)

    assert user.username == "ann.smith"


@pytest.mark.parametrize(
    "username",
    ["abc", "a" * MAX_USERNAME_LENGTH, "0ann", "ann_smith-2.x"],
    ids=["shortest", "longest", "leading-digit", "every-symbol"],
)
def test_valid_username_is_accepted(client: Client, username: str) -> None:
    user = customer_of(client, username)

    assert user.username == username.lower()


@pytest.mark.parametrize(
    "username",
    [
        "ab",
        "a" * (MAX_USERNAME_LENGTH + 1),
        ".ann",
        "ann smith",
        "ann.łuk",
        "Kelvin",  # KELVIN SIGN: .lower() would turn it into an ASCII "k"
        "ann.smith\n",
        "",
    ],
    ids=[
        "too-short",
        "too-long",
        "leading-dot",
        "space",
        "non-ascii",
        "kelvin-sign",
        "trailing-newline",
        "empty",
    ],
)
def test_invalid_username_raises_invalid_username_error(client: Client, username: str) -> None:
    with pytest.raises(InvalidUsernameError, match=re.escape(USERNAME_RULE)):
        customer_of(client, username)


def test_invalid_username_message_does_not_contain_it(client: Client) -> None:
    with pytest.raises(InvalidUsernameError) as caught:
        customer_of(client, "ann smith")

    assert "ann smith" not in str(caught.value)


def test_non_string_username_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("username must be a str, not int")):
        User(username=42, password_hash=HASH, role=Role.CUSTOMER, client_id=client.id)  # type: ignore[arg-type]  # runtime guard


def test_normalize_username_returns_it_in_lower_case() -> None:
    assert normalize_username("Ann.Smith") == "ann.smith"


def test_normalize_username_rejects_a_name_that_breaks_the_rules() -> None:
    with pytest.raises(InvalidUsernameError, match=re.escape("must be 3 to 32 characters")):
        normalize_username("ann smith")


def test_customer_without_client_raises_value_error() -> None:
    with pytest.raises(ValueError, match=re.escape("A CUSTOMER user needs a client_id")):
        User(username="ann.smith", password_hash=HASH, role=Role.CUSTOMER)


def test_admin_with_client_raises_value_error(client: Client) -> None:
    with pytest.raises(ValueError, match=re.escape("An ADMIN user has no client_id")):
        User(username="admin", password_hash=HASH, role=Role.ADMIN, client_id=client.id)


def test_empty_password_hash_raises_value_error(client: Client) -> None:
    with pytest.raises(ValueError, match=re.escape("password_hash must not be empty")):
        User(
            username="ann.smith",
            password_hash=PasswordHash(""),
            role=Role.CUSTOMER,
            client_id=client.id,
        )


def test_non_string_password_hash_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("password_hash must be a str, not bytes")):
        User(
            username="ann.smith",
            password_hash=b"hash",  # type: ignore[arg-type]  # runtime guard
            role=Role.CUSTOMER,
            client_id=client.id,
        )


def test_non_role_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("role must be a Role, not str")):
        User(
            username="ann.smith",
            password_hash=HASH,
            role="CUSTOMER",  # type: ignore[arg-type]  # runtime guard
            client_id=client.id,
        )


def test_non_uuid_client_id_raises_type_error(client: Client) -> None:
    with pytest.raises(TypeError, match=re.escape("client_id must be a UUID or None, not str")):
        User(
            username="ann.smith",
            password_hash=HASH,
            role=Role.CUSTOMER,
            client_id=str(client.id),  # type: ignore[arg-type]  # runtime guard
        )


def test_user_repr_does_not_show_the_password_hash(client: Client) -> None:
    user = customer_of(client)

    assert repr(user) == (
        f"User(id={user.id!r}, username='ann.smith', role=Role.CUSTOMER, "
        f"client_id={client.id!r}, is_active=True)"
    )
    assert HASH not in repr(user)


def test_user_str_shows_username_and_role(client: Client) -> None:
    user = customer_of(client)

    assert str(user) == "ann.smith (CUSTOMER)"
    assert HASH not in str(user)


# `arrange` is keep_active or the unbound User.deactivate: on the class, a method is a plain
# function of its instance, so it fits Callable[[User], None].
@pytest.mark.parametrize(
    ("role", "owns_account", "arrange", "expected"),
    [
        (Role.ADMIN, False, keep_active, True),
        (Role.CUSTOMER, True, keep_active, True),
        (Role.CUSTOMER, False, keep_active, False),
        (Role.ADMIN, False, User.deactivate, False),
        (Role.CUSTOMER, True, User.deactivate, False),
    ],
    ids=[
        "admin-any-account",
        "customer-own-account",
        "customer-foreign-account",
        "inactive-admin",
        "inactive-customer",
    ],
)
def test_can_operate(
    client: Client,
    role: Role,
    owns_account: bool,
    arrange: Callable[[User], None],
    expected: bool,
) -> None:
    other = Client("Ben Jones")
    account = Account(client.id if owns_account else other.id, Currency.USD)
    # An admin has no client; a customer is always Ann (client), so ownership varies by account.
    client_id = client.id if role is Role.CUSTOMER else None
    user = User(username="someone", password_hash=HASH, role=role, client_id=client_id)
    arrange(user)

    assert user.can_operate(account) is expected


def test_deactivate_makes_user_inactive(client: Client) -> None:
    user = customer_of(client)

    user.deactivate()

    assert user.is_active is False


def test_deactivate_twice_keeps_user_inactive(client: Client) -> None:
    user = customer_of(client)
    user.deactivate()

    user.deactivate()  # idempotent on purpose: there is no "deactivate a login" request to reject

    assert user.is_active is False


def test_user_is_active_is_read_only(client: Client) -> None:
    user = customer_of(client)

    with pytest.raises(AttributeError):
        user.is_active = False  # type: ignore[misc]  # read-only on purpose: the test proves it

    assert user.is_active is True


def test_users_are_equal_only_to_themselves(client: Client) -> None:
    user = customer_of(client)
    twin = customer_of(client)

    # An entity: identity equality, like Client. Same fields, different user.
    assert user == user
    assert user != twin
