# CR: Closing accounts and clients (soft close)

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 06, CR 11 and CR 13.

## Summary

Let an admin close a single account, or close a whole client: remaining money is paid out, all
accounts close, the login is disabled, and all history is kept.

## Motivation

"Clients can be removed from the system" in [requirements.md](../requirements.md), read as a soft
close so records stay available for auditing.

## Acceptance criteria

- [ ] `POST /api/v1/accounts/{id}/close` (admin): allowed only at balance 0, else 409
      `account_not_empty`; the account becomes `CLOSED` and rejects further operations.
- [ ] `POST /api/v1/clients/{id}/close` (admin): for each open account with money, a
      `CLOSING_PAYOUT` transaction takes the balance to 0, recorded as "paid out externally" (no
      real integration); then every account is closed, the client becomes `CLOSED` and its login is
      disabled (`is_active = False`), all in one unit of work.
- [ ] Closed clients and accounts remain readable by admins, including their statements.
- [ ] Closing an already closed client/account → 409.
- [ ] Both actions are written to the audit log.

## Scope

- **In:** close methods on `Bank`, endpoints, tests, doc updates.
- **Out:** real external payouts, reopening, hard close (CR 15).
