# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 against
> `request.md`, `architecture.md`, `CLAUDE.md` (including the release hard rule), the python-guide
> pages 06 to 09 and the current code on `feature/015-hard-close` (CRs 01 to 14).

## Summary

This is a careful plan. The table of what is erased and what is kept is the right place to start,
every acceptance criterion maps to tests, and the risky design points (the ledger redaction, the
tombstones, client lock only, username reuse, the release guard) are each argued with a
fallback. I checked the risky claims with a throwaway prototype: a scratch copy of `src/banking`
with the plan's code patched in, run with the project's venv (Python 3.14). The copy and the
prototype are not in the repository. Results:

| Claim | Prototype result |
| --- | --- |
| A failed unit of work drops the tombstone and the redaction | Confirmed: after an exception in the block the login is still committed and no `client_name` changed |
| Read-your-writes in the block (`get_by_client` is `None` after `delete`) | Confirmed |
| A user added and deleted in the same block is never committed; its username can be re-added in that block | Confirmed |
| `ChainMap.pop(key, None)` on a key that is only committed returns `None` and leaves the committed map alone | Confirmed |
| `dataclasses.replace` on the `slots=True, kw_only=True` frozen `Transaction` keeps `id`; each entry is equal to its old self except for `client_name`; other clients' entries are the same objects | Confirmed |
| Statement order is kept for equal timestamps (every test uses `fixed_clock`) | Confirmed: `dict.update` on an existing key keeps the key's position, and so does the `ChainMap` view |
| No personal data left: `repr()` of every value in all six committed stores, plus `str()` of every audit entry, has no `"Ann Smith"`, `"Ann Jones"` (after a rename) or `"ann.smith"` | Confirmed |
| A keyed replay (admin, before the close) returns the redacted entry; a new key or a transfer into the closed account gets `AccountClosedError` | Confirmed |
| Username reuse: a new client can register the freed username and gets a new user ID | Confirmed |
| Race (`YieldingUnitOfWork`): two `anonymise_client` calls, a deposit, a transfer in, a keyed replay and two statements all at once | One `Client`, one `ClientAnonymisedError`, two `AccountClosedError`s, the replay succeeds; exactly one `CLIENT_ANONYMISED`; every statement saw only the old names (no mix of old and new) |
| Mutation L (no client lock) | Detected: 2 `CLIENT_ANONYMISED` entries |
| Release guard once 015 is `Done` (copy of the guard, backlog, configs) | `v1_unfinished() == []`, `V1_CR_COUNT == 15`, the guard passes; before `Done` a `Release-As: 1.0.0` fails as it should |
| **Not in the plan:** a stale staged `users.update` from another unit of work, committed after the delete, brings the deleted login back | **Confirmed (S1)**: `apply()` does an upsert, so a late update undoes the delete. No code path can do this today. |

## Must fix

None.

## Should fix

### S1. State the lock invariant the design depends on; a stale user write would undo the delete

**Where:** plan Q5, Q11, Reasoning §5, Risks; the docstrings of `UserRepository.delete` and
`InMemoryStorage.apply`; `architecture.md` Concurrency.

**What:** Q5 says "the one write to that user is serialised by the client's lock", and §5 says
nobody else writes this client's ledger entries. Both are true today. The plan doesn't say that
tombstones make this a correctness requirement, though. `InMemoryStorage.apply()` does
`self.users.update(changes.users)`, an upsert. Suppose unit of work X reads the login and stages
`users.update(user)`. Then `anonymise_client` commits the delete, and then X commits. The deleted
login is back, with its username and hash. The prototype reproduces this with two raw units of
work. A database would do better: its `UPDATE` would match 0 rows. The same holds for
`clients.update`: a stale staged client would bring back the old name. Today every user and
client write (`close_client`, `rename_client`, `anonymise_client`) holds the client's lock, and
admin logins are never deleted, so this can't happen. It is a hidden rule that the next CR
(a password change, a re-activation, an "unlock user") could break without noticing.

