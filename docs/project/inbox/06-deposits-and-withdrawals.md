# CR: Deposits and withdrawals

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 05 Bank service for clients and accounts.

## Summary

Let the bank deposit to and withdraw from accounts safely under concurrency, recording every
operation in the ledger.

## Motivation

"Transactions" and "Error Handling" in [requirements.md](../requirements.md).

## Acceptance criteria

- [ ] `await bank.deposit(account_id, money, performed_by)` and
      `await bank.withdraw(account_id, money, performed_by)` update the balance and append the
      returned `Transaction` to the ledger in one unit of work; both return the transaction.
- [ ] All domain errors from CR 03 propagate unchanged (invalid amount, currency mismatch,
      insufficient funds, closed account); on error nothing is stored.
- [ ] Each account has its own `asyncio.Lock`; the whole read-check-write runs inside it.
- [ ] Concurrency test: 10 concurrent withdrawals (via `asyncio.gather` or `TaskGroup`) on an
      account that can afford only 5 → exactly 5 succeed, 5 raise `InsufficientFundsError`, and the
      final balance is 0.
- [ ] Operations on different accounts don't wait for each other.

## Scope

- **In:** `Bank.deposit`, `Bank.withdraw`, the per-account lock registry, tests.
- **Out:** transfers (CR 07), idempotency (CR 12).

## Learning goals

How asyncio interleaves at `await`, the lost-update race, `asyncio.Lock` (not reentrant, one
event loop), testing concurrency.

## Notes / constraints

Single server instance only (owner's decision); locks live in memory. Multi-instance safety
comes with a real database (CR 16) and is otherwise out of scope.
