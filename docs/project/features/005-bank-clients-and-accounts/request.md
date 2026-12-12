# CR: Bank service for clients and accounts

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 04 Repositories and Unit of Work.

## Summary

Add the async `Bank` service with client and account management: create, get, list, rename
a client, and open accounts.

## Motivation

"Client Management" and "Bank Operations" in [requirements.md](../requirements.md).

## Acceptance criteria

- [ ] `Bank` receives its repositories, unit of work and clock through `__init__` (dependency injection).
- [ ] `await bank.create_client(name)` returns the new client.
- [ ] `await bank.get_client(client_id)` returns it, or raises `ClientNotFoundError`.
- [ ] `await bank.list_clients()` returns all registered clients.
- [ ] `await bank.rename_client(client_id, new_name)` changes the name; existing transactions keep
      the old `client_name`.
- [ ] `await bank.open_account(client_id, currency, initial_balance)` creates an account and,
      if the initial balance is > 0, stores the opening `DEPOSIT` in the ledger in the same unit of work.
- [ ] A client can open several accounts, including several in the same currency.
- [ ] `await bank.get_account(account_id)` and `await bank.list_accounts(client_id)`.

## Scope

- **In:** `src/banking/bank.py` (first version), tests.
- **Out:** deposits/withdrawals (CR 06), closing (CR 14), API.

## Learning goals

Async service layer, dependency injection without a framework, async tests with pytest-asyncio.