**Standard:** 08-async ("a lock protects an invariant, not a method"; the lock encloses the
commit); CLAUDE.md async conventions (guard read-check-write sequences).

**Fix (wording for Q11 / Risks and `architecture.md` Concurrency):**

```text
anonymise_client holds only the client's lock. That is enough because of two invariants,
which later CRs must keep:
1. Every write to a client record or to a customer's login (users.update / delete) holds that
   client's lock. In memory, apply() is an upsert: a staged update committed after a delete
   would bring the deleted login back.
2. No ledger entry is ever appended for a CLOSED account (Account checks its status inside the
   account lock). So once CLOSED is committed, the client's ledger entries are final.
```

Add one line to `UserRepository.delete`'s docstring as well ("callers serialise every write to
this user, e.g. with the client's lock; an update staged elsewhere and committed later would
restore it"). Optionally, pin invariant 2 with one race test (see N6).

**Why:** a tombstone has the same weakness as any soft "deleted" flag in a hand-written unit of
work in Java: it only works if nobody writes the row back. If the rule is written down, the next
architect can see it. If it isn't, the "right to be forgotten" could be undone without anyone
seeing it.

### S2. Make the privacy sweep generic: `repr()` every stored value, not hand-picked fields

**Where:** Test plan AC2, `test_anonymise_client_leaves_no_personal_data_in_storage`, and
"Notes for the tests", "The privacy sweep".

**What:** the plan joins chosen fields: client names, ledger `client_name`, usernames,
`str(audit entry)` and `repr(idempotency record)`. That proves the fields we already thought of.
The test exists to catch the field nobody thought of, for example a future `Transaction` or
`Account` field that copies the name. In the prototype, `repr()` of every value in every committed
store works and passes. `User.__repr__` contains the username and `Transaction.__repr__` contains
`client_name` and `title`, so nothing is lost.

**Standard:** 07-testing (test behaviour, not implementation; no logic in tests: a comprehension
inside `join` is fine).

**Fix:**

```python
stores = (storage.clients, storage.accounts, storage.transactions,
          storage.users, storage.idempotency, storage.audit_log)
stored_text = " ".join(repr(value) for store in stores for value in store.values())
stored_text += " ".join(str(entry) for entry in storage.audit_log.values())

assert personal_text not in stored_text
```

**Why:** an erasure test should check the property you want ("the name is nowhere") and not
"the name is not in the five places I listed". When someone adds a new store or field, the test
then fails without anyone having to remember to update it.

### S3. The two "anonymised login" API tests can't tell deleted from disabled

**Where:** Test plan AC2, API: `test_anonymised_clients_login_returns_401_like_a_wrong_password`,
`test_anonymised_clients_token_is_rejected`.

**What:** after CR 14 a closed client's login is already inactive. `authenticate` and
`get_current_user` give the same 401 for an inactive user as for an unknown one. That is
deliberate, and `test_closed_clients_login_returns_401_like_a_wrong_password` already covers it.
Both tests would still pass if mutation D were applied (the delete forgotten). They are useful
as regression tests, but they don't test AC2's "login is deleted" over HTTP. Only
`test_anonymised_clients_username_can_be_registered_again_over_http` does.

**Standard:** 07-testing (every acceptance criterion needs a test that fails without the
behaviour).

**Fix:** make one of them the case where delete and disable differ:

```text
test_old_token_is_rejected_after_its_username_is_registered_again:
  arrange: anonymise; create a new client with the same username (another password)
  act:     call GET /api/v1/... with the OLD token; log in with the old and the new password
  assert:  old token -> 401; old password -> 401; new password -> 200
```

Name the other one as what it is: a regression test showing that anonymising leaves the closed
client's 401 behaviour unchanged.

