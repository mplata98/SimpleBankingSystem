# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 (Draft), against
> `request.md`, `CLAUDE.md`, `docs/project/architecture.md`, python-guide pages 06 to 09 and the
> current code on `feature/016-sqlite-persistence` (CRs 01 to 15 done).

## Summary

The plan is strong. It covers every acceptance criterion and maps each one to named tests. It keeps
`bank.py` unchanged and the layering intact (a sync core, an async adapter package beside
`in_memory/`, a thin API). It also explains clearly which guarantees come from the `asyncio` locks
and which from the database. The risky technical claims hold up: I checked them in a throwaway
prototype outside the repository (SQLAlchemy 2.1.10, aiosqlite 0.22.1, Python 3.14, mypy
`--strict --python-version 3.12`). One privacy gap must be fixed before approval: SQLAlchemy error
messages include the bound parameters. There are also a few smaller design gaps.

### What the prototype confirmed

| Claim in the plan | Result |
| --- | --- |
| `sqlalchemy[asyncio]>=2.1` and `aiosqlite>=0.22` exist and install | Yes. Installed 2.1.10 (2026-12-04), aiosqlite 0.22.1, greenlet 3.5.6. SQLAlchemy 2.1.0 is dated 2026-09-24 and requires Python >= 3.11. In 2.1, `greenlet` comes only with the `[asyncio]` extra (2.0.x still pulls it in on x86_64). `pip-audit`: no known vulnerabilities. |
| aiosqlite `isolation_level = None` plus the `begin` event emitting `BEGIN IMMEDIATE` | Works. It matches the recipe in the 2.1 SQLite dialect docs (`engine.sync_engine`, `connect` and `begin` listeners). |
| WAL on every new connection | `PRAGMA journal_mode` returns `wal` on a fresh connection. `PRAGMA user_version = 1` inside the `engine.begin()` that runs `create_all` sticks. |
| `connect_args={"timeout": ...}` is the busy timeout | Yes. With 0.1 s, a second unit of work fails with `OperationalError: database is locked` after about 0.10 s. |
| A *reading* unit of work already holds the write lock | Yes. A second unit of work in another task can't start while the first has only run a `SELECT`. |
| Read-modify-write with no app locks loses no update | 5 concurrent deposits of 30.00, each with `await asyncio.sleep(...)` between read and write, give 150.00, version 1 -> 6. The same test with plain `BEGIN` fails one of two tasks with `OperationalError`, so the mutation check works. |
| "A nested UoW deadlocks" | It **fails** rather than hanging. With the default 5 s timeout the inner unit of work raises `database is locked` after 5.01 s, and the event loop stayed responsive the whole time (a 0.1 s ticker ran 49 times), because the wait happens on aiosqlite's thread. See N3 on the wording. |
| `version_id_col` -> `StaleDataError` | Yes, for one row. **Also for a two-row flush** (the transfer case: "expected to update 2 row(s); 1 were matched"), so SQLite's multi-row rowcount is not a gap. The version goes up only when a column value actually changes (N4). |
| Exact `Decimal` round trip as text | `0`, `0.01`, `0.10`, `10.5`, `999999999999999.99` and `1E+2` all come back with identical `str()`. `typeof(balance)` is `'text'`. |
| UTC round trip and ordering | `tzinfo is UTC` on every read. Stored as `2026-01-15 09:30:00.000000` (fixed width, microseconds always present), so `ORDER BY timestamp, seq` is chronological and keeps insert order for ties. A `+01:00` bound compares as the same instant. |
| Autoflush gives read-your-writes | Yes. `select(func.count()).select_from(Row)` counts a staged row. The ORM `UPDATE ... WHERE client_name != :p` autoflushes first and also updates the identity-mapped rows, so staged ledger entries are redacted too, as with the `ChainMap`. |
| `gather(commit, crash)` (the shared `test_concurrent_units_of_work_keep_their_changes_apart`) | Passes under `BEGIN IMMEDIATE`: the second unit waits on its own thread and the first commits. Cancellation rolls back. `engine.pool.checkedout() == 0` afterwards. A new engine on the same file sees the data. |
| Enums, UUIDs | Enums are stored as the member name (`'OPEN'`), UUIDs as 32-char hex `text`. |

Also checked against the plan's other topics:

