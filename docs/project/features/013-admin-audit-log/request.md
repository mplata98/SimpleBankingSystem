# CR: Admin audit log

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 11 Authentication and roles.

## Summary

Record every administrative action in a small append-only audit log that admins can read.

## Motivation

"The bank can maintain accurate records" in [requirements.md](../requirements.md); the owner
wants to know which admin did what.

## Acceptance criteria

- [ ] An immutable `AuditEntry`: ID, timestamp, admin user ID, action (enum, e.g. `CLIENT_CREATED`,
      `CLIENT_RENAMED`, `ACCOUNT_OPENED`, `ACCOUNT_CLOSED`, `CLIENT_CLOSED`, `CLIENT_ANONYMISED`),
      target ID, and details (e.g. old and new name).
- [ ] Append-only `AuditLogRepository` (async Protocol + in-memory).
- [ ] Each admin action is logged in the same unit of work as the action itself.
- [ ] `GET /api/v1/admin/audit-log` (admin only), newest first, with `limit`/`offset` pagination.
- [ ] Money operations are **not** duplicated here: they are already in the ledger with `performed_by`.

## Scope

- **In:** audit entry, repository, logging in `Bank` admin actions, endpoint, tests.
- **Out:** customer action logging, log export.
