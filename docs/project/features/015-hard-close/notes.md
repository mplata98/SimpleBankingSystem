# Notes for CR-015: Hard close (anonymise client)

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-14 / 2026-12-14
- **Commit:** `feat: add hard close that anonymises a closed client (CR-015)` on
  `feature/015-hard-close`, stacked on 3306513 (CR-014); the hash is in `git log` for this file

An admin can now hard-close a `CLOSED` client with `POST /clients/{id}/anonymise` (`200 OK`,
`ClientOut`). In one unit of work, under the client's lock only, `Bank.anonymise_client` deletes
the customer login (the username becomes free), replaces the client's name with
`"Anonymised client"` in the client record and in the ledger's `client_name` snapshots, sets the
status to `ANONYMISED` and writes a `CLIENT_ANONYMISED` audit entry; balances, ledger entries,
titles, the audit log and idempotency records are kept. This was the last version 1.0.0 CR
(CR 16 was dropped), so the release guard's `v1_unfinished()` now returns `[]`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | New `ClientNotClosedError` (`client_not_closed`) and `ClientAnonymisedError` (`client_anonymised`), both 409. |
| `src/banking/__init__.py` | Re-exports both exceptions and lists them in `__all__`. |
| `src/banking/client.py` | `ANONYMISED_CLIENT_NAME`, `ClientStatus.ANONYMISED`, `Client.anonymise()` (requires `CLOSED`); stale "CR 15 will..." comments updated. |
| `src/banking/repositories.py` | Protocols gain `TransactionRepository.redact_client_name` and `UserRepository.delete` (with the "callers serialise writes" rule); the ledger is "append-only with one exception", the audit log "strictly append-only". |
| `src/banking/in_memory/transaction_repository.py` | `redact_client_name` with `dataclasses.replace` (keeps IDs and order). |
| `src/banking/in_memory/user_repository.py` | Tombstones: `deleted` constructor argument, `_exists` / `_live_users` helpers used by every read, `delete`, `add` rejects an ID deleted in the same block (review S1), repr shows counts. |
| `src/banking/in_memory/unit_of_work.py` | `InMemoryStorage.deleted_users`; `apply()` removes tombstoned users after the users' update (`pop(id, None)`); docstring notes `apply()` is an upsert. |
| `src/banking/bank.py` | `anonymise_client` (client lock only, one unit of work, four writes); class docstring with lock invariant 1. |
| `src/banking/api/schemas/problems.py` | Two new `ErrorCode`s. |
| `src/banking/api/errors.py` | Problem types and domain-error mappings for both exceptions. |
| `src/banking/api/routes/clients.py` | `POST /{client_id}/anonymise` (admin only). |
| `tests/test_exceptions.py`, `tests/test_package.py` | Messages of the new exceptions; `__all__` pin updated. |
| `tests/test_client.py`, `tests/test_account.py` | `anonymise` rules; opening an account for an anonymised client is refused. |
| `tests/in_memory/test_in_memory_transaction_repository.py` | `redact_client_name`: fields, IDs and order kept, staged entries included. |
| `tests/in_memory/test_in_memory_user_repository.py` | `delete`, tombstones hidden from every lookup, unstage, freed username, re-adding a deleted ID raises (S1). |
| `tests/in_memory/test_in_memory_unit_of_work.py` | Delete and redaction committed on exit, discarded on error; unknown tombstone is a no-op. |
| `tests/test_bank.py` | `anonymise_client`: check order, atomicity per write, privacy sweep over every store, audit entry, races (twice; against money operations on closed accounts); fakes gain the new methods. |
| `tests/api/test_api_clients.py`, `tests/api/test_api_errors.py`, `tests/api/test_api_main.py` | Endpoint tests, error mapping, route lists. |
| `tests/api/test_api_auth.py` | Anonymised login gets 401; old token and password fail after the username is registered again. |
| `docs/project/architecture.md` | Status, client/transaction/user bullets, tombstones in Storage, the two lock invariants in Concurrency, erased/kept summary, exception tree, 409 row, key design decisions. |
| `docs/project/api-errors.md` | Sections for `client_not_closed` and `client_anonymised`; `client_closed` and `username_taken` notes updated. |
| `docs/python-guide/06-pythonic-practices.md` | §3: changing a frozen record with `dataclasses.replace`. |
| `docs/python-guide/08-async.md` | `ChainMap` paragraph: the ledger's one redaction and deletes with tombstones. |
| `docs/project/inbox/15-hard-close.md` → `docs/project/features/015-hard-close/request.md` | CR moved unchanged (100% rename). |
| `docs/project/features/015-hard-close/` | `plan.md`, `reviews/`, `notes.md`. |
| `docs/project/features/README.md` | Row 015 set to Done (needed in this commit for the release guard). |

