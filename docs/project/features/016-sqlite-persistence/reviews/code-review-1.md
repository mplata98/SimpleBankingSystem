# Code review

> Reviewer: python-reviewer agent, code mode, round 1. Scope: `git diff HEAD` on
> `feature/016-sqlite-persistence` (stacked on `129ae3b`, CR 15) plus the untracked
> `src/banking/sqlite/`, `tests/shared/`, `tests/sqlite/` and `docs/python-guide/10-sqlalchemy.md`,
> against [request.md](../request.md) and [plan.md](../plan.md) (Approved, revision 3; the
> "Revision 3 changes" note is binding).

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **1542 passed** in 24.5 s; coverage **100 %** (2401 statements, 434 branches, 0 missed) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 113 files already formatted |
| `mypy` / `mypy --no-incremental` | Success: no issues found in 106 source files (both) |
| `python scripts/release_guard.py` | Passed. `V1_CR_COUNT = 15`, and `git diff HEAD -- scripts/release_guard.py` is empty |
| `pip-audit --skip-editable` | No known vulnerabilities found |
| gitleaks working-tree scan (the `git ls-files -co --exclude-standard` loop from `development.md`) | Exit 0, no findings |
| `git diff HEAD -- src/banking/bank.py` | Empty: `Bank` is unchanged |
| `import banking` in a fresh interpreter | Does **not** load `sqlalchemy` (checked by hand and by `test_importing_banking_does_not_import_sqlalchemy`) |
| DB files and local paths | No `*.db*` file in the tree or in `git status --ignored`; no home-directory path, real name or address in `src/`, `tests/`, the new guide page or the feature folder |

**Extra mutation check by the reviewer.** I copied the tree outside the repository and removed
the `_keep` line in `SqliteUserRepository` (deviation 1, user side). The suite still caught it,
but only through a `KeyError` in `delete()` (`del self._rows[user_id]`) in
`test_client_lifecycle_on_sqlite`. No test checks the optimistic version of `UserRow`. See S1.

## Must fix

None.

## Should fix

### S1. The optimistic version on `UserRow` has no test (deviation 1, user side)

- **Where:** `tests/sqlite/test_sqlite_concurrency.py` (the two stale-data tests cover
  `AccountRow` and `ClientRow` only); `src/banking/sqlite/user_repository.py:122,134-137`.
- **What is wrong:** `SqliteUserRepository` keeps its rows for the same reason as the other two
  versioned repositories. No test fails when it stops doing so for the version check. The
  mutation is caught today only by accident: `delete()` does `del self._rows[user_id]`, which
  raises `KeyError` when nothing was kept. Change that line to `pop(user_id, None)`, a
  reasonable refactor, and the user-side optimistic lock could break silently.