- **Domain changes:** minimal and safe. `id=None` keeps every existing caller unchanged (only
  `bank.py` constructs `Client`/`User` outside the domain, and it uses no `id`). `restore()` reuses
  `__init__`, so every rule still runs. No existing test builds a `Transaction` whose
  `balance_after` is in another currency, so the new invariant breaks nothing. See S5 for one gap.
- **ChainMap and tombstone semantics (CR 15):** reproduced. Read-your-writes comes from autoflush.
  A deleted user is invisible to every lookup (the `DELETE` is flushed before the next select). The
  in-block deleted-ID set gives the `ValueError` on re-adding the same ID. Like in memory, that set
  does not outlive the block. Redaction keeps `seq` and every financial field, and staged entries
  are included. One ordering trap is covered only by accident: see S1.
- **Ordering:** `seq` (rowid) plus `ORDER BY timestamp[, DESC], seq[, DESC]` gives the same order
  as in memory. `BEGIN IMMEDIATE` makes insert order the same as commit order, which is what the
  in-memory "committed in commit order, then staged" rule means.
- **Idempotency and audit repositories:** both are designed (select-then-update-or-add; PK
  `(user_id, key)`; `seq` + timestamp index) and covered by shared tests and steps 8e/8f. See S2
  for the audit `details` column.
- **Privacy in the repository:** the plan contains no names, paths, hosts or secrets.
  `.gitignore` gains `*.db`, `*.db-wal` and `*.db-shm`. Tests use `tmp_path`. The settings error
  hides the URL. Runtime logs are another matter: see M1.
- **`V1_CR_COUNT`:** untouched. It is still 15 in `scripts/release_guard.py`, and the plan says
  only the owner may change it. Q1 describes the guard's "every backlog row Done or Dropped" check
  correctly.

## Must fix

### M1. SQLAlchemy exceptions print the bound parameters, including password hashes and client names

- **Where:** Design, `create_sqlite_engine` (`database.py`); Risks, "Commit can now fail".
- **What is wrong:** By default every `DBAPIError` that SQLAlchemy raises (`IntegrityError`,
  `OperationalError: database is locked`, ...) has a message ending in
  `[parameters: (...)]`, with the statement's actual values. The plan itself expects these errors
  to become 500s under load ("Busy timeout under load", "Commit can now fail"). The app's
  `Exception` handler deliberately re-raises them, so the server logs the full traceback. The
  prototype confirms it: a duplicate-username `INSERT` put the Argon2 hash into `str(exc)`. The
  project's rule is that hashes and names never reach logs (`User.__repr__` hides the hash
  because "a hash in a log line still helps an offline attack"; storage reprs show "counts, never
  contents").
- **Standard:** `CLAUDE.md` (no private information leaked), `architecture.md` (reprs never
  show contents), guide 06 section 7 (exceptions with clear but safe messages).
- **Fix:**

  ```python
  engine = create_async_engine(
      require_sqlite_url(url),
      connect_args={"timeout": busy_timeout.total_seconds()},
      # Error messages and logs show the SQL but never the values: those hold names,
      # usernames and password hashes.
      hide_parameters=True,
  )
  ```

  Add `test_database_errors_do_not_show_parameters` to `test_sqlite_database.py`: insert a
  duplicate username through raw sessions and assert the hash string is not in `str(error)`.
  Add the mutation "drop `hide_parameters`" to the table.