Not changed: `scripts/release_guard.py` (`V1_CR_COUNT = 15`), `release-please-config.json`,
`.release-please-manifest.json`, the version in `pyproject.toml`, `CHANGELOG.md`. No
`Release-As` anywhere.

## Decisions and deviations from the plan

Design decisions (plan revision 2, all on defaults; the ones marked **owner** are still pending
with the owner and a fix commit can follow if they disagree):

- **Q1 (owner, changes the agreed design):** the ledger's `client_name` snapshots are redacted to
  the placeholder by one narrow operation, `redact_client_name`. The ledger becomes "append-only
  with one documented exception"; the audit log stays strictly append-only. Fallback: drop the
  call and the method.
- **Q2 (owner):** transfer titles are kept (financial record, on both halves of a transfer); the
  risk that a title contains a name is noted.
- **Q3:** the placeholder is `"Anonymised client"`, the same for every client.
- **Q4:** the deleted login's username becomes free; tokens carry the user ID, so old tokens get 401.
- **Q5 (owner, departs from the CR 11 note):** the delete does not take `_users_lock`; a delete
  can't break the unique-username invariant.
- **Q6 (owner, changes the storage design):** deletes are expressed as a tombstone set in staged
  storage, applied after the users' update in `apply()`.
- **Q7:** idempotency records of the deleted login are kept (no personal data).
- **Q8 (owner, beyond the CR):** anonymising twice returns `409 client_anonymised`.
- **Q9 to Q14:** `200 OK` with `ClientOut`; audit details `{"user_id": ...}`; only the client's
  lock; a closed client without a login is a `RuntimeError`; fixed check order; no
  `Idempotency-Key` on the endpoint.
- **Lock invariants (plan review S1):** 1. every write to a client or a customer's login holds
  that client's lock (because `apply()` is an upsert, a stale update would resurrect a deleted
  login); 2. no ledger entry is appended for a `CLOSED` account. Written into
  `architecture.md` Concurrency, but not into `CLAUDE.md` (left to the owner).
- **Process:** branch stacked on `feature/014-closing-accounts-and-clients` (3306513) at the
  owner's request; one plan review round (no Must-fix); one code review round, with the S1 fix
  verified by the developer instead of a second round.

Deviations from the plan during implementation (all judged justified in code review 1):

1. The anonymised-client `Account.open` test lives in `tests/test_account.py` (one test file per module).
2. `test_api_routes_are_exactly_the_documented_endpoints` gains the new route (required).
3. `api-errors.md` has no 409 table; the two new sections were added and the `client_closed` and
   `username_taken` sections corrected.
4. Extra tests, fixtures and helpers (`deposit_at` keyword parameters, `login_of`, `closed_*` fixtures).
5. `InMemoryUserRepository.get` checks `_exists` first instead of catching `KeyError` (LBYL is
   safe here: no `await` between check and read).
6. Extra comment and docstring updates that replaced "CR 15 will..." or "append-only, like the
   ledger" wording.

The fixes round added one behaviour not in the plan: `add` rejects an ID deleted in the same
block (code review S1).

## Review outcome

Plan review 1 (approved with changes, 0 Must-fix), all resolved in plan revision 2:

- **S1** write down the lock invariants behind "client lock only": done in the plan,
  docstrings and `architecture.md` Concurrency, plus a race test against money operations on
  closed accounts.
- **S2** privacy test `repr()`s every value in every store: done.
- **S3** API test telling a deleted login from a disabled one (old token and password fail after
  the username is reused): added; the old test renamed as a regression test.
- **S4** stale docs and docstrings, and the `__all__` pin in `test_package.py`: all updated.
- **S5** mutations R, S, T (and U) and repr counts in the unstage test: added and verified.

Code review 1 (verdict ready, 0 Must-fix):