- **Standard:** [07 §8, what to test](../../../../python-guide/07-testing.md#8-what-to-test-and-what-not).
  Every behaviour that the code claims needs a test that fails without it. The plan's mutation
  table also lists "remove `version_id_col`" as something to be caught.
- **Fix:** parametrize the stale-data test over the three versioned tables instead of copying
  it a third time:

  ```python
  @pytest.mark.parametrize(
      ("row_class", "change"),
      [
          (AccountRow, deposit_five),      # small arrange helpers: load, change, update
          (ClientRow, rename_to_ann_jones),
          (UserRow, deactivate_login),
      ],
      ids=["account", "client", "user"],
  )
  async def test_update_after_a_concurrent_change_raises_stale_data_error(...): ...
  ```

  At minimum, add `test_user_update_after_a_concurrent_change_raises_stale_data_error`. It
  should load the user with `get`, bump `UserRow.version` with
  `synchronize_session=False`, call `deactivate()` and then `update`, and expect
  `StaleDataError` at `flush()`.
- **Why:** the version column is a safety net, so its only proof is a test that pulls the net.
  Without one, the user table's net has never been seen to catch anything.

### S2. The empty `BANKING_DATABASE_URL` behaviour (open point) is untested and undocumented

- **Where:** `src/banking/api/settings.py:73-82`, `tests/api/test_api_settings.py` (the
  parametrized rejection test), `docs/project/development.md` ("Keeping data: SQLite").
- **What is wrong:** `BANKING_DATABASE_URL=` (empty) goes to `require_sqlite_url("")`, and
  `make_url` raises, so startup stops with `ValueError: The database URL is not a valid database
  URL` on field `database_url`. I checked this by hand. The behaviour is reasonable (see the
  judgement below), but no test pins it and no doc line says so. A developer who "comments
  out" the value by emptying it gets an error that does not tell them what to do.
- **Standard:** CLAUDE.md, testing conventions ("every acceptance criterion needs a test"; the
  setting *is* the AC "a setting chooses in-memory or SQLite"). 06 §7: clear error messages.
- **Fix:**
  1. Add an `""` case (`ids=[..., "empty"]`) to
     `test_invalid_database_url_is_rejected_without_echoing_it`.
  2. Add one sentence to `development.md`: "An empty value is an error, not 'in memory': remove
     the line to keep the data in memory."
  3. Optionally, give the empty case its own message:

     ```python
     if not url.strip():
         raise ValueError("The database URL is empty; unset BANKING_DATABASE_URL for in-memory storage")
     ```

- **Why:** a deliberate decision should be visible in a test and a doc. Otherwise the next
  person "fixes" it with `env_ignore_empty=True` and brings back the silent fallback this
  behaviour prevents.

**Judgement on the open point: reject the empty value. Keep the behaviour.** Here is why it is
safer:

- An empty value usually comes from a failed substitution, such as `BANKING_DATABASE_URL=${DB_URL}`
  in a compose file or CI secret. Read as "in memory", the server would start, accept money
  operations, and lose them all at the next restart, without a word.
- Failing at startup costs one line of configuration.
- pydantic-settings' `env_ignore_empty=True` would be the alternative. It changes the rule for
  *every* `BANKING_*` variable, which is a bigger decision than this CR needs.

The owner should still confirm it. It changes the plan's literal wording ("unset means
in-memory") only for the empty string.

## Nice to know

### N1. Deviation 1: one session-level recipe instead of three dicts

The developer's diagnosis is right. SQLAlchemy's identity map holds unmodified persistent
objects **weakly** ([Session referencing behaviour](https://docs.sqlalchemy.org/en/21/orm/session_state_management.html#session-referencing-behavior)).
Hibernate's persistence context holds them strongly. Before 2.0 the `weak_identity_map=False`
flag gave you the Hibernate behaviour. It was removed in 2.0, so you now keep the references
yourself. Without that, `get()` builds a `Client`, the row's refcount drops to zero, CPython frees
it at once, and `update()` reloads the *current* version: the check compares a version with
itself.

**Is it correct and leak-free per unit of work?** Yes:

- Each `Sqlite*Repository` is created in `SqliteUnitOfWork.__aenter__`. Its `_rows` dict is
  only reachable through the unit of work's attributes.
- `__aexit__` sets every attribute to `None` in its `finally` and then closes the session, which
  detaches every row. So the dicts die with the block: at most one unit of work's rows, never
  across requests.
- The only way to extend their life is to keep a repository after the block, which the commit-failure test does
  on purpose and `Bank` never does.
- Holding rows also gives repeatable reads inside the block. A later `select` of a kept row
  does not overwrite its loaded attributes. That is harmless here, because `BEGIN IMMEDIATE`
  means nobody else can change them meanwhile.

**Alternative worth knowing:** the SQLAlchemy docs show a `strong_reference_session` recipe.
A `persistent` event listener on the session factory adds every loaded object to
`session.info`. It would put the rule in one place (`database.py`), so a future repository
couldn't forget it. The per-repository dict is more explicit and easier to read for a
learner, so keeping it is fine.

### N2. `require_sqlite_url` accepts `?mode=ro`

`sqlite+aiosqlite:///bank.db?mode=ro` passes the check (query parameters other than `mode=memory` are not
inspected), and then the first `BEGIN IMMEDIATE` fails with "attempt to write a readonly
database". That is harmless (a loud failure on the first request), but you could reject any
`mode` other than `rwc`/`rw` up front, or ignore the case. Listed for completeness.

### N3. `create_schema` trusts `user_version = 0`

A *non-empty* database that was never stamped, for example a URL that points at another app's
file by mistake, counts as "new". It gets our six tables and the stamp. Checking that
`sqlite_master` is empty before stamping version 1 would turn that into an error too. This is a
low risk for a local learning app.

### N4. Pool size and the busy timeout under load

With `BEGIN IMMEDIATE`, every waiting unit of work holds a pooled connection (and an aiosqlite
thread) while SQLite's busy handler polls. The default `AsyncAdaptedQueuePool` allows 5 + 10
overflow. A 16th concurrent request waits in the pool for up to 30 s, and the others fail
after 5 s with `database is locked`. `Bank`'s per-account locks absorb most of this, because
same-account work queues in the event loop first. The plan's Risks section already names the
one-connection pool as the fallback. This note is only to show where the numbers come from.

### N5. Typo in a copied comment

`src/banking/sqlite/account_repository.py:25`: "turned a row into **a** Account" should be "an
Account". The three `__init__` comments are copies of each other. N1's single recipe would
also remove the duplication.

### N6. `banking.api.settings` now imports SQLAlchemy

The validator reuses `require_sqlite_url`, so loading the settings imports `banking.sqlite`
and with it SQLAlchemy, even in memory mode. That is fine: `api/` is the composition root, and
`main.py` imports `banking.sqlite` anyway. The rule that matters, that `import banking` stays
free of SQLAlchemy, holds and is tested.

### N7. Things done well, and worth copying in later CRs

- **`hide_parameters=True` with a test.** The test uses distinctive values (`leak.probe`, the
  test hash) and also asserts the positive "SQL parameters hidden" marker, so it can't pass
  because of the wrong error.
- **The lifespan's `_open_storage`** puts `engine.dispose()` in a `finally`, so a failed
  `create_schema` or `_ensure_admin` closes the pool too.
  `test_lifespan_closes_the_database_at_shutdown` proves it through the WAL file disappearing.
  That is a neat observable effect instead of a mock.
- **`_ensure_admin`** hashes only in the "create" branch. The N9 spy patches
  `banking.api.main.hash_password`, as plan review 2 asked (S2), and the RuntimeError
  message keeps the username out.
- **Exact money and UTC.** `DecimalText` (`impl = String`) never lets SQLite see a float. That
  is checked with `typeof(...) = 'text'` and the `1E+2` / `999999999999999.99` round trips.
  `UtcDateTime` converts bounds with `astimezone(UTC)` before dropping the zone, and returns
  `tzinfo is UTC`. Checked for ledger, audit and idempotency rows.
- **CR 15 parity.** The shared user tests run tombstones on both backends: deleted in block,
  re-add of the ID, username freed in the block, and add-then-delete never committed. So do
  the redaction tests: staged entries, already-redacted entries, other clients, financial
  fields untouched, rollback. `test_a_stale_update_of_a_deleted_user_does_not_bring_it_back`
  documents the database backstop to lock invariant 1. `test_delete_flushes_so_the_username_is_free_at_once`
  pins the explicit flush.
- **`BEGIN IMMEDIATE`, WAL, busy timeout** each have a direct test. These are
  `test_a_reading_unit_of_work_already_holds_the_write_lock`, `test_new_connections_use_wal`
  and `test_new_connections_wait_for_the_busy_timeout` (`PRAGMA busy_timeout == 5000`). There
  are also the no-lock race test and the nested-unit-of-work test for invariant 3.
- **Docs.** Guide page 10 is accurate against the code. Its footer (← 9 · index) and 09's new
  "next" link are right, and the guide README, the root README and page 05 are updated. The
  identity-map story in §4 turns a real surprise from this CR into a lesson.

## Plan deviations

| # | Deviation (as reported by the developer) | Verdict |
| --- | --- | --- |
| 1 | Versioned repositories keep the rows they read (`_rows` / `_keep`), because the identity map is weak | **Justified, and necessary.** Without it the `version_id_col` check could never fire, since `update()` would reload the current version. Leak-free per unit of work (N1). The plan's text ("a row loaded by an earlier `get` ... is the same identity-mapped object") assumed Hibernate semantics, and the developer found and fixed the gap with a test. The user side lacks its own test (S1). |
| 2 | `restore()` and `id=` also on `Account` and `User`, with invariant checks | **Justified; not really a deviation.** The plan's Design and Q9 already list `Account.restore` and `User.restore`. The extra `is_active` bool check and the Account state checks match Reasoning §8 ("a row is input like any other"). |
| 3 | `UtcDateTime` raises `TypeError` for non-datetimes | **Justified.** It mirrors `DecimalText`'s guard. It is still only a backstop (it arrives as `StatementError`); the repositories check first. |
| 4 | `type_annotation_map` on `Base` | **Justified, and more idiomatic.** This is SQLAlchemy 2.x's intended way, and no `Decimal` or `datetime` column can forget its type. Page 10 §3 teaches it. |
| 5 | Extra `memory_only` marks in the step-8 scaffold, all removed afterwards | **Justified.** It is in the spirit of the binding S1 note, which says to mark test by test. Verified: no `memory_only`, hook or `markers` entry remains (`grep` over `tests/` and `pyproject.toml`). |
| 6 | `banking.sqlite.__all__` excludes the row models | **Justified.** The rows are adapter internals. Tests import them from `banking.sqlite.models` on purpose, and the public surface stays as small as the plan's list. |
| 7 | `__repr__` on the repositories | **Justified.** CLAUDE.md asks for `__repr__` where it makes sense. They show no row data (names and usernames are personal data); only the user repository shows a count. |
| 8 | `SqliteUnitOfWork.__aexit__` raises `RuntimeError` without `__aenter__` | **Justified.** It fails loudly on a bug, and it gives mypy a non-`None` session without an `assert`. Tested. |
| 9 | Extra tests beyond the plan | **Justified.** For example: the commit-failure pool test, the busy-timeout pragma test, the client stale-data test, the shutdown/WAL test, the in-memory lifespan restart test, and the hard close on SQLite. Three of them were added because mutations survived, which is exactly the use of the mutation table. |
| 10 | `bank.py` compared against `HEAD`, not `main` | **Justified.** The branch is stacked on CR 15, and local `main` (`6e793cf`) predates CRs 05 to 15, so `git diff main` would show their work, not this CR's. `git diff HEAD -- src/banking/bank.py` is empty. |
| 11 | Guide page 05 also updated | **Justified.** Page 05 is where `.gitignore` entries are explained; the docs rule says to update the matching page. |
| Open | Empty `BANKING_DATABASE_URL` is rejected, not treated as in-memory | **Justified, with S2.** Fail-loud prevents silent data loss when a substitution expands to nothing. Add the test and the doc line; the owner confirms. |

Every acceptance criterion is implemented and tested:

- **All six repositories on aiosqlite:** the `tests/shared/` modules run `[memory]` and
  `[sqlite]`, and mypy checks Protocol conformance through `SqliteUnitOfWork`'s property types.
- **The unit of work is a database transaction:** shared rollback, cancellation and reuse tests,
  plus the pool and persistence tests.
- **A setting chooses the backend:** the settings tests and five lifespan tests.
- **Concurrency at the database level:** `BEGIN IMMEDIATE`, the version columns (S1 for users),
  and the race and transfer tests on SQLite.
- **Schema approach documented:** `create_all` plus the `user_version` guard, with tests,
  `architecture.md`, `development.md` and guide §7.

## Verdict

**ready.** There is no Must-fix item. S1 (a stale-data test for `UserRow`) and S2 (a test and a
doc line for the empty URL) are small, test-and-doc-only changes, and I recommend doing them
before the commit. The owner still needs to confirm the open point and the plan's owner
questions Q1, Q2, Q4, Q6 and Q8.
