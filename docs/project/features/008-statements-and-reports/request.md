# CR: Statements and reports

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 06 Deposits and withdrawals (CR 07 optional: transfers simply appear).

## Summary

Generate a per-account statement and a bank-wide balance report.

## Motivation

"Transaction History & Statements" and "display the balance of all clients" in
[requirements.md](../requirements.md).

## Acceptance criteria

- [ ] `await bank.statement(account_id, start=None, end=None)` returns a frozen `Statement` with
      the account, the period, the opening balance, the transactions oldest first, total in,
      total out and the closing balance.
- [ ] Opening balance + total in − total out == closing balance (tested).
- [ ] Without a date range the statement covers the full history.
- [ ] `str(statement)` prints a readable text statement (one line per transaction).
- [ ] There is no combined cross-currency statement; each account has its own.
- [ ] `await bank.balances_report()` returns every client with their accounts and balances, plus
      a total per currency across the bank.

## Scope

- **In:** `src/banking/statement.py`, report method(s) on `Bank`, tests.
- **Out:** PDF/CSV export, pagination.

## Learning goals

Building read models, `sum()` with `Decimal` and a start value, `itertools.groupby` /
`collections.defaultdict`, readable `__str__` formatting.
