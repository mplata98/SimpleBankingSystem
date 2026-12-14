# CR: Hard close (anonymise client)

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 14 Closing accounts and clients.

## Summary

Let an admin permanently remove a soft-closed client's personal data by anonymising it, while
keeping the ledger intact.

## Motivation

Personal data must be removable (like a GDPR "right to be forgotten"), but financial records can
never be deleted.

## Acceptance criteria

- [ ] `POST /api/v1/clients/{id}/anonymise` (admin only); on an `ACTIVE` client → 409 `client_not_closed`.
- [ ] The client's name is replaced with a fixed placeholder (e.g. "Anonymised client") and its
      login is deleted; the client gets status `ANONYMISED`.
- [ ] Ledger transactions are kept under the same client and account IDs. The owner's decision is
      to **never delete** them; whether historic `client_name` snapshots are also replaced is for
      the architect to propose.
- [ ] Anonymising is irreversible and is written to the audit log.

## Scope

- **In:** anonymise method, endpoint, tests, doc updates.
- **Out:** automatic hard close after a retention period (later list).
