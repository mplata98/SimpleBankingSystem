# CR inbox

Drop new change requests (CRs) here as Markdown files, one per feature, for example
`client-management.md`. Start from
[`features/_template/request.md`](../features/_template/request.md) if you like, but rough notes
are fine too.

Then run:

```
/implement-cr                                   # pick from the CRs waiting here
/implement-cr docs/project/inbox/<file>.md      # or name one
```

When `/implement-cr` picks up a CR, it **moves** the file into the new feature folder as
`docs/project/features/NNN-slug/request.md`. So this folder only ever holds work that hasn't
started yet; everything in progress or done is in the [feature backlog](../features/README.md).

## Planned CRs for version 1.0.0 (design session 2026-12-12)

The CRs below define version 1.0.0 of the app. They came out of the owner's design session; the full design is in
[architecture.md](../architecture.md). The file prefix is the **planned order**; each file's
"Depends on" line names the CRs that must be done first. `/implement-cr` assigns its own feature
number, so a feature folder's `NNN` may differ from the prefix here.

| CR | Depends on |
| --- | --- |
| 01 Money and currencies | none |
| 02 Client | 01 |
| 03 Accounts and transactions | 01, 02 |
| 04 Repositories and Unit of Work | 02, 03 |
| 05 Bank: clients and accounts | 04 |
| 06 Deposits and withdrawals | 05 |
| 07 Transfers | 06 |
| 08 Statements and reports | 06 (07 optional) |
| 09 API foundation and errors | 05 |
| 10 API: money and statements | 06, 07, 08, 09 |
| 11 Authentication and roles | 10 |
| 12 Idempotency keys | 10, 11 |
| 13 Admin audit log | 11 |
| 14 Closing accounts and clients | 06, 11, 13 |
| 15 Hard close (anonymise) | 14 |

CR 16 SQLite persistence was **dropped** from version 1.0.0 by the owner on 2026-12-13 (the app
is feature complete without a database), and **revived** on 2026-12-14 as a post-1.0.0 CR unless
the owner decides otherwise; its record is in
[`features/016-sqlite-persistence/`](../features/016-sqlite-persistence/notes.md).

Where there is freedom: 07 and 08 can swap, 09 can start right after 05, and 12 and 13 can swap.

---

<sub>[Project docs index](../README.md) · [Back to README](../../../README.md)</sub>
