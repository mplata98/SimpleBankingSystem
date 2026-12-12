# Notes for CR-016: SQLite persistence

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: none (dropped before planning) · Reviews: none

## Summary

- **Status:** Dropped
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `docs: drop SQLite persistence (CR-016) from version 1.0.0`, its own commit on
  `feature/005-bank-clients-and-accounts`, before the CR 05 work

The owner dropped this CR before any planning: no plan, no reviews, no code. CR 16 would have
added SQLAlchemy 2.0 async (SQLite) implementations of every repository. It is removed from the
version 1.0.0 scope because, in the owner's words, "the app is feature complete without SQL db".
The CR is kept here unchanged as a record.

## What changed

No application code or tests changed for this feature. Documentation and tooling edits that
remove the promise of CR 16:

| File | Change |
| --- | --- |
| `docs/project/inbox/16-sqlite-persistence.md` → [request.md](request.md) | CR moved unchanged into this feature folder, kept as a record |
| `docs/project/features/016-sqlite-persistence/notes.md` | This record (drop reason and decisions) |
| `docs/project/features/README.md` | Backlog row 016 added with status Dropped |
| `scripts/release_guard.py` | `V1_CR_COUNT` 16 → 15, at the owner's request; comment records the drop |
| `docs/project/inbox/README.md` | Row 16 removed from the 1.0.0 table; note added that CR 16 was dropped, linking here |
| `docs/project/architecture.md` | Roadmap now lists 15 CRs; SQLite moved to the "Later list"; references to "SQLite (CR 16)" reworded as "a database adapter, if one is ever added" |
| `docs/python-guide/06-pythonic-practices.md` | One line no longer refers to CR 16 |
| `src/banking/repositories.py` | Comment only: no longer promises CR 16 |
| `src/banking/in_memory/client_repository.py` | Comment only: no longer promises CR 16 |
| `tests/conftest.py` | Comments only: no longer promise CR 16 |

## Decisions and deviations from the plan

There was no plan. Decisions made when dropping (by the owner, or by the orchestrator carrying out
the owner's instruction):

- **Dropped from 1.0.0 (owner).** The app is feature complete without a database; persistence
  stays in-memory only.
- **Folder numbered 016, not the next free number (orchestrator).** Feature numbers keep matching
  CR numbers, so the gap is avoided and the record is easy to find.
- **CR kept, not deleted (orchestrator).** Follows the transparent-process rule: dropped features
  are committed and never removed.
- **`V1_CR_COUNT` changed 16 → 15 (owner's request).** CLAUDE.md allows only the owner to change
  it, for example when a CR is dropped; this is that case.
- **Docs and comments updated (orchestrator).** `architecture.md`, the inbox README, python-guide
  page 06 and three code comments no longer promise CR 16.
- **Historical records left unchanged (orchestrator).** Plans, reviews and notes of features
  001-004 still mention CR 16; they are a record of what was known at the time and are not
  rewritten.

## Review outcome

None: the CR was dropped before planning, so there were no plan or code reviews.

## Tests

None: no code was written. The three edits under `src/` and `tests/` are comments only.
pytest / ruff / mypy results for this drop: Not recorded.

## Lessons learned

- **Dropping a feature is part of the workflow, and the record is kept.** See
  [Claude guide 05, Everything is committed](../../../claude-guide/05-feature-workflow.md#everything-is-committed).
- **The release guard ties the version to the CR count.** Dropping a CR means the owner adjusts
  `V1_CR_COUNT`, so 1.0.0 is not blocked by a CR that will never be done (CLAUDE.md, Git section).
- **Repository Protocols keep the storage choice open.** Because `Bank` only depends on the async
  Protocols, a database adapter can still be added later without changing `Bank`; see
  `docs/project/architecture.md` (Sync core, async shell).

## Follow-ups

These earlier follow-ups pointed to CR 16 and are now **unscheduled**. Each could become a new CR
if persistence is ever added:

- Add a way to rebuild an `Account` from storage (restore balance and state without replaying
  operations).
- Make `id` a keyword-only parameter of `Client.__init__`, so a stored client can be recreated
  with its existing ID.
- Add a `check_active` guard where a rebuilt object needs it.
- Consider ID-based equality (`__eq__` / `__hash__` on `id`) for entities such as `Client`, if
  objects loaded twice from storage must compare equal.
- Optional: a new CR for SQLite persistence (SQLAlchemy 2.0 async), now on the "Later list" in
  `docs/project/architecture.md`.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Dropped (owner), 2026-12-13 00:04

- **Outcome:** CR 16 dropped from the development list and from version 1.0.0 before planning.
- **What happened:**
  - Owner, 2026-12-13: "Drop SQL lite CR from development list and 1.0.0 requirements" and
    "Like said before do not implement the last cr. the app is feature complete without SQL db".
  - CR moved unchanged from `docs/project/inbox/16-sqlite-persistence.md` to this folder as
    `request.md`.
  - `V1_CR_COUNT` in `scripts/release_guard.py` changed 16 → 15 (git diff confirms).
  - `architecture.md`, inbox README, python-guide 06 and comments in `repositories.py`,
    `in_memory/client_repository.py` and `tests/conftest.py` no longer promise CR 16
    (`git diff --stat` of tracked files: 7 files, 24 insertions, 17 deletions).
- **Decisions:** Folder numbered 016 so feature numbers match CR numbers; CR kept as a record;
  historical records of 001-004 left unchanged; follow-ups that pointed to CR 16 now unscheduled.
- **Artifacts:** [request.md](request.md), `scripts/release_guard.py`,
  `docs/project/architecture.md`, `docs/project/inbox/README.md`,
  `docs/python-guide/06-pythonic-practices.md`, `src/banking/repositories.py`,
  `src/banking/in_memory/client_repository.py`, `tests/conftest.py`
