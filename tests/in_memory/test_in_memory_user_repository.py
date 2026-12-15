"""Tests for banking.in_memory.user_repository: what only the in-memory class has.

The UserRepository contract is tested for every backend in
tests/shared/test_shared_user_repository.py.
"""

from banking.in_memory import InMemoryUserRepository
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User


def test_repr_shows_counts_not_usernames(user: User) -> None:
    admin = User(username="admin", password_hash=user.password_hash, role=Role.ADMIN)
    repository = InMemoryUserRepository(
        committed={user.id: user}, staged={admin.id: admin}, deleted=set()
    )

    # Counts only: usernames are personal data, and reprs end up in logs.
    assert repr(repository) == "InMemoryUserRepository(users=2, staged=1, deleted=0)"
    assert "ann.smith" not in repr(repository)


def test_repr_counts_live_staged_and_deleted_users(user: User) -> None:
    admin = User(username="admin", password_hash=user.password_hash, role=Role.ADMIN)
    repository = InMemoryUserRepository(
        committed={user.id: user, admin.id: admin}, staged={}, deleted={user.id}
    )

    # The deleted user is still in the committed map until commit, but no longer counted.
    assert repr(repository) == "InMemoryUserRepository(users=1, staged=0, deleted=1)"


# delete (CR 15): the ChainMap can't delete a committed entry, so the repository keeps
# tombstones that every read skips (read-your-writes).


async def test_delete_of_a_user_staged_in_this_block_unstages_it(
    new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with new_uow() as uow:
        await uow.users.add(user)
        await uow.users.delete(user.id)
        seen = repr(uow.users)

    # staged=0: no staged copy of a user that won't exist. Only the repr can show it.
    assert seen == "InMemoryUserRepository(users=0, staged=0, deleted=1)"
