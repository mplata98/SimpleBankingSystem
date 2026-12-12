# CR: Transfers between accounts

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 06 Deposits and withdrawals.

## Summary

Allow transferring money from one account to any other open account in the same currency,
atomically.

## Motivation

The owner extended the requirements with transfers. Atomicity ("all or nothing") is the key
learning point.

## Acceptance criteria

- [ ] `await bank.transfer(from_account_id, to_account_id, money, performed_by, title=None)`.
- [ ] Recorded as two transactions, `TRANSFER_OUT` on the sender and `TRANSFER_IN` on the
      receiver, sharing one `transfer_id` (double entry), plus the optional `title` (max 140 chars).
- [ ] Both balance changes and both ledger entries are committed in one unit of work: if anything
      fails, neither balance changes and no transaction is stored (proved by a test that forces a
      failure during the second write).
- [ ] Different currencies raise `CurrencyMismatchError`; the same account as sender and receiver
      raises `SameAccountTransferError`; a closed sender or receiver raises `AccountClosedError`;
      insufficient funds raise `InsufficientFundsError`.
- [ ] Both accounts' locks are taken in sorted account-ID order; a test runs A→B and B→A
      concurrently many times without deadlocking (with a timeout).

## Scope

- **In:** `Bank.transfer`, new exception(s), tests.
- **Out:** currency exchange, transfers to other banks, reversal (later list).

## Learning goals

Atomicity (ACID), double-entry bookkeeping, deadlock and lock ordering, `asyncio.timeout`.
Interview angle: within one system use a transaction; across systems use 2PC or a saga with a
compensating transaction.