**Why:** a test that passes both with and without the feature only shows that nothing broke.
It doesn't show that the feature exists. This test also covers Q4's safety argument (tokens
carry IDs, not usernames) with the risky case itself.

### S4. Missed spots in "Changes by file" (docs and docstrings)

**Where:** plan, "Changes by file".

**What:** these still say "append-only, no updates" or "until CR 15" and are not listed:

- `src/banking/repositories.py:205`: `AuditLogRepository` docstring, *"append-only, like the
  ledger. There is deliberately no update or delete."* The ledger now has an exception, so "like
  the ledger" becomes ambiguous. Suggested: *"strictly append-only: no update or delete, ever
  (unlike the ledger, whose name snapshots a hard close redacts)."*
- `docs/project/architecture.md:424` puts the ledger and the audit log in one sentence
  ("The ledger and the audit log are append-only: no updates or deletes, ever"). The plan says
  "Storage: rewritten", but make sure the split keeps the audit log *strict*.
- `docs/project/architecture.md:279` says a closed client's "username stays taken until CR 15
  deletes the login". Update it to the implemented behaviour.
- `docs/project/architecture.md:896`: the 409 row already lists `client_not_closed`. Add
  `client_anonymised`.
- `src/banking/in_memory/user_repository.py` class docstring: the plan says "class docstring
  says so" (Risks, tombstones), but "Changes by file" only lists the methods. Add the docstring.
- `tests/test_package.py` *does* pin `__all__` exactly (line 56), so drop the "only if": the
  step must add both exception names.

**Standard:** CLAUDE.md Documentation rules ("when you add a ... design decision, update the
matching page").

**Why:** an exception to a rule is only safe if every place that states the rule mentions it.
A stale "no updates, ever" in a Protocol docstring would lead a future reader to the wrong
conclusion.

### S5. Gaps in the mutation list, and what the "unstage" test can observe

**Where:** "Mutation checks"; Test plan AC2, `test_delete_of_a_user_staged_in_this_block_unstages_it`.

**What:**

- No mutation covers the redaction reading only committed entries. Add
  **R: `redact_client_name` iterates `self._view.maps[1].values()`** → must fail
  `test_redact_client_name_includes_entries_staged_in_this_block`.
- J covers one read. Add **S: `get_by_client` iterates `self._view.values()`** → must fail
  `test_delete_hides_the_user_from_every_lookup[get_by_client]`. This read decides whether
  `anonymise_client` sees the login.
- Add **T: the audit `details` lose `user_id`** (`details={}`) → must fail
  `test_anonymise_client_logs_client_anonymised_with_the_deleted_login`.
- The unstage in `delete` (`self._view.pop(user_id, None)`) is redundant for correctness as
  long as `apply()` pops tombstones *after* `users.update`. Without it the staged user is still
  removed at commit, and every read already skips the tombstone. So the test can only see it
  through the staged count (`repr(...)` shows `staged=0`). Say so in the test plan: assert the
  repr's `staged=`/`deleted=` counts plus "absent after commit". Also note in `apply()` that the
  pop must come after the update. Then if someone drops the unstage *and* reorders `apply()`, a
  user added and deleted in one block isn't committed.

**Standard:** 07-testing (mutation checks prove each test can fail).

**Why:** a mutation list is a map of "which test guards which line". Lines no mutation touches
are the ones a refactor can break without any test noticing.

## Nice to know

### N1. `placeholder: str` makes the "narrow" operation a general ledger rename

`redact_client_name(client_id, *, placeholder=...)` accepts *any* string. A later caller could
use it to "fix" names after a rename, which is exactly the general rewrite §3 wants to rule out.
Another option is `anonymise_client_entries(client_id)`, with the repository writing
`ANONYMISED_CLIENT_NAME` itself. The "one source" argument still holds, because `Client.anonymise()`
reads the same constant. The plan's version is easier to fake and to unit-test with other values,
so this is a trade-off, not a defect. Make the choice on purpose and mention it in Alternatives.
(Java analogy: a method `redact(id)` vs `setName(id, anyString)` on a DAO.)

### N2. The placeholder is a valid name for an active client too

Q3 notes that `"Anonymised client"` meets the name rules, so an admin can create or rename a
*live* client to that exact name. A balances report would then show two "Anonymised client"
rows, only one of which really is anonymised. The `status` field is the truth, and the skip
condition `entry.client_name != placeholder` stays harmless. Still, the owner may want to reserve
the name later (a one-line check in `_validated_name`). Worth one line in Risks.

### N3. Why the redaction keeps statement order (Python dict detail)

Statements sort by timestamp with a stable sort, and every test shares one fixed timestamp. So
the order *is* the ledger dict's insertion order. Two things keep it. First, `dict.update` on an
existing key replaces the value but keeps the key's position (insertion order is the language
guarantee since Python 3.7). Second, `ChainMap.__iter__` builds its key order from the last map
to the first, so a staged key that shadows a committed one keeps the committed position. The
prototype confirmed both. Java's `LinkedHashMap.put` on an existing key behaves the same way.

