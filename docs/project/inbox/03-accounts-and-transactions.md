# CR: Accounts and transactions

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 01 Money and currencies, CR 02 Client.

## Summary

Add the `Account` (one currency, a balance, deposits and withdrawals) and the immutable
`Transaction` record that every balance change produces.

## Motivation

Deposits, withdrawals, the transaction record and the "balance managed by properties" criterion
in [requirements.md](../requirements.md). A client can own several accounts, including more than
one in the same currency.

## Acceptance criteria

- [ ] `Account` has a `uuid4` ID, `client_id`, `currency`, status `AccountStatus` (`OPEN`, `CLOSED`)
      and a read-only `balance` `@property` (a `Money`); there is no balance setter.
- [ ] `deposit(money, ...)` and `withdraw(money, ...)` change the balance and **return** a
      `Transaction`; they don't store history themselves (the ledger is CR 04).
- [ ] Zero/negative or over-2-decimal amounts raise `InvalidAmountError`; a currency different
      from the account's raises `CurrencyMismatchError`.
- [ ] Withdrawing more than the balance raises `InsufficientFundsError`; the balance is unchanged.
- [ ] Operations on a `CLOSED` account raise `AccountClosedError`.
- [ ] `Transaction` is a frozen dataclass with: `id`, `account_id`, `client_id`, `client_name`
      (snapshot at that moment), `type`, `amount` (`Money`), `timestamp` (timezone-aware UTC),
      `balance_after`, `performed_by` (user ID), and optional `transfer_id` and `title`.
- [ ] `TransactionType` enum contains `DEPOSIT`, `WITHDRAWAL`, `TRANSFER_IN`, `TRANSFER_OUT`,
      `CLOSING_PAYOUT` (the last three are used by later CRs).
- [ ] Opening an account with an initial balance > 0 produces an opening `DEPOSIT` transaction;
      initial balance 0 produces none; a negative one raises `InvalidAmountError`.
- [ ] The timestamp comes from an injectable clock (`Callable[[], datetime]`), so tests use a fixed time.
- [ ] `__repr__` and `__str__` on `Account` and `Transaction`.

## Scope

- **In:** `src/banking/account.py`, `src/banking/transaction.py`, new exceptions, tests.
- **Out:** storage, locks, transfers (CR 07), closing logic (CR 14).

## Learning goals

`@property` without a setter, frozen dataclasses, `Enum`, timezone-aware datetimes, passing a
function as a dependency (instead of Java's `Clock` interface).

## Notes / constraints

Invariant to test: the balance always equals the sum of the account's transactions (deposits and
transfers in minus withdrawals, transfers out and payouts). Until auth (CR 11) exists, callers
pass a fixed "system" user ID as `performed_by`.
