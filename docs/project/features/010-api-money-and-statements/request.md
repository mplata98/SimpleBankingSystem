# CR: API for money operations, statements and reports

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 06, CR 07, CR 08 and CR 09.

## Summary

Expose deposits, withdrawals, transfers, statements and the balances report over HTTP.

## Acceptance criteria

- [ ] `POST /accounts/{id}/deposits` and `POST /accounts/{id}/withdrawals` with
      `{"amount": "10.00", "currency": "USD"}` return the created transaction (201).
- [ ] `POST /transfers` with `from_account_id`, `to_account_id`, `amount`, `currency`, optional
      `title` returns both transactions / the transfer ID (201).
- [ ] `GET /accounts/{id}/statement?from=&to=` returns the statement.
- [ ] `GET /admin/balances` returns all clients' balances with per-currency totals.
- [ ] Every error from CR 06–08 returns the documented status and `code` (tested per error).
- [ ] Amounts in requests are accepted only as strings with at most 2 decimals; amounts in responses are strings.

## Scope

- **In:** routes and schemas for transactions, transfers, statements, reports; tests; update `api-errors.md` if new codes appear.
- **Out:** auth (CR 11), idempotency (CR 12).