### N4. Over HTTP a replay looks exactly like the original

`TransactionOut` never exposes `client_name` (CR 10 Q5), so a keyed replay after the hard close
returns the same JSON as before it. The redaction only shows in the domain test
(`test_keyed_retry_after_anonymise_replays_the_redacted_entry`), which is the right layer for it.

### N5. `deleted_users` on the committed storage is always empty, by convention only

Putting the tombstone set on `InMemoryStorage` keeps `apply(changes)` to one argument, which is
neat. The cost is a field that has meaning only on a staging instance. A short assertion in a
test (`storage.deleted_users == set()` after a commit) or a comment on the field is enough.
Another option is `apply(changes, *, deleted_users=...)`, but it isn't needed.

### N6. Optional: one race test for invariant 2 (S1)

The prototype ran `anonymise_client` together with a deposit, a transfer *into* the closed
account, a keyed replay and two statements, through `racing_bank`. Both money operations got
`AccountClosedError`, the replay succeeded, and the committed ledger had no stale name. As a test
(`test_anonymise_client_racing_money_operations_on_its_closed_accounts`) it would catch a future
change that lets entries be appended for closed accounts, which is the assumption behind "client
lock only".

### N7. Release guard: verified, plus one ordering point

`scripts/release_guard.py` counts `Done` rows (with `**` stripped) against `V1_CR_COUNT = 15`.
It treats `Dropped` as finished but doesn't count it as `Done`, and checks that the inbox holds
only `README.md`. With row 015 `Done`, 001 to 015 make 15 and 016 is `Dropped`, so
`v1_unfinished()` returns `[]` and the guard passes. I checked this on a copy. The plan's step 11
is correct and changes nothing. One ordering point: the row has to say `Done` *in the feature's
commit* (CR 14 did the same, in `3306513`), so the scribe sets it before the commit and step 11
runs then. That matches the plan. Also note that a `Release-As: 1.0.0` would pass the guard once
015 is `Done`, so it is technically allowed after this commit. The plan is right to leave that to
the owner and to add none.

### N8. Python versions

`dataclasses.replace` works the same on 3.12 to 3.14 (the CI matrix). The plan is right to avoid
`copy.replace` (3.13+), because `requires-python = ">=3.12"`.

## Verdict

**approved with changes.** The design is sound, the atomicity and locking claims hold in the
prototype, and the release guard will pass without touching `V1_CR_COUNT`. The changes needed:
S1 (write down the lock invariant that tombstones rely on), S2 (generic privacy sweep), S3 (an
API test that tells deleted from disabled), S4 (the missed doc and docstring spots, `__all__`)
and S5 (mutations R, S, T and the unstage test). The owner still has to decide on the flagged
Q1 (ledger redaction), Q2 (titles kept), Q5 and Q6.