- **S1** `InMemoryUserRepository.add` accepted an ID added, deleted and added again in one unit
  of work, which was then silently dropped at commit (unreachable from `Bank`): fixed by also
  checking the tombstones; test `test_add_of_a_user_deleted_in_this_block_raises_value_error`
  written first; the mutation was killed and reverted.
- Nice-to-know N1 to N6 not acted on (see Follow-ups).

## Tests

- 1260 tests pass (1179 before this CR; +81), 100% coverage of the package, including every
  changed module (1842 statements and 308 branches at code review 1).
- `ruff check .`, `ruff format --check .` and `mypy` (strict) clean; working-tree gitleaks scan clean.
- Mutations A to U from the plan, 15 re-run by the reviewer, and the S1 mutation were all
  killed and reverted (checked with `cmp`).
- `python scripts/release_guard.py` passes; with row 015 Done, `v1_unfinished()` returns `[]`
  (checked by the scribe).

## Lessons learned

- **Changing a frozen dataclass with `dataclasses.replace`**: copies every field, including the
  `id` from a `default_factory`, and re-runs `__post_init__`; `copy.replace` needs 3.13.
  [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate)
- **`ChainMap` can't delete a committed entry; tombstones can, but only if every writer is
  serialised** (an upsert commit would resurrect the record).
  [08 §7 the Unit of Work](../../../python-guide/08-async.md#a-real-async-context-manager-the-unit-of-work)
- **Lock invariants instead of more locks**: one client lock suffices because of two written-down
  rules; a race test pins invariant 2.
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks)
- **Dicts keep insertion order**, so replacing a value under the same key keeps statement order.
  [08 §7 the Unit of Work](../../../python-guide/08-async.md#a-real-async-context-manager-the-unit-of-work)
- **EAFP vs LBYL**: LBYL is fine in `get` because no `await` sits between check and read.
  [06 §7 EAFP vs LBYL](../../../python-guide/06-pythonic-practices.md#eafp-vs-lbyl)
- **`repr` shows counts, never contents**, so personal data stays out of logs; the privacy test
  sweeps `repr()` of every stored value.
  [06 §3 `__repr__` vs `__str__`](../../../python-guide/06-pythonic-practices.md#__repr__-vs-__str__)
- **`next()` with a default over a generator** for "first match or None".
  [06 §9 idioms](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony)
- **Parametrized tests over every lookup and every failing write** (atomicity per write).
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste)
- **Mapping new domain errors to HTTP centrally** and admin-only routes.
  [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place),
  [09 §8 role checks](../../../python-guide/09-fastapi.md#role-checks-on-the-router)
- **Tokens carry the user ID, not the username**, so a reused username can't inherit an old token.
  [09 §8 JWT](../../../python-guide/09-fastapi.md#jwt-what-is-in-the-token-and-the-pinned-algorithm)
- **AI workflow:** open questions with defaults under autopilot, flagged for the owner; a
  reviewer prototyping risky claims in a scratch copy; mutation checks listed in the plan;
  skipping a second review round when the fix is small and verified.
  [Claude guide 05, the flow](../../../claude-guide/05-feature-workflow.md#the-flow)
- **Not in the guide yet:** chained comparisons (`a == b != c`, code review N2) and mutation
  testing as a technique (only mentioned in 08 §5). See Follow-ups.

## Follow-ups

- **Owner decisions:** confirm or change Q1 (ledger name redaction), Q2 (titles kept), Q5 (no
  `_users_lock` for the delete), Q6 (tombstones) and Q8 (`409 client_anonymised` on a repeat).
  A change becomes a fix commit or a new CR (for example "redact the anonymised client's own
  transfer titles").
- **Code review Nice-to-know items, as small CRs:** N1 note that LBYL in `get` is deliberate;
  N2 split the chained comparison in `test_anonymised_clients_username_can_be_registered_again`
  into two assertions; N3 replace the `login_of` helper with a one-line `get_by_client(...) is None`
  test and drop leftover parentheses in `test_anonymise_client_twice_returns_409_client_anonymised`;
  N4 reword the 409 description in `api-errors.md` to cover irreversible states; N5 nothing to
  do (already explained in 06 §3); N6 done by this record (row 015 Done, guard re-run: `[]`).
- **Rebase the stack onto `main`:** `main` (6e793cf) contains none of the feature commits;
  `feature/015-hard-close` is stacked on `feature/014-closing-accounts-and-clients` (3306513).
  The owner pushes and merges the stack into `main` through pull requests in order.
- **Add the two lock invariants to `CLAUDE.md`'s Async conventions** (every write to a client or
  its login holds the client's lock; no ledger entry for a `CLOSED` account); left to the owner.
  `architecture.md` already has them.
- **Python guide:** add chained comparisons (06 §9 or §10) and a short section on mutation
  checks (07 §8 or §9).
- **Inbox README:** the "Planned CRs for version 1.0.0" table still reads as a plan; consider
  marking all fifteen as done with links to their feature folders.
- **Later CRs (from the plan):** automatic hard close after a retention period (needs a system
  actor); reserving the placeholder name for anonymised clients; any new write to a client or
  login must keep lock invariant 1.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator), 2026-12-14 16:11

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - `/implement-cr` (run under the owner's autopilot) moved the CR from `docs/project/inbox/15-hard-close.md` to `request.md` unchanged (git records it as a rename).
  - `plan.md` and `notes.md` were copied fresh from `_template/`; `reviews/` created (holds only the template `README.md`).
  - Branch `feature/015-hard-close` was created from `feature/014-closing-accounts-and-clients` (commit 3306513), stacked on CR-014 as the owner asked, instead of from `main`.
  - The CR depends on CR 14 (Closing accounts and clients), Done. It lists automatic hard close after a retention period as out of scope. It does not mention CR 16; CR 16 (SQLite persistence) was dropped by the owner, and the CR text stays unchanged.
  - This is the last version 1.0.0 CR still to be done.
- **Decisions:** Stack the branch on `feature/014-closing-accounts-and-clients` rather than branching from `main` (owner's request).
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-14 16:19

- **Outcome:** `plan.md` revision 1 written, status Draft; Q1, Q2, Q5, Q6 flagged and Q8 goes beyond the CR, all on defaults until the owner replies.
- **What happened:**
  - Domain: `ClientStatus.ANONYMISED`, the constant `ANONYMISED_CLIENT_NAME = "Anonymised client"` (Q3) and `Client.anonymise()`, which requires `CLOSED`. Two new 409 errors in `exceptions.py`: `ClientNotClosedError` (`client_not_closed`) and `ClientAnonymisedError` (`client_anonymised`).
  - Repositories: `UserRepository.delete`, implemented with tombstones (a `deleted_users: set[UUID]` in `InMemoryStorage`'s staging area, skipped by every read, removed from committed users in `apply()`), and `TransactionRepository.redact_client_name(client_id, *, placeholder=...)`, which replaces only `client_name` on that client's entries.
  - Service: `Bank.anonymise_client` checks existence, takes only the client lock (no account locks, no `_users_lock`) and, in one unit of work, deletes the login, redacts the ledger name snapshots, updates the client and writes a `CLIENT_ANONYMISED` audit entry with `{"user_id": ...}` (Q10, Q11). Check order (Q13): ID guards, unknown client, lock, `client.anonymise()`, then the login lookup (a closed client without a login is a `RuntimeError`, Q12).
  - API: `POST /clients/{id}/anonymise` returns `200 OK` with `ClientOut` (Q9). The plan has an erased/kept table (login deleted; name redacted in the client and the ledger; ledger entries, titles, audit log and idempotency records kept), a test plan per acceptance criterion, and mutation checks A to Q.
  - Release guard: `V1_CR_COUNT` is not changed; step 11 checks that `v1_unfinished()` returns `[]` once row 015 is Done.
- **Decisions:** All on defaults, flagged for the owner (the orchestrator asks the owner in the thread and continues on the defaults):
  - Q1 (changes the agreed design): redact the ledger `client_name` snapshots. This is a documented exception to "append-only, no updates or deletes, ever"; the CR leaves this to the architect. Fallback: drop the redaction call and method.
  - Q2: transfer titles are kept, as part of the financial record on both halves of a transfer, even though they may contain names (risk noted).
  - Q5 (departs from the CR 11 note): no `_users_lock` for the delete, because a delete can't break the unique-username invariant; the username becomes free (Q4).
  - Q6 (changes the storage design): a tombstone set, so users get a delete through the staged `ChainMap`.
  - Q8 (beyond the CR): anonymising twice returns `409 client_anonymised`.
  - Q7: idempotency records of the deleted login are kept (no personal data).
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-14 16:26

- **Outcome:** Approved with changes: 0 Must-fix, 5 Should-fix, 8 Nice-to-know. Next: architect revision 2.
- **What happened:**
  - The reviewer checked the risky claims with a throwaway prototype (a scratch copy of `src/banking` with the plan's code patched in, outside the repository). All confirmed: a failed unit of work drops the tombstones and the redaction; `dataclasses.replace` keeps the transaction IDs and statement order; the privacy sweep over all six stores is clean; a keyed replay returns the redacted entry; the freed username can be registered again (new user ID); the race test logs exactly one `CLIENT_ANONYMISED`; mutation L (no client lock) is caught; the release guard passes once row 015 is Done, with `V1_CR_COUNT` unchanged (15).
  - The prototype also found a risk the plan doesn't mention: `InMemoryStorage.apply()` upserts users, so a stale `users.update` staged by another unit of work and committed after the delete would bring the login back (the same applies to a stale client update and the old name). No code path can do this today.
  - Should-fix: S1, write down the lock invariants that "client lock only" depends on (every write to a client or a customer's login holds that client's lock; no ledger entry is appended for a CLOSED account), in Q11/Risks, `architecture.md` Concurrency and the `UserRepository.delete` docstring. S2, the privacy test should `repr()` every value in every store instead of hand-picked fields. S3, add an API test that tells deleted from disabled: after the username is registered again, the old token and the old password get 401 and the new password gets 200; rename the other login test as a regression test. S4, stale docs and docstrings ("append-only, like the ledger" in `AuditLogRepository`, `architecture.md` lines on the append-only rule, "until CR 15", the 409 row, the in-memory user repository class docstring), and adding both exceptions to `test_package`'s `__all__` becomes a definite step. S5, mutations R (redaction reads only committed entries), S (`get_by_client` reads only committed entries) and T (audit `details` without `user_id`), and the unstage test asserts the repr's `staged=`/`deleted=` counts, with a note that `apply()` must pop tombstones after the update.
  - Nice-to-know: N1 `placeholder: str` lets the redaction be used as a general ledger rename (alternative: write the constant inside the repository); N2 an active client can be given the placeholder name; N3 why dict and `ChainMap` keep statement order; N4 over HTTP a replay looks unchanged because `TransactionOut` has no `client_name`; N5 `deleted_users` is always empty on committed storage, by convention; N6 an optional race test for the closed-account invariant; N7 the Done row must be in the feature's commit for the guard, and no `Release-As` is added; N8 `dataclasses.replace` rather than `copy.replace` (3.13+).
- **Decisions:** None by the owner yet. Q1, Q2, Q5, Q6 and Q8 are still open with the owner; work continues on the plan's defaults.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, unchanged)

### 4. Plan revision 2 (architect), 2026-12-14 16:29

- **Outcome:** `plan.md` revision 2 written; all five Should-fix items (S1 to S5) and N1 to N8 applied; design unchanged.
- **What happened:**
  - S1: two lock invariants are written down throughout the plan (Q5, Q6, Q11, Reasoning §4/§5, Risks, the `UserRepository.delete`, `apply()` and `Bank` docstrings, `architecture.md` Concurrency, a note for later CRs): every write to a client or a customer's login holds that client's lock (because `apply()` is an upsert), and no ledger entry is appended for a CLOSED account. New race test `test_anonymise_client_racing_money_operations_on_its_closed_accounts` (also covers N6).
  - S2: the privacy test now `repr()`s every value in every committed store, plus `str()` of audit entries.
  - S3: new test `test_old_token_and_password_fail_after_the_username_is_registered_again`; the earlier 401 test is renamed as a regression test; the token-only test is dropped.
  - S4: stale docs listed in Changes by file and step 9 (`AuditLogRepository` docstring becomes "strictly append-only, unlike the ledger"; `InMemoryUserRepository` class docstring; `get_by_client` docstring; `architecture.md` lines on the ledger/audit append-only rule and the `client_anonymised` 409 row). Adding both new exceptions to `test_package.py`'s `__all__` check is now a definite step-1 change.
  - S5: mutations R, S, T and U added; the unstage test asserts the repr's counts, with a separate "never committed" test; `apply()` removes tombstoned users after the update, with a comment.
  - N1 to N8 applied, including N7: row 015 must say `Done` in the feature's commit before the release guard check (no `Release-As`, `V1_CR_COUNT` unchanged).
- **Decisions:** Design unchanged. Q1, Q2, Q5, Q6 and Q8 stay with the owner, defaults kept.
- **Artifacts:** [plan.md](plan.md) (revision 2, see its Revision history), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan approved (owner), 2026-12-14 16:29

- **Outcome:** Plan pre-approved under the owner's autopilot; implementation can start.
- **What happened:**
  - No second plan review round: review 1 had no Must-fix, and revision 2 only applies the reviewer's items without design changes (same precedent as CR 13 and CR 14).
  - Q1, Q2, Q5, Q6 and Q8 were put to the owner in the thread; no reply yet, so work continues on the plan's defaults.
- **Decisions:** Proceed on revision 2 with the defaults for Q1 (redact ledger `client_name` snapshots), Q2 (keep transfer titles), Q5 (no `_users_lock` for the delete), Q6 (tombstone set in staged storage) and Q8 (anonymising twice returns `409 client_anonymised`). Any later owner reply that changes these will be logged as its own step.
- **Artifacts:** [plan.md](plan.md) (revision 2)

### 6. Implementation (developer), 2026-12-14 16:43

- **Outcome:** Plan steps 1 to 11 done; 1259 tests (+80), 100% coverage; ruff, mypy (83 files) and the working-tree gitleaks scan clean; release guard passes. Next: code review 1.
- **What happened:**
  - Built, test-first: the two new exceptions, `Client.anonymise`, ledger name redaction (`TransactionRepository.redact_client_name`), `UserRepository.delete` with tombstones (`apply()` removes tombstoned users after the update), `Bank.anonymise_client` (client lock only, one unit of work), the `POST /clients/{id}/anonymise` route, and docs (`architecture.md`, `api-errors.md`, guide pages 06 and 08).
  - `git diff --stat`: 28 tracked files changed, 1447 insertions, 102 deletions (11 source files, 13 test files, 4 docs plus the backlog row); the CR move to `request.md` is staged as a rename.
  - Mutations A to U were each applied, killed by the tests and reverted (checked with `cmp`). P survived at first because it was applied wrongly; applied as the plan describes, it is killed.
  - `v1_unfinished()` still lists 015, as expected, until row 015 is set to Done in the feature's commit.
- **Decisions:** Deviations from the plan, as reported by the developer:
  1. The test for an anonymised client's open account lives in `tests/test_account.py`.
  2. The route list in `tests/api/test_api_main.py` now includes the new route.
  3. `api-errors.md` has sections for the two new errors, and its `client_closed` and `username_taken` notes are updated.
  4. Small extra tests and helpers were added (`deposit_at` parameters, a `login_of` helper).
  5. `InMemoryUserRepository.get` checks for the user before reading instead of catching `KeyError`.
  6. Some existing comments and docstrings were updated.
  - Q1, Q2, Q5, Q6 and Q8 are still open with the owner; the plan's defaults are implemented.
- **Artifacts:** [plan.md](plan.md); source: `src/banking/{__init__,bank,client,exceptions,repositories}.py`, `src/banking/api/{errors.py,routes/clients.py,schemas/problems.py}`, `src/banking/in_memory/{transaction_repository,unit_of_work,user_repository}.py`; tests: `tests/test_{account,bank,client,exceptions,package}.py`, `tests/api/test_api_{auth,clients,errors,main}.py`, `tests/in_memory/test_in_memory_{transaction_repository,unit_of_work,user_repository}.py`; docs: `docs/project/{architecture,api-errors}.md`, `docs/python-guide/{06-pythonic-practices,08-async}.md`

### 7. Code review 1 (python-reviewer), 2026-12-14 16:47

- **Outcome:** Verdict ready: 0 Must-fix, 1 Should-fix (S1), 6 Nice-to-know. Next: developer fixes S1.
- **What happened:**
  - The reviewer re-ran the checks: 1259 tests passed, 100% coverage (1842 statements, 308 branches); `ruff check`, `ruff format --check` and `mypy` (83 files, also `--no-incremental`) clean; gitleaks over the working tree and the private-data grep clean; release guard passes. `v1_unfinished()` lists only the expected "row 015 not Done / 14 of 15". `request.md` is a 100% rename; release files and `V1_CR_COUNT = 15` unchanged.
  - 15 mutations were re-run in a scratch copy outside the repository (D, E, I, J, K, L, N, P, Q, R, S, T, U, plus `get` ignoring tombstones and `require_admin` removed from the clients router); all were caught.
  - All focus areas hold: atomicity of the four writes in one unit of work, tombstones in every lookup, `apply()` ordering, both lock invariants, no personal data left in any store, old token and password rejected after the username is reused, admin-only route, release guard, private-data rule.
  - S1: `InMemoryUserRepository.add` checks only `user.id in self._view`, so an ID added, deleted and added again in the same unit of work is accepted, hidden by every read and silently dropped at commit (reproduced in a scratch script); for a committed user the same sequence raises `ValueError`. Not reachable from `Bank` (IDs come from `uuid4()`). Fix: also check `self._deleted`, plus a test such as `test_add_of_an_id_deleted_in_this_block_raises_value_error`.
  - Nice-to-know: N1 LBYL in `get` is fine here (no `await` between check and read); N2 replace the chained comparison `a == b != c` in `test_anonymised_clients_username_can_be_registered_again` with two assertions; N3 small test-style points (`login_of` helper, leftover parentheses, the race test pins invariant 2 rather than an interleaving); N4 the 409 wording in `api-errors.md` could mention irreversible states; N5 why `dataclasses.replace` keeps the ID; N6 the scribe sets row 015 to Done in the feature's commit and the guard is re-run (expected `[]`).
  - All 6 developer deviations were judged justified; no undeclared behaviour differences (only a harmless missing docstring sentence on the in-memory `redact_client_name`).
- **Decisions:** Fix S1 in a fixes round before commit approval. Q1, Q2, Q5, Q6 and Q8 are still open with the owner; the defaults stand.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md); working tree unchanged since step 6 (`git diff --stat`: 28 files, 1447 insertions, 102 deletions).

### 8. Review fixes (developer), 2026-12-14 16:48

- **Outcome:** Code review S1 fixed; 1260 tests (+1), 100% coverage; ruff, mypy, the release guard and the gitleaks scan clean.
- **What happened:**
  - S1: `InMemoryUserRepository.add` now also checks the tombstones, so an ID deleted in the same unit of work raises `ValueError` instead of being staged and silently dropped at commit.
  - Test written first: `test_add_of_a_user_deleted_in_this_block_raises_value_error` in `tests/in_memory/test_in_memory_user_repository.py`.
  - The matching mutation (drop the tombstone check) was killed by the test and reverted (checked with `cmp`).
  - `git diff --stat` now: 28 tracked files, 1461 insertions, 103 deletions (was 1447 / 102 at code review 1).
- **Decisions:** No second code review round: the fix is one condition plus one test, and it is verified by the test and the mutation. Nice-to-know N1 to N6 not acted on (recorded as follow-ups).
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md); `src/banking/in_memory/user_repository.py`, `tests/in_memory/test_in_memory_user_repository.py`

### 9. Commit approved (owner), 2026-12-14 16:48

- **Outcome:** Commit pre-approved under the owner's autopilot; message `feat: add hard close that anonymises a closed client (CR-015)` on `feature/015-hard-close`, stacked on 3306513.
- **What happened:**
  - Row 015 in the backlog set to Done in this commit, as the release guard needs. The scribe re-ran the checks: `v1_unfinished()` returns `[]`, and `python scripts/release_guard.py` passes.
  - This completes the version 1.0.0 CRs (CR 16 was dropped). `V1_CR_COUNT` stays 15; no `Release-As` is added anywhere. Only release-please bumps the version.
  - `docs/project/inbox/` holds only `README.md`.
  - Q1, Q2, Q5, Q6 and Q8 are still pending with the owner; a fix commit can follow if they disagree.
- **Decisions:** Commit on the plan's defaults rather than wait for the owner's answers.
- **Artifacts:** Summary sections above; [../README.md](../README.md) (row 015)
