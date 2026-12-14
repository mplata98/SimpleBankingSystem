# Code review

> Feature: CR-015 Hard close (anonymise client). Mode: code. Round 1.
> Reviewed against: [request.md](../request.md), [plan.md](../plan.md) (revision 2, Approved).
> Scope: the uncommitted working tree on `feature/015-hard-close` (`git diff` plus the untracked
> feature files). CR 16 is dropped; this is the last v1.0.0 CR.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **1259 passed**, coverage **100.00 %** (1842 statements, 308 branches, 0 missed). No untested lines in changed code. |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 90 files already formatted |
| `mypy` | Success: no issues found in 83 source files |
| `mypy --no-incremental` | Success: no issues found in 83 source files |
| `python scripts/release_guard.py` | `Release guard passed: nothing asks for 1.0.0 before the v1.0.0 CRs are done.` (exit 0) |
| `v1_unfinished()` | `["1 feature(s) in the backlog are not Done: ['In progress']", 'only 14 of 15 v1.0.0 features are Done in the backlog']`: the **expected** state before the scribe sets row 015 to `Done` (plan step 11). |
| gitleaks over the working tree (`git ls-files -co --exclude-standard -z \| xargs -0 -n1 gitleaks dir --config .gitleaks.toml --redact --no-banner --log-level warn`, with pre-commit's cached binary) | Clean: no output, exit 0 |
| Private-data grep over every changed file and the feature folder (local paths, e-mail addresses other than `example.com`) | Nothing found |
| `request.md` | Moved from the inbox with 0 changed lines (git rename at 100 %): the CR was not rewritten |
| `scripts/release_guard.py`, `release-please-config.json`, `.release-please-manifest.json`, `pyproject.toml`, `CHANGELOG.md`, `.gitleaks.toml` | Unchanged. `V1_CR_COUNT = 15` |

### Mutation spot-checks

Run in a scratch copy outside the repository (`PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` pointing
at the copy), each mutation alone, then reverted:

| # | Mutation | Test | Result |
| --- | --- | --- | --- |
| D | `users.delete` removed from `anonymise_client` | `test_old_token_and_password_fail_after_the_username_is_registered_again` | fails (caught) |
| E | `redact_client_name` call removed | `test_anonymise_client_leaves_no_personal_data_in_storage` | 2 of 3 params fail (the `ann.smith` case passes, correctly: the username lives only in the login) |
| I | `apply()` ignores `deleted_users` | `test_deleted_user_is_gone_after_commit` | caught |
| J | `get_by_username` iterates `_view.values()` | `test_delete_hides_the_user_from_every_lookup` | caught (`[get_by_username]`) |
| K | `add`'s username check iterates `_view.values()` | `test_username_of_user_deleted_in_this_block_is_free` | caught |
| L | client lock removed | `test_concurrent_anonymise_twice_anonymises_once` | caught |
| N | audit entry in its own unit of work | `test_anonymise_client_stores_nothing_when_any_write_fails` | caught (`[audit]`) |
| P | login lookup and its `None` check moved before `client.anonymise()` | `test_anonymise_client_twice_raises_client_anonymised_and_logs_nothing_more` | caught |
| Q | `ClientNotClosedError` mapped to `CLIENT_CLOSED` | `test_anonymise_active_client_returns_409_client_not_closed` | caught |
| R | redaction reads only committed entries | `test_redact_client_name_includes_entries_staged_in_this_block` | caught |
| S | `get_by_client` iterates `_view.values()` | `test_delete_hides_the_user_from_every_lookup` | caught (`[get_by_client]`) |
| T | audit `details={}` | `test_anonymise_client_logs_client_anonymised_with_the_deleted_login` | caught |
| U | no unstage in `delete` | `test_delete_of_a_user_staged_in_this_block_unstages_it` | caught |
| – | `get` checks `user_id in self._view` (ignores tombstones) | `test_delete_hides_the_user_from_every_lookup` | caught (`[get]`) |
| – | `require_admin` removed from the clients router | `tests/api/test_api_main.py` | 4 failures (caught) |

## Focus areas

- **Atomicity (delete, redaction, client update, audit entry).** `Bank.anonymise_client`
  (`src/banking/bank.py`, new method after `close_client`) does all four writes inside one
  `async with self._client_lock_for(client_id), self._new_uow() as uow:` block, after every
  check. `test_anonymise_client_stores_nothing_when_any_write_fails[login|ledger|client|audit]`
  fails each write in turn through `CountingUnitOfWork` and asserts name, status, login, both
  ledger names and the audit total are unchanged; mutation N confirms the test notices a
  separate audit unit. `InMemoryStorage.apply()` adds only `dict.update`s and `pop(id, None)`,
  no `await`, so a commit still can't stop halfway. Correct.
- **Tombstones in every lookup.** Every read of `InMemoryUserRepository` goes through `_exists`
  (`get`, `update`, `delete`) or `_live_users` (`get_by_username`, `get_by_client`, `add`'s
  username check, `__repr__`); the parametrized `test_delete_hides_the_user_from_every_lookup`
  covers all four public lookups, and mutations J, S and the `get` variant are caught. The one
  read that does *not* consult the tombstones is `add`'s **ID** check, which the plan kept on
  purpose; it has a small silent-loss edge case (Should fix S1).
- **`apply()` ordering.** `users.update(...)` first, then `pop` of each tombstone, with a comment
  saying why. Together with the unstage in `delete`, either rule alone keeps a user that is
  added and deleted in one block out of storage
  (`test_user_added_and_deleted_in_one_block_is_never_committed`), as the plan intended.
  `test_deleted_user_is_gone_after_commit` also asserts that the committed `deleted_users`
  stays empty. Correct.
- **The two lock invariants.** Invariant 1: the only `users.update` (`close_client`) and the only
  `users.delete` (`anonymise_client`) are under the client lock, and so are all three
  `clients.update` calls (`rename_client`, `close_client`, `anonymise_client`); `create_client`
  only `add`s, under `_users_lock`. Invariant 2: `test_anonymise_client_racing_money_operations_on_its_closed_accounts`
  pins it (both money operations get `AccountClosedError`, every ledger entry shows the
  placeholder). Both are written into `architecture.md` Concurrency, the `Bank` class
  docstring, `UserRepository.delete` and `apply()`'s docstring. The global lock order is
  unchanged.
- **No personal data left.** `test_anonymise_client_leaves_no_personal_data_in_storage`
  `repr()`s every value of all six committed stores plus `str()` of audit entries, for the
  original name, the renamed name and the username, after a rename, a keyed deposit, a titled
  transfer and the payout. That is the property-based sweep the plan asked for (plan review S2),
  and mutation E proves it bites. Exception messages carry IDs only.
- **Old token and password after the username is reused.**
  `test_old_token_and_password_fail_after_the_username_is_registered_again` (API) mints the old
  token first, closes and anonymises over HTTP, registers `ann.smith` again with a new password
  (201), then checks old token → 401, old password → 401, new password → 200. Mutation D shows
  that this is the test that tells "deleted" apart from "disabled".
- **Admin-only route.** The route sits on the `clients` router, whose
  `dependencies=[Depends(require_admin)]` covers every route; `ADMIN_ROUTES` in
  `test_api_main.py` gains `anonymise-client`, so the 401/403 tests cover it, and removing the
  router dependency fails 4 tests.
- **Release guard.** `V1_CR_COUNT` stays 15; nothing adds `Release-As`, a `release-as` entry or a
  1.x version. The guard passes now and `v1_unfinished()` reports exactly the expected "row 015
  not Done / 14 of 15". Once the scribe sets row 015 to `Done` in the feature's commit, it
  should report `[]` (15 Done, 016 Dropped, inbox holding only `README.md`).
- **Private-data rule.** gitleaks clean; no names other than the fixtures' fictional ones, no
  local paths, no real e-mails, no secrets in any changed or new file.

## Must fix

None.

## Should fix

### S1. `InMemoryUserRepository.add` silently drops a re-added, already-deleted ID

- **Location:** `src/banking/in_memory/user_repository.py`, `add`, the line
  `if user.id in self._view:`.
- **What is wrong:** `delete` pops a *staged* user out of the `ChainMap` and tombstones its ID.
  After that, the ID is no longer in `self._view`, so `add(user)` with the same ID is
  **accepted**: it stages the user, every read then hides it (the tombstone), and `apply()`
  pops it again on commit. The caller gets no error and the user is never stored. I
  reproduced it in a scratch script: add, delete, add again in one block → no exception,
  `get` raises `UserNotFoundError`, nothing committed. For a *committed* user the same
  sequence raises `ValueError("User ... already exists")`, so the two cases also disagree.
  No `Bank` path does this today (IDs come from `uuid4()`), so it is not a bug users can hit,
  but it is a repository contract that fails silently.
- **Standard:** `CLAUDE.md` coding conventions and 06-pythonic-practices §7 (exceptions):
  "never fail silently". The plan's own reason for the ID check ("an ID is never reused") is
  better served if the check includes the tombstones.
- **Fix:**

  ```python
  # An ID is never reused, not even one deleted in this block: a tombstoned ID would be
  # staged, hidden by every read, and dropped by apply() without a word.
  if user.id in self._view or user.id in self._deleted:
      raise ValueError(f"User {user.id} already exists")
  ```

  plus one test, e.g. `test_add_of_an_id_deleted_in_this_block_raises_value_error`.
- **Why:** a tombstone changes the meaning of *every check*, not only every read. The class
  docstring already says "every read must go through `_exists` or `_live_users`"; the one
  check that bypasses both is exactly where the leak is. (A database would reject this with
  the primary key, or accept it and keep the row: both are visible outcomes, never a silent
  drop.)

## Nice to know

### N1. Deviation 5 (LBYL instead of EAFP in `get`) is the right call here

`get` used to be EAFP (`try: self._view[user_id] except KeyError`), which is the usual Python
preference (see the glossary entry [EAFP](https://docs.python.org/3/glossary.html#term-EAFP)).
Now it asks first (`if not self._exists(user_id): raise ...`), then reads. That is fine for
two reasons: the tombstone test is a separate set lookup anyway, so EAFP would need a
`try` *and* an `if`; and there is no `await` between the check and the read, so no other
coroutine can change the maps in between (the time-of-check / time-of-use worry that makes
EAFP the default in threaded code doesn't apply). The rule of thumb is to prefer EAFP when the
"ask first" check would duplicate the operation or race with it. Neither is true here.

### N2. A clever chained comparison in a test

`tests/test_bank.py`, `test_anonymised_clients_username_can_be_registered_again`:

```python
assert login.client_id == successor.id != closed_account.client_id
```

Python chains comparisons (`a == b != c` means `a == b and b != c`,
[docs](https://docs.python.org/3/reference/expressions.html#comparisons)). It is correct, but
for a Java reader it looks like `(a == b) != c`, a boolean compared with a UUID. Two plain
assertions read better and give a clearer failure message:

```python
assert login.client_id == successor.id
assert successor.id != closed_account.client_id
```

### N3. Small test-style points

- `tests/in_memory/test_in_memory_user_repository.py`, `login_of`: a helper with an `if` in it.
  It exists so `get_by_client` (which returns `None`) fits the "every lookup raises" parametrize.
  That is a reasonable use of a helper (the logic is outside the test body), but an alternative
  is a separate one-line test `assert await uow.users.get_by_client(client.id) is None`,
  which tests the real contract instead of an adapted one.
- `tests/api/test_api_clients.py`, `test_anonymise_client_twice_returns_409_client_anonymised`:
  `== (f"Client ... is already anonymised")` keeps parentheses left over from a line split.
  They do nothing.
- `test_anonymise_client_racing_money_operations_on_its_closed_accounts` would also pass if
  the operations ran one after another, because the accounts are closed before the race
  starts. That is fine: its job is to pin lock invariant 2 (a closed account never gets an
  entry), not to exercise an interleaving. Its comment says so.

### N4. `client_anonymised` and the 409 definition

`docs/project/api-errors.md` describes 409 as a request that "could succeed later, once the
state has changed". `client_anonymised` (and `client_closed` before it) can never succeed
again. 409 is still the right status (RFC 9110 §15.5.10: a conflict with the current state of
the target resource), and nothing needs to change now. If the page is edited later, the
sentence could say "...could succeed later, or never, for an irreversible state".

### N5. Why `dataclasses.replace` keeps the ID (a reminder of what the new guide note teaches)

`Transaction.id` has a `default_factory`, and `replace()` passes *every* current field value
to `__init__`, so the factory never runs. The ledger tests compare each entry with
`dataclasses.replace(before, client_name=...)`, so a hand-built copy that forgot `id=` would
fail them (plan mutation G). The 06 §3 note added by this CR explains this well with the real
code.

### N6. Release guard: one step left, for the scribe

Row 015 is `In progress`, so `v1_unfinished()` correctly lists two reasons today. Per plan step
11, the scribe sets the row to `Done` in the feature's commit, and the guard and
`v1_unfinished()` should be re-run then (expected `[]`). Releasing 1.0.0 stays the owner's
decision: no `Release-As` anywhere, and `V1_CR_COUNT` is not touched.

## Plan deviations

The developer reported six. All are justified.

1. **The anonymised-client `Account.open` test lives in `tests/test_account.py`** (the plan put
   it in the domain rows next to `test_client.py`). **Justified:** the code under test is
   `Account.open`, and the testing standard is one test file per module
   (`tests/test_account.py` ↔ `src/banking/account.py`); it sits next to
   `test_open_account_for_closed_client_raises_client_closed`.
2. **`test_api_routes_are_exactly_the_documented_endpoints` gains the new route** (the plan
   named only `ADMIN_ROUTES`). **Justified and required:** that test pins the exact route list,
   so it would fail without the entry. This is what it is for.
3. **`api-errors.md`: no "409 table" updated, existing sections edited.** The page has no 409
   table (each code is a `###` section under `## 409 Conflict`; the table the plan meant is
   `architecture.md`'s status table, which *was* updated). The developer added the two
   sections and also updated `client_closed` ("an anonymised client is closed too") and
   `username_taken` (the username becomes free). **Justified:** both edits correct text that
   would otherwise be stale after this CR.
4. **Extra tests and helpers:** `test_redact_client_name_leaves_entries_showing_the_placeholder_alone`,
   `test_anonymised_client_name_is_a_valid_client_name`, the `closed_account` / `closed_ann` /
   `closed_client` fixtures, `deposit_at`'s keyword parameters and the `login_of` helper.
   **Justified:** each tests a documented behaviour (the skip condition, the placeholder being
   a valid name, plan Risks) or removes duplicated set-up. See N3 for an optional alternative to
   `login_of`.
5. **`get` checks `_exists` first instead of catching `KeyError`.** **Justified:** see N1.
6. **Extra comment and doc updates** (`rename_client`'s audit comment, the `Client._require_active`
   and `rename` comments, `architecture.md` lines beyond those listed, the endpoint table row).
   **Justified:** every one replaces a "CR 15 will..." or "append-only, like the ledger"
   sentence that this CR made false. That is the documentation rule in `CLAUDE.md`.

Undeclared differences found: none in behaviour. The `redact_client_name` docstring in the
in-memory class omits the Protocol's "a client without entries stages nothing" sentence (the
Protocol has it, and a test covers it), which is harmless.

## Verdict

**ready** (one Should-fix, S1, is a small, recommended hardening of an unreachable edge case;
no Must-fix item).
