"""Tests for banking.in_memory.account_repository: what only the in-memory class has.

The AccountRepository contract is tested for every backend in
tests/shared/test_shared_account_repository.py.
"""

from banking.account import Account
from banking.client import Client
from banking.in_memory import InMemoryAccountRepository
from banking.money import Currency


def test_account_repository_repr_shows_counts(account: Account, client: Client) -> None:
    eur = Account(client.id, Currency.EUR)
    repository = InMemoryAccountRepository(committed={account.id: account}, staged={eur.id: eur})

    assert repr(repository) == "InMemoryAccountRepository(accounts=2, staged=1)"
