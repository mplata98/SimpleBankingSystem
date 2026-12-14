"""Tests for banking.in_memory.user_repository, through the UserRepository Protocol."""

import re
from uuid import uuid4

import pytest

from banking.client import Client
from banking.exceptions import UsernameTakenError, UserNotFoundError
from banking.in_memory import InMemoryUserRepository
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User

# As in the client repository tests: arrange in one `async with new_uow()` block and assert by
# reading in a fresh one, so the tests check what was committed.


async def test_add_then_get_returns_a_copy(new_uow: UnitOfWorkFactory, user: User) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        loaded = await uow.users.get(user.id)

    assert loaded is not user
    assert loaded.id == user.id
    assert loaded.username == "ann.smith"
    assert loaded.password_hash == user.password_hash
    assert loaded.role is Role.CUSTOMER
    assert loaded.client_id == user.client_id
    assert loaded.is_active is True


async def test_get_by_username_finds_the_user(new_uow: UnitOfWorkFactory, user: User) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        loaded = await uow.users.get_by_username("ann.smith")

    assert loaded.id == user.id


async def test_get_unknown_user_raises_user_not_found(new_uow: UnitOfWorkFactory) -> None:
    unknown_id = uuid4()

    async with new_uow() as uow:
        with pytest.raises(UserNotFoundError, match=re.escape(f"User {unknown_id} not found")):
            await uow.users.get(unknown_id)


async def test_get_by_unknown_username_raises_user_not_found(
    new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    # An exact match: lowercasing is Bank's job, so "Ann.Smith" is not found here.
    async with new_uow() as uow:
        with pytest.raises(UserNotFoundError, match=re.escape("User not found")):
            await uow.users.get_by_username("Ann.Smith")


async def test_add_same_id_twice_raises_value_error(new_uow: UnitOfWorkFactory, user: User) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"User {user.id} already exists")):
            await uow.users.add(user)


@pytest.fixture
def namesake(user: User) -> User:
    """Another user (another ID and role) whose username differs from ``user``'s only in case."""
    return User(username="Ann.Smith", password_hash=user.password_hash, role=Role.ADMIN)


async def test_add_username_taken_in_committed_data_raises_username_taken(
    new_uow: UnitOfWorkFactory, user: User, namesake: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        with pytest.raises(UsernameTakenError, match=re.escape("Username is already taken")):
            await uow.users.add(namesake)


async def test_add_username_taken_in_staged_data_raises_username_taken(
    new_uow: UnitOfWorkFactory, user: User, namesake: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)  # only staged in this block, and still counted
        with pytest.raises(UsernameTakenError, match=re.escape("Username is already taken")):
            await uow.users.add(namesake)


@pytest.mark.parametrize("value", [None, "ann.smith", uuid4()], ids=["none", "str", "uuid"])
async def test_add_non_user_raises_type_error(new_uow: UnitOfWorkFactory, value: object) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("user must be a User, not ")):
            await uow.users.add(value)  # type: ignore[arg-type]  # runtime guard


async def test_changing_a_user_after_add_changes_nothing(
    new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)
        user.deactivate()  # the repository stored a copy, not this object

    async with new_uow() as uow:
        loaded = await uow.users.get(user.id)

    assert loaded.is_active is True


async def test_update_replaces_the_stored_user(new_uow: UnitOfWorkFactory, user: User) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)

    async with new_uow() as uow:
        loaded = await uow.users.get(user.id)
        loaded.deactivate()
        await uow.users.update(loaded)

    async with new_uow() as uow:
        reloaded = await uow.users.get(user.id)
    assert reloaded.is_active is False
    assert reloaded.username == "ann.smith"


async def test_update_unknown_user_raises_user_not_found(
    new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        with pytest.raises(UserNotFoundError, match=re.escape(f"User {user.id} not found")):
            await uow.users.update(user)


@pytest.mark.parametrize("value", [None, "ann.smith", uuid4()], ids=["none", "str", "uuid"])
async def test_update_non_user_raises_type_error(new_uow: UnitOfWorkFactory, value: object) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("user must be a User, not ")):
            await uow.users.update(value)  # type: ignore[arg-type]  # runtime guard


async def test_get_by_client_returns_a_copy_of_the_login(
    new_uow: UnitOfWorkFactory, client: Client, user: User
) -> None:
    admin = User(username="admin", password_hash=user.password_hash, role=Role.ADMIN)
    async with new_uow() as uow:
        await uow.users.add(admin)  # client_id None: never a client's login
        await uow.users.add(user)

    async with new_uow() as uow:
        loaded = await uow.users.get_by_client(client.id)

    assert loaded is not None
    assert loaded is not user
    assert loaded.id == user.id


async def test_get_by_client_without_login_returns_none(new_uow: UnitOfWorkFactory) -> None:
    async with new_uow() as uow:
        loaded = await uow.users.get_by_client(uuid4())

    assert loaded is None


async def test_get_by_client_sees_staged_users(
    new_uow: UnitOfWorkFactory, client: Client, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)  # only staged in this block
        loaded = await uow.users.get_by_client(client.id)

    assert loaded is not None
    assert loaded.id == user.id


def test_repr_shows_counts_not_usernames(user: User) -> None:
    admin = User(username="admin", password_hash=user.password_hash, role=Role.ADMIN)
    repository = InMemoryUserRepository(committed={user.id: user}, staged={admin.id: admin})

    # Counts only: usernames are personal data, and reprs end up in logs.
    assert repr(repository) == "InMemoryUserRepository(users=2, staged=1)"
    assert "ann.smith" not in repr(repository)
