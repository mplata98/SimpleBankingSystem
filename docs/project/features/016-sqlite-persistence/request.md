# CR: SQLite persistence

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 04 (technically); planned **last**, low priority, after all other CRs.

## Summary

Add SQLite-backed implementations of every repository using SQLAlchemy 2.0 async, so data
survives a restart, without changing `Bank`.

## Acceptance criteria

- [ ] SQLAlchemy async (`aiosqlite`) implementations of all repositories (clients, accounts,
      transactions, users, idempotency, audit log) satisfying the same Protocols.
- [ ] The Unit of Work maps onto a database transaction (commit/rollback).
- [ ] A setting chooses in-memory or SQLite; tests run the shared repository tests against both.
- [ ] Concurrency safety for transfers and withdrawals is handled at the database level (the
      architect proposes transactions/row locking or optimistic `version` columns).
- [ ] Schema creation/migrations approach documented (e.g. Alembic or create-all for now).

## Scope

- **In:** SQL repositories, models, configuration, tests, docs.
- **Out:** PostgreSQL, multiple server instances.

## Learning goals

SQLAlchemy 2.0 async (the Python counterpart of JPA/Hibernate), database transactions, optimistic
locking.
