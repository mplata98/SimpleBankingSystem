"""Tests for banking.in_memory.client_repository: what only the in-memory class has.

The ClientRepository contract is tested for every backend in
tests/shared/test_shared_client_repository.py.
"""

from banking.client import Client
from banking.in_memory import InMemoryClientRepository


def test_client_repository_repr_shows_counts() -> None:
    ann, bob, cara = Client("Ann Smith"), Client("Bob Jones"), Client("Cara Lee")
    repository = InMemoryClientRepository(
        committed={ann.id: ann, bob.id: bob}, staged={cara.id: cara}
    )

    # Counts only: client names are personal data, and reprs end up in logs.
    assert repr(repository) == "InMemoryClientRepository(clients=3, staged=1)"