- **Why:** In Java you would face the same thing with Hibernate's `show_sql` / bind logging.
  SQLAlchemy is helpful by default and prints the values. With `hide_parameters=True` the message
  says `[SQL parameters hidden due to hide_parameters=True]` (verified). See the
  [create_engine docs](https://docs.sqlalchemy.org/en/21/core/engines.html#sqlalchemy.create_engine.params.hide_parameters).

## Should fix

### S1. `users.delete` must flush, or a username freed in the block can't be reused by luck alone

- **Where:** "Unit of work and repositories", `users.delete`. Shared test
  `test_username_of_user_deleted_in_this_block_is_free`.
- **What is wrong:** In one flush, SQLAlchemy's unit of work emits `INSERT`s and `UPDATE`s **before**
  `DELETE`s. In the prototype, `session.delete(old)` followed by `session.add(new_with_same_username)`
  with no query in between raised `IntegrityError: UNIQUE constraint failed: users.username`. The
  plan only passes the test because `users.add` happens to run a select first (the ID check), and
  that autoflushes the pending `DELETE`. Reordering or optimising `add` later (for example relying
  on the unique index instead of the select) would break the CR 15 semantics without warning.
- **Standard:** guide 06 (explicit over implicit); `architecture.md` Storage (the tombstone
  contract).
- **Fix:** in `SqliteUserRepository.delete`:

  ```python
  await self._session.delete(row)
  # Flush now: SQLAlchemy orders INSERTs before DELETEs inside one flush, so a later add() of
  # the same username would otherwise hit the unique index before this row is gone.
  await self._session.flush()
  ```

  Add a SQLite-only test that adds the replacement through the raw session right after `delete`,
  and the mutation "drop the flush in `delete`" to the table.
- **Why:** This is Hibernate's well-known "insert before delete" flush order, here in Python. An
  explicit `flush()` states the order the contract needs instead of leaving it to a side effect.

### S2. Audit `details` can't be bound as JSON: it is a `MappingProxyType`

- **Where:** Schema table, `AuditEntryRow.details: dict[str, str] (JSON)`.
- **What is wrong:** `AuditEntry.__post_init__` stores `details` as a read-only
  `MappingProxyType`. `json.dumps` rejects it, and in the prototype the flush failed with
  `StatementError (TypeError) Object of type mappingproxy is not JSON serializable`.
- **Standard:** guide 06 section 8 (types: say what is really stored).
- **Fix:** write it into the plan: `AuditEntryRow(details=dict(entry.details), ...)` on the way in.
  On the way out, `AuditEntry(details=row.details)` copies it again. Keep the shared test with
  non-empty details on `[sqlite]`.
- **Why:** A row class is the boundary where Python types become storage types, so every
  conversion belongs there and nowhere else.

### S3. Step 8 leaves the suite red across six sub-steps

- **Where:** Implementation steps, step 8 ("Every shared test now fails for SQLite (red)",
  then 8a to 8f).
- **What is wrong:** The plan's own rule is to run `pytest`, ruff and mypy at the end of every
  step. Turning on `"sqlite"` for every shared module at once keeps the whole suite red until 8f,
  and a CR-sized red phase is hard to review. It also hides real regressions in the modules that
  are already green.
- **Standard:** review checklist, "Steps: small, ordered, each starting with a test"; guide 07
  (red, green, refactor in small loops).
- **Fix:** let each shared module turn SQLite on when its repository lands. For example:
  `backend_uow` keeps both params, and each not-yet-done module carries
  `pytestmark = pytest.mark.memory_only`, which a `conftest` hook uses to deselect `[sqlite]`.
  Remove the marker in 8a to 8f. Or keep the param list in one constant that grows per sub-step.
  Each sub-step then goes red -> green on its own.
- **Why:** Small green steps make each review diff explain itself. This is also how the earlier
  CRs worked.

### S4. Version facts in the plan are out of date

- **Where:** Q2 ("Alembic (1.18.x at the time of writing)"); Risks, "Library versions move"
  ("SQLAlchemy 2.1.6 and 2.0.55, aiosqlite 0.22.1, Alembic 1.18.4", "as found on 2026-12-14").
- **What is wrong:** On PyPI, on 2026-12-14, the latest versions are SQLAlchemy **2.1.10**
  (2026-12-04) and **2.0.59**, aiosqlite **0.22.1**, and Alembic **1.20.1** (2026-10-22). 2.1.6
  dates from 2026-10-21. The plan is committed as a permanent study record, so a wrong "as found
  on" date misleads later readers.
- **Fix:** correct the two sentences, or drop the exact patch numbers and keep only "2.1.x,
  re-checked when pinning".
- **Why:** Verifiable facts in a design record must be right, or they stop being trusted.

### S5. `Client.restore` accepts a state no method can produce

- **Where:** Design, domain changes; Reasoning section 8 ("`restore()` also refuses states no
  method can produce").
- **What is wrong:** `Account.restore` checks its impossible states, but `Client.restore` doesn't.
  `status=ANONYMISED` with a name other than `ANONYMISED_CLIENT_NAME` can only come from a corrupt
  or hand-edited row, and it would quietly undo CR 15's erasure guarantee.
- **Standard:** guide 06 section 7 (fail loudly on invalid state); the plan's own rule.
- **Fix:** document and test
  `ValueError: If status is ANONYMISED but the name is not ANONYMISED_CLIENT_NAME`, and add a param
  to `test_client_restore_*`. Don't check the reverse: an active client may legitimately be
  called "Anonymised client".
- **Why:** A database row is input like any other, as the plan says. The check is one line and
  protects the one invariant that is about personal data.

## Nice to know

**N1. `version_id_col` needs a bound name.** The plan says "`version` +
`__mapper_args__ = {"version_id_col": version}`". With an annotation-only
`version: Mapped[int]`, that line raises `NameError` (seen in the prototype), because a bare
annotation doesn't create a class attribute. Write
`version: Mapped[int] = mapped_column()`, as in the
[versioning docs](https://docs.sqlalchemy.org/en/21/orm/versioning.html). (Java comparison:
`@Version` annotates a field that exists. Python's `x: T` alone declares a type but creates no
attribute.)

**N2. Errors raised in a `TypeDecorator` arrive wrapped.** A `ValueError` from
`UtcDateTime.process_bind_param` (naive value) or a `TypeError` from `DecimalText` (a float)
surfaces as `sqlalchemy.exc.StatementError` with the original in `.orig`. The plan already does
the right thing: contract errors (`check_period_bounds`, the `isinstance` guards) come *before* any
SQL, the decorators are only a backstop, and `test_sqlite_types.py` calls the processors directly.
Put one sentence about this in `types.py` and guide page 10, so nobody writes
`pytest.raises(ValueError)` around a query.

**N3. "Deadlock" is the wrong word for invariant 3.** A nested unit of work in one task waits for
a lock that its own outer unit holds. SQLite's busy handler gives up after the timeout (5.01 s
measured), so the result is a timeout error, not a hang. The loop keeps serving other tasks
meanwhile. The Design section already says this correctly. Align the Risks heading
("Nested units of work deadlock") with it.

**N4. The version changes only when a value changes.** SQLAlchemy compares attribute history with
`==`. Copying the same values onto a row emits no `UPDATE` and no version bump. Also,
`Decimal("150.0")` replacing `Decimal("150.00")` is "no change", so the new exponent is **not**
written (seen in the prototype), while in memory the deepcopy would keep it. The domain can't
produce an equal balance with a new exponent (every operation changes the value), so this is not
a bug today. `test_update_increments_version` must change a real value.

**N5. mypy needs no `type: ignore` for `isolation_level`.** With SQLAlchemy 2.1.10,
`dbapi_connection.isolation_level = None` on `DBAPIConnection`, the `TypeDecorator[datetime]` /
`TypeDecorator[Decimal]` overrides with `@override`, and the listener signatures passed
`mypy --strict --python-version 3.12` with no ignore. Drop the "at most one commented
`type: ignore`" allowance unless one turns out to be needed.

**N6. Specify how `test_update_after_a_concurrent_change_raises_stale_data_error` reaches the
session.** `SqliteUnitOfWork` keeps its session private, and a second unit of work can't run
(it would block on `BEGIN IMMEDIATE`). The clean way: open a raw session from `session_maker`,
build `SqliteAccountRepository(session)` on it (a public constructor), `get`, bump the version
with `update(...).execution_options(synchronize_session=False)`, then `update` and `flush`.
Expect `StaleDataError` at the flush or commit, not at the `update()` call.

**N7. `.gitignore`.** Also add `*.db-journal`. WAL is set on every app connection, but a
`sqlite3` shell or a backup tool on the file can still create a rollback journal, and it holds
the same personal data.

**N8. "We use 3.12".** `requires-python` and mypy's `python_version` are 3.12, but the local
virtual environment runs 3.14. Say "requires Python >= 3.12 (SQLAlchemy 2.1 needs >= 3.11)"
instead, which stays true.

**N9. `_ensure_admin` should hash only when it creates.** On a restart with an existing admin,
the Argon2 hash of `BANKING_ADMIN_PASSWORD` is not used (Q8), so compute it only in the "create"
branch. Startup stays fast, and the intent ("ensure, don't rotate") is visible in the code.

## Verdict

**approved with changes**: fix M1 (`hide_parameters=True` plus a test), and apply S1 to S5 in
revision 2. The architecture, the acceptance-criteria mapping, the concurrency design and the
test plan need no rework.
