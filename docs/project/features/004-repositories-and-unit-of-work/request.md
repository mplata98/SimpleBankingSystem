# CR: Repositories and Unit of Work

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 02 Client, CR 03 Accounts and transactions.

## Summary

Add async storage interfaces and in-memory implementations for clients, accounts and the
transaction ledger, plus a Unit of Work that commits all staged changes together or none.

## Motivation

The bank needs to store and retrieve clients ("maintains a list of all registered clients") and
keep transaction records "for auditing" ([requirements.md](../requirements.md)). The Unit of
Work makes transfers atomic (CR 07) and maps directly onto a DB transaction later (CR 16).

## Acceptance criteria

- [ ] Async `Protocol`s: `ClientRepository`, `AccountRepository`, `TransactionRepository`.
- [ ] In-memory implementations backed by dicts; unknown IDs raise `ClientNotFoundError` /
      `AccountNotFoundError`.
- [ ] `AccountRepository` can list accounts by client.
- [ ] `TransactionRepository` is **append-only** (no update or delete) and can list an account's
      transactions in time order, optionally filtered by a date range.
- [ ] A Unit of Work is used as `async with uow:`; changes are visible to others only after the
      block exits normally; if the block raises, nothing is applied.
- [ ] A test proves rollback: an exception after staging two account updates and two
      transactions leaves storage unchanged.

## Scope

- **In:** repository modules, unit-of-work module, tests.
- **Out:** users/login storage (CR 11), idempotency storage (CR 12), audit storage (CR 13), SQLite (CR 16).

## Learning goals

`typing.Protocol` (structural typing vs Java interfaces), `async def`, async context managers
(`__aenter__` / `__aexit__`, Python's try-with-resources), the Unit of Work pattern.

## Notes / constraints

Repositories store copies or treat objects so that uncommitted changes can't leak; the architect
should pick and explain the approach.
