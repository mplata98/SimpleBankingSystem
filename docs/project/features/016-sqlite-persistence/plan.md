# Plan for CR-016: SQLite persistence

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

CR 16 was dropped on 2026-12-13 and revived by the owner on 2026-12-14 (see [notes.md](notes.md)).
All fifteen 1.0.0 CRs are done, so this plan is written against the finished in-memory system.

What the CR asks for, in my words:

1. **A second storage backend.** The six repository Protocols (clients, accounts, the ledger,
   users, idempotency records, audit log) and the `UnitOfWork` Protocol each get an
   implementation on the **SQLAlchemy async ORM + `aiosqlite`**, so data survives a restart.
   **`Bank` does not change.** It only sees the Protocols, and this plan keeps `bank.py`
   byte-for-byte as it is.
2. **The unit of work is a database transaction.** `async with uow:` opens one `AsyncSession`.
   On normal exit it commits; on an exception it rolls back. This is the contract
   `InMemoryUnitOfWork` gives today.
3. **A setting chooses the backend.** `BANKING_DATABASE_URL` unset means in-memory (today's
   behaviour). Set to a `sqlite+aiosqlite:///...` file URL, it means SQLite. **The same shared
   repository and unit-of-work tests run against both backends**, through one parametrized
   fixture.
4. **Concurrency safety at the database level** for withdrawals and transfers. SQLite has no
   row locks. This plan therefore uses `BEGIN IMMEDIATE` transactions, so the database
   serializes every unit of work, and optimistic `version` columns on the mutable rows as a
   portable check that fails loudly if that ever stops holding. A table states which
   guarantees still come from `Bank`'s `asyncio` locks and which come from the database.
5. **Schema creation is documented.** Default: `metadata.create_all()` plus a `PRAGMA
   user_version` guard now, and Alembic when the first schema change arrives (open question Q2).

Out of scope, from the CR: PostgreSQL and multiple server instances. A few choices keep those
doors open; they are named where it matters.

Constraints from the main session that this plan keeps:

- Money stays exact: no `float` or `REAL` column.
- Timestamps read back carry `tzinfo is datetime.UTC`, which `Transaction`, `AuditEntry` and
  `IdempotencyRecord` require.
- The database URL comes from settings or the environment. Tests use `tmp_path` files, and no
  local path is written into the repository.
- No personal data (names, usernames, password hashes) shows up in error messages or logs
  (M1, plan review 1).
- Everything passes ruff and `mypy --strict`.
- `V1_CR_COUNT` is not touched.

## Open questions

The defaults are what the plan implements. Questions marked **(owner)** need the owner's
decision before approval. The others are judgment calls the owner may overrule.

| # | Question | Suggested default |
| --- | --- | --- |
| Q1 **(owner)** | Does CR 16 rejoin the 1.0.0 scope? | **No: post-1.0.0**, as the notes already say. `V1_CR_COUNT` stays at 15, and we never change it; only the owner may. A side effect to know about: `scripts/release_guard.py` also blocks a 1.0.0 release while any backlog row is not Done or Dropped. While row 016 is "In progress", no 1.0.0 release can be cut from a tree that contains this branch's backlog. Release 1.0.0 from `main` before merging CR 16, or after CR 16 is Done. If the owner wants CR 16 *inside* 1.0.0, the owner sets `V1_CR_COUNT` to 16 and adds row 16 back to the inbox README's 1.0.0 table. |
| Q2 **(owner)** | Alembic or `create_all`? | **`create_all` now, plus a schema-version guard.** At startup, `create_schema()` creates missing tables, stamps `PRAGMA user_version = 1` on a new database, and refuses to start (`RuntimeError`) on a database stamped with another version. Alembic (1.20.x on PyPI on 2026-12-14) comes with the first schema change, as its own CR. Reasoning §6. |
| Q3 | How is the backend chosen? | **One optional setting, `BANKING_DATABASE_URL`.** Unset means in-memory; set means SQLite. A second `BANKING_STORAGE=memory\|sqlite` setting would allow a contradictory pair. |
| Q4 **(owner)** | Default backend when nothing is configured? | **In-memory, as today.** Tests, CI and `fastapi dev` without a `.env` behave exactly as before. To keep data, set the URL; `development.md` shows how. |
| Q5 | Foreign keys between tables? | **None.** The repository contract says repositories don't check references; `Bank` does. The shared tests store, for example, ledger entries for accounts that were never stored, and an account of an unstored client. Enforced foreign keys would split the contract between the two backends. Unique and primary keys *are* used, because the contract has matching rules. |
| Q6 **(owner)** | What happens when an optimistic version check fails (`StaleDataError`)? | **It propagates and becomes a 500.** With `BEGIN IMMEDIATE` in one process it can't happen, so it signals a broken invariant, like the `RuntimeError`s in `close_client`. A `ConcurrentUpdateError` (409, "retry") is worth adding only when a second instance or PostgreSQL arrives. |
| Q7 | Run the *whole* `Bank` and API suites on SQLite too? | **No.** The shared repository and unit-of-work tests run on both backends, and `tests/sqlite/test_sqlite_bank.py` runs `Bank` end to end on SQLite: every write path, the race tests and a restart. Parametrizing `new_uow` globally would double the suite and break the ~100 tests that use `InMemoryStorage` or `YieldingUnitOfWork` directly. A CI matrix could come later. |
| Q8 **(owner)** | First admin when the database already has users | **"Ensure", not "create".** The lifespan looks up `BANKING_ADMIN_USERNAME`. If the user is missing, the lifespan hashes the password and creates the admin, exactly the in-memory path of today. If it exists and is an admin, it is kept as stored and nothing is hashed, so **`BANKING_ADMIN_PASSWORD` does not rotate an existing admin's password**. If it exists as a customer, startup stops with a `RuntimeError` whose message doesn't contain the username. |
| Q9 | Domain changes needed to rebuild objects from rows | **Yes, small ones.** `Client`, `Account` and `User` get a keyword-only `id: UUID \| None = None` in `__init__` and a `restore(...)` class method. `Transaction` gets one new invariant: `balance_after` must be in the amount's currency. Signatures under Design, reasons in Reasoning §8. |
| Q10 | SQLAlchemy 2.1 or 2.0? | **2.1** (`sqlalchemy[asyncio]>=2.1`; 2.1.10 is the latest on PyPI on 2026-12-14). It is what `pip install sqlalchemy` gives since 2.1.0 (September 2026). It needs Python >= 3.11, and the project requires Python >= 3.12. In 2.1, `greenlet` comes only with the `[asyncio]` extra, so the extra is required. Nothing in this plan depends on 2.1-only features, so 2.0.x (2.0.59) would work too. |
| Q11 | SQLite journal mode | **WAL**, set on every new connection. Outside readers such as a backup or the `sqlite3` shell don't block the app, and the app doesn't block them. The app's own transactions are serialized anyway by `BEGIN IMMEDIATE`. |
| Q12 | Money column type | **Text** (`DecimalText`, a `TypeDecorator`), not `Numeric` or integer cents. Reasoning §4. |

## Design

### Where it sits

```
Bank ──await──▶ UnitOfWork Protocol ──┬─▶ InMemoryUnitOfWork (unchanged)
                                      └─▶ SqliteUnitOfWork ──▶ AsyncSession ──▶ aiosqlite ──▶ bank.db
```

A new adapter package, `src/banking/sqlite/`, sits beside `in_memory/`. The layering doesn't
change: the domain stays sync, the repositories and `Bank` stay async, and the API stays thin.
Only the composition root, `api/main.py`'s lifespan, knows both adapters. `architecture.md`'s
layering needs no change; the new invariants go into its Storage and Concurrency sections (see
Changes by file).

```
src/banking/sqlite/
├── __init__.py                # __all__: the public names below (not re-exported from banking)
├── types.py                   # UtcDateTime, DecimalText (TypeDecorators)
├── models.py                  # Base (DeclarativeBase) and the six *Row classes: the schema
├── database.py                # require_sqlite_url, create_sqlite_engine, create_schema,
│                              #   session_maker, SCHEMA_VERSION, DEFAULT_BUSY_TIMEOUT
├── client_repository.py       # SqliteClientRepository
├── account_repository.py      # SqliteAccountRepository
├── transaction_repository.py  # SqliteTransactionRepository
├── user_repository.py         # SqliteUserRepository
├── idempotency_repository.py  # SqliteIdempotencyRepository
├── audit_log_repository.py    # SqliteAuditLogRepository
└── unit_of_work.py            # SqliteUnitOfWork
```

`models.py` holds seven small classes. That follows `architecture.md`'s rule that small related
classes stay together, as with the Pydantic schemas grouped per resource. The row classes
together *are* one schema on one `Base.metadata`, and a reader wants to see all of it at once.

### Domain changes (sync core)

```python
# client.py
class Client:
    def __init__(self, name: str, *, id: UUID | None = None) -> None: ...
    @classmethod
    def restore(cls, *, id: UUID, name: str, status: ClientStatus) -> Self:
        """Rebuild a stored client exactly (storage adapters only).

        Raises:
            TypeError: If id is not a UUID or status is not a ClientStatus.
            InvalidClientNameError: If the stored name breaks the name rules.
            ValueError: If status is ANONYMISED but the name is not ANONYMISED_CLIENT_NAME
                (a corrupt row would otherwise undo CR 15's erasure). The reverse is not
                checked: an active client may be called "Anonymised client".
        """

# account.py
class Account:
    def __init__(self, client_id: UUID, currency: Currency, *, id: UUID | None = None) -> None: ...
    @classmethod
    def restore(
        cls, *, id: UUID, client_id: UUID, currency: Currency, balance: Money,
        status: AccountStatus,
    ) -> Self:
        """Rebuild a stored account exactly, without replaying its ledger.

        Raises:
            TypeError: On a wrong argument type.
            ValueError: If balance is in another currency or negative, or a CLOSED
                account holds money: states no Account method can reach.
        """

# user.py
class User:
    def __init__(self, *, username: str, password_hash: PasswordHash, role: Role,
                 client_id: UUID | None = None, id: UUID | None = None) -> None: ...
    @classmethod
    def restore(
        cls, *, id: UUID, username: str, password_hash: PasswordHash, role: Role,
        client_id: UUID | None, is_active: bool,
    ) -> Self: ...

# transaction.py
@dataclass(frozen=True, slots=True, kw_only=True)
class Transaction:
    # __post_init__ gains: ValueError unless balance_after.currency is amount.currency.

def check_period_bounds(start: datetime | None, end: datetime | None) -> None:
    """Moved from in_memory/transaction_repository.py (_check_bound + the start > end check),
    so both ledgers validate a period identically. Same messages.

    Raises:
        TypeError: If a bound is not a datetime.
        ValueError: If a bound is naive, or start is after end.
    """
```

`id=None` means "generate `uuid4()`", so every existing caller behaves as before. A given `id`
must be a `UUID` (`TypeError` otherwise). `restore` calls `__init__`, so every construction
rule still runs, and then sets the private state (`_status`, `_balance`, `_is_active`) from
inside the class.

### Persistence types (`types.py`)

```python
class UtcDateTime(TypeDecorator[datetime]):
    """Aware datetimes in, datetime.UTC datetimes out; stored as naive UTC text."""
    impl = DateTime
    cache_ok = True

    @override
    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        # ValueError for a naive value (never guess a zone); else value.astimezone(UTC),
        # tzinfo dropped. Also runs on query bounds, so a bound in +01:00 is compared as UTC.
    @override
    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        # value.replace(tzinfo=UTC): the stored text is UTC, and `tzinfo is UTC` then holds.

class DecimalText(TypeDecorator[Decimal]):
    """Decimal stored as its exact str(); SQLite never sees a float."""
    impl = String
    cache_ok = True
    # bind: TypeError unless Decimal; str(value). result: Decimal(value).
```

SQLAlchemy's SQLite `DATETIME` storage format is fixed width (`YYYY-MM-DD
HH:MM:SS.ffffff`), so comparing the text compares the instants, and `ORDER BY timestamp` is
chronological.

**The decorators are a backstop, not the contract (N2).** An error raised inside a
`TypeDecorator` reaches the caller wrapped in `sqlalchemy.exc.StatementError`, with the
original exception in `.orig`. So every error the Protocols promise (`TypeError`, `ValueError`
for naive bounds and the like) is raised by the repository *before* any SQL runs, through
`check_period_bounds` and the `isinstance` guards. The decorators only stop a bug from writing
bad data. `test_sqlite_types.py` calls the processors directly. `types.py`'s module docstring
and guide page 10 state this, so nobody wraps a query in `pytest.raises(ValueError)`.

### Schema (`models.py`)

| Row class / table | Columns (all `NOT NULL` unless `\| None`) | Keys and indexes |
| --- | --- | --- |
| `ClientRow` / `clients` | `seq: int`, `id: UUID`, `name: str`, `status: ClientStatus`, `version: int` | PK `seq`; unique `id` |
| `AccountRow` / `accounts` | `seq`, `id`, `client_id: UUID`, `currency: Currency`, `balance: Decimal` (`DecimalText`), `status: AccountStatus`, `version` | PK `seq`; unique `id`; index `client_id` |
| `TransactionRow` / `transactions` | `seq`, `id`, `account_id`, `client_id`, `client_name: str`, `type: TransactionType`, `amount: Decimal`, `balance_after: Decimal`, `currency: Currency`, `timestamp: datetime` (`UtcDateTime`), `performed_by: UUID`, `transfer_id: UUID \| None`, `title: str \| None` | PK `seq`; unique `id`; index `(account_id, timestamp)`; index `client_id` (redaction) |
| `UserRow` / `users` | `id: UUID`, `username: str`, `password_hash: str`, `role: Role`, `client_id: UUID \| None`, `is_active: bool`, `version` | PK `id`; unique `username`; index `client_id` |
| `IdempotencyRow` / `idempotency_records` | `user_id: UUID`, `key: str`, `fingerprint: str`, `transaction_id: UUID`, `expires_at: datetime` (`UtcDateTime`) | PK `(user_id, key)` |
| `AuditEntryRow` / `audit_log` | `seq`, `id`, `timestamp` (`UtcDateTime`), `performed_by`, `action: AuditAction`, `target_id: UUID`, `details: dict[str, str]` (`JSON`) | PK `seq`; unique `id`; index `timestamp` |

- **`seq INTEGER PRIMARY KEY` only where the contract promises an order.** That means creation
  order of clients, opening order of accounts, append order for equal ledger timestamps, and
  storage order for equal audit timestamps. In SQLite an `INTEGER PRIMARY KEY` *is* the rowid,
  assigned in insert order. The UUID stays the domain identity, as a unique column. Users and
  idempotency records have no order in the contract, so their natural key is the primary key.
- **Optimistic versions on the rows that are updated.** `ClientRow`, `AccountRow` and `UserRow`
  each declare `version: Mapped[int] = mapped_column()` and
  `__mapper_args__ = {"version_id_col": version}`. The `= mapped_column()` matters (N1): a bare
  `version: Mapped[int]` annotation creates no class attribute, so the `__mapper_args__` line
  would raise `NameError`. (In Java, `@Version` annotates a field that exists; in Python, `x: T`
  alone declares a type but creates nothing.) SQLAlchemy then writes `UPDATE ... SET ...,
  version = :new WHERE seq = :seq AND version = :old` and raises `StaleDataError` when zero
  rows match. It does the same for a two-row flush such as a transfer (verified in plan
  review 1). The version moves only when a column value actually changes; see Risks (N4). The
  ledger, the audit log and the idempotency records are appends or whole replacements, so
  they have no version.
- **Audit `details` are converted at the boundary (S2).** `AuditEntry` holds them as a
  read-only `MappingProxyType`, which `json` can't serialise. The repository writes
  `AuditEntryRow(details=dict(entry.details), ...)`, and `AuditEntry(details=row.details)` on
  the way out copies the plain dict back into a proxy. The row class is where Python types
  become storage types, so this is the only place the conversion happens.
- **Enums** use SQLAlchemy's default `Mapped[SomeEnum]` mapping, which stores the member
  *name* in a `VARCHAR`. Our `StrEnum`s all have name == value, so the database text equals
  the API text.
- **UUIDs** use the default `Mapped[UUID]` → `Uuid` mapping (32-character hex text on SQLite).

### Engine and transactions (`database.py`)

```python
SCHEMA_VERSION: Final = 1
DEFAULT_BUSY_TIMEOUT: Final = timedelta(seconds=5)

def require_sqlite_url(url: str) -> str:
    """Return url if it is a file URL for sqlite+aiosqlite, else raise ValueError.

    Rejects other drivers (sqlite:// is the sync driver), a missing database, and in-memory
    databases (':memory:' or mode=memory): those use one shared connection (StaticPool), so
    two concurrent units of work would share one transaction.
    """

def create_sqlite_engine(url: str, *, busy_timeout: timedelta = DEFAULT_BUSY_TIMEOUT) -> AsyncEngine:
    engine = create_async_engine(
        require_sqlite_url(url),
        connect_args={"timeout": busy_timeout.total_seconds()},
        # Error messages and logs show the SQL but never the values: those hold names,
        # usernames and password hashes (M1, plan review 1).
        hide_parameters=True,
    )
    event.listen(engine.sync_engine, "connect", _on_connect)
    event.listen(engine.sync_engine, "begin", _on_begin)
    return engine

def _on_connect(dbapi_connection: DBAPIConnection, connection_record: ConnectionPoolEntry) -> None:
    # SQLAlchemy's documented aiosqlite recipe: the driver must not emit its own BEGIN.
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()

def _on_begin(connection: Connection) -> None:
    connection.exec_driver_sql("BEGIN IMMEDIATE")   # take the write lock now (Reasoning §2)

async def create_schema(engine: AsyncEngine) -> None:
    """Create missing tables and stamp PRAGMA user_version = SCHEMA_VERSION on a new database.

    Raises:
        RuntimeError: If the database is stamped with another schema version.
    """

def session_maker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """The session factory, made once per engine: expire_on_commit=False, autoflush on."""
```

**Why `hide_parameters=True`.** By default, every `DBAPIError` that SQLAlchemy raises ends its
message with `[parameters: (...)]`, the statement's actual values. Plan review 1 checked this
with a prototype: a duplicate-username `INSERT` put the Argon2 hash into `str(error)`. These
errors become 500s, and the server logs the traceback. With the flag set, the message says
`[SQL parameters hidden due to hide_parameters=True]`. This is the Python counterpart of
switching off Hibernate's bind-parameter logging.

### Unit of work and repositories

```python
class SqliteUnitOfWork:
    """Unit of work over one AsyncSession: one BEGIN IMMEDIATE ... COMMIT / ROLLBACK."""
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None: ...
    # clients / accounts / transactions / users / idempotency / audit_log: read-only
    # properties returning the Protocol types; RuntimeError outside the block (same message).
    async def __aenter__(self) -> Self:
        # RuntimeError("SqliteUnitOfWork is already active; create one per operation");
        # opens a session and builds the six repositories on it. No SQL yet: the session
        # begins (and _on_begin runs) at its first statement.
    async def __aexit__(self, exc_type, exc, traceback) -> None:
        # try: commit if exc_type is None, else rollback
        # finally: await session.close() and clear every attribute (reusable, like in memory)
    def __repr__(self) -> str: ...   # "SqliteUnitOfWork(active=True)": no URL, no path
```

Each `Sqlite*Repository(session: AsyncSession)` has a public constructor and exactly the
Protocol's methods, with the same exceptions, messages and `TypeError` guards as the
in-memory version. The rules:

- **Every read is a `select()` through the session**, never `session.get()`. An ORM `select`
  autoflushes the session's pending changes first, so a block reads its own writes, as the
  `ChainMap` gives today. Every read builds a **new domain object** from the row
  (`Client.restore(...)`, `Transaction(...)`), so callers get copies, like `deepcopy` today.
- **`add` / `append`**: select by ID; raise `ValueError` if present, else
  `session.add(Row(...))`.
- **`update`**: select the row (`...NotFoundError` if absent) and copy the domain fields onto
  it. A row loaded by an earlier `get` in the same block is the same identity-mapped object
  and still holds the version that was read then. So the flush's `WHERE version = :old`
  compares *read in this transaction* with *write in this transaction*: that is the
  optimistic lock.
- **`users.add`**: ID check, then a username select (`UsernameTakenError`), with the unique
  index as the backstop.
- **`users.delete` (S1)**: select the row, then:

  ```python
  await self._session.delete(row)
  # Flush now: inside one flush SQLAlchemy emits INSERTs and UPDATEs before DELETEs, so a
  # later add() of the same username would otherwise hit the unique index before this row
  # is gone.
  await self._session.flush()
  ```

  This is Hibernate's well-known "inserts before deletes" flush order, here in Python. The
  explicit flush states the order the CR 15 contract needs ("a username deleted in the block
  is free again in the same block"), instead of relying on `add` happening to run a select
  first. The repository also keeps the IDs deleted in this unit of work, so `add` of such an
  ID raises `ValueError`, like the in-memory tombstones.
- **`transactions.redact_client_name`**: one ORM `UPDATE transactions SET client_name =
  :placeholder WHERE client_id = :id AND client_name != :placeholder`, the "one statement"
  CR 15 designed for. It autoflushes first and also updates identity-mapped rows, so entries
  staged in the block are redacted too. `seq` and every other column stay as they are, so the
  order and every financial field are kept.
- **`list_by_account`**: `check_period_bounds(start, end)` first, then `WHERE account_id = ?
  [AND timestamp >= ?] [AND timestamp < ?] ORDER BY timestamp, seq`.
- **`audit_log.append`**: `details=dict(entry.details)` (see Schema).
  **`list_newest_first`**: `ORDER BY timestamp DESC, seq DESC LIMIT ? OFFSET ?`. **`count`**:
  `SELECT count(*)`, which includes this block's staged entries thanks to autoflush.
- **`idempotency.save`**: select by `(user_id, key)`, then update the fields or add a row.
  This is not `session.merge()`: two saves of one key in a block must never become two
  `INSERT`s.

### Composition root (`api/settings.py`, `api/main.py`)

```python
# settings.py
class Settings(BaseSettings):
    ...
    database_url: str | None = None   # BANKING_DATABASE_URL; None = in-memory
    @field_validator("database_url")
    @classmethod
    def check_database_url(cls, value: str | None) -> str | None:  # require_sqlite_url's rule

# main.py
@asynccontextmanager
async def _open_storage(database_url: str | None) -> AsyncIterator[UnitOfWorkFactory]:
    """In memory when database_url is None; else engine + schema, disposed on exit."""

async def _ensure_admin(bank: Bank, settings: Settings) -> None:
    """Create the first admin unless it exists (Q8); RuntimeError if the name is a customer's.

    The Argon2 hash of BANKING_ADMIN_PASSWORD is computed only in the "create" branch (N9):
    an existing admin is kept as stored, so the code shows "ensure, don't rotate", and a
    restart does no needless hashing.
    """
```

The lifespan becomes `async with _open_storage(settings.database_url) as new_uow:`, then
`Bank(new_uow=new_uow)`, `_ensure_admin`, `warm_up`, `yield`. The engine is disposed when the
app shuts down. `get_bank`, the routes and `Bank` don't change.

### What the asyncio locks still guarantee, and what the database enforces

Single process, SQLite:

| Mechanism | In memory (today) | With SQLite |
| --- | --- | --- |
| Per-account `asyncio.Lock` | **The** guard against lost updates | Not needed for correctness: `BEGIN IMMEDIATE` serializes every unit of work. Kept because `Bank` is shared, and because it queues same-account work in the event loop (FIFO, cheap) instead of in SQLite's busy handler. |
| Sorted lock order (transfers) | Prevents deadlock | Unchanged. The database lock is always taken **last** (the unit of work is the innermost context manager), so it can't close a cycle. |
| Per-client lock, lock invariant 1 | Stops a stale upsert from resurrecting a deleted login or an erased name | Kept. The database adds its own guard: `update` of a deleted row finds nothing (`UserNotFoundError`) instead of upserting, and a stale version raises `StaleDataError`. |
| `_users_lock` (unique usernames) | The only guard | Kept. The **unique index on `username`** is now the real guard. |
| Idempotency claim set | 409 for a key in flight | Kept, because it gives the 409 at once. The **primary key `(user_id, key)`** guarantees one record per key. Without the claim, a duplicate request would wait and then replay, which is also correct. |
| Statement / report consistency | Holds only because in-memory `await`s never suspend | **Serializable**: one `BEGIN IMMEDIATE` transaction, with no other writer while it runs |
| Lock invariant 2 (no entry for a CLOSED account) | Unchanged | Unchanged |

**New invariant 3** (written into `architecture.md`): *while a unit of work is open, never
await an `asyncio` lock and never open a second unit of work in the same task.* Under `BEGIN
IMMEDIATE`, a nested unit of work waits for a write lock its own outer unit holds. SQLite's
busy handler gives up after the busy timeout, so the result is an `OperationalError: database
is locked` after about 5 s, not a hang. The wait happens on aiosqlite's thread, so the event
loop keeps serving other tasks meanwhile. `Bank` follows the rule today: every lock is entered
before its unit of work, and the existence checks are separate, closed units. A test
documents the failure mode.

Several processes (out of scope): `BEGIN IMMEDIATE`, the unique keys and the version columns
still hold, because they live in the file. The `asyncio` locks and the claim set don't.

## Changes by file

| File | Change |
| --- | --- |
| `pyproject.toml` | **Modified:** dependencies `sqlalchemy[asyncio]>=2.1` (ORM + async extension; pulls `greenlet`) and `aiosqlite>=0.22`, each with a comment. `[tool.pytest.ini_options] markers` registers `memory_only` while step 8 needs it (`--strict-markers` rejects unregistered markers); removed in step 8f. Run `pip-audit`. |
| `.gitignore` | **Modified:** `*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal` (N7: a `sqlite3` shell or a backup tool can still create a rollback journal). A local database holds personal data and is never committed. |
| `src/banking/transaction.py` | **Modified:** `check_period_bounds()` (moved here); `balance_after` currency invariant in `__post_init__`. |
| `src/banking/client.py`, `account.py`, `user.py` | **Modified:** keyword-only `id=None` in `__init__`; `restore()` class method (with the `ANONYMISED` name check on `Client`). |
| `src/banking/in_memory/transaction_repository.py` | **Modified:** uses `check_period_bounds`; `_check_bound` removed. No behaviour change. |
| `src/banking/repositories.py`, `in_memory/client_repository.py` | **Modified:** comments and the module docstring name `banking.sqlite` as the second implementation. |
| `src/banking/sqlite/*.py` | **New:** the package above. |
| `src/banking/api/settings.py` | **Modified:** `database_url` field and validator; the docstring lists `BANKING_DATABASE_URL`. |
| `src/banking/api/main.py` | **Modified:** `_open_storage`, `_ensure_admin`; the lifespan uses them; shutdown disposes the engine. |
| `src/banking/bank.py` | **Unchanged.** Code review checks that `git diff main -- src/banking/bank.py` is empty. |
| `tests/conftest.py` | **Modified:** `backend_uow` fixture: `params=["memory", "sqlite"]` from step 8 (memory only before), the same ids; the SQLite side builds an engine on `tmp_path / "bank.db"`, creates the schema and disposes the engine afterwards. `sqlite_engine`, `sqlite_new_uow` and `sqlite_bank` fixtures for SQLite-only tests. During step 8 only, a `pytest_collection_modifyitems` hook deselects `[sqlite]` items of modules marked `memory_only`; removed in 8f. |
| `tests/helpers.py` | **Modified:** `sqlite_url(path: Path) -> str`. |
| `tests/shared/test_shared_*.py` | **New (moved):** the contract tests from `tests/in_memory/` (list under Test plan), switched from `new_uow` to `backend_uow`, plus the new round-trip tests. Messages that name the class are matched on the shared part (`is already active; create one per operation`). |
| `tests/in_memory/test_in_memory_*.py` | **Modified:** keep only in-memory internals: count reprs, `InMemoryStorage.apply` and tombstones, "stages nothing" (via repr), the nested-unit-of-work isolation test, `__all__`. |
| `tests/sqlite/test_sqlite_types.py`, `test_sqlite_database.py`, `test_sqlite_unit_of_work.py`, `test_sqlite_concurrency.py`, `test_sqlite_bank.py` | **New:** SQLite-only behaviour (Test plan). |
| `tests/test_client.py`, `test_account.py`, `test_user.py`, `test_transaction.py` | **Modified:** tests for `id=`, `restore()`, the currency invariant and `check_period_bounds`. |
| `tests/api/test_api_settings.py`, `test_api_main.py` | **Modified:** `database_url` validation; the lifespan on SQLite (a restart keeps the data and the admin; an admin name held by a customer stops startup). |
| `docs/project/architecture.md` | **Modified:** status line and roadmap (CR 16 revived; 1.0.0 per Q1); layout (`sqlite/`); Storage (SQLite adapter, schema, `seq`, types, the "every read is a select" rule, flush-on-delete, `hide_parameters`); Concurrency (the lock table above, invariant 3, `BEGIN IMMEDIATE`, version columns); "Reads (CR 08)" (now serializable on SQLite); Settings (`BANKING_DATABASE_URL`); the first admin is "ensured"; Key design decisions rows. |
| `docs/project/development.md` | **Modified:** running with SQLite (`BANKING_DATABASE_URL=sqlite+aiosqlite:///./bank.db` in `.env`); what gets created; the schema-version guard; backups (copy while the app is stopped, or `sqlite3 bank.db ".backup ..."`); the file holds personal data. |
| `docs/project/inbox/README.md` | **Modified:** the "dropped" note gains "revived 2026-12-14; post-1.0.0 unless the owner decides otherwise (Q1)". |
| `docs/python-guide/10-sqlalchemy.md` | **New page:** SQLAlchemy 2.x async for a Java developer. It covers: <ul><li>a mapping table: `async_sessionmaker` ≈ `EntityManagerFactory`, `AsyncSession` ≈ `EntityManager`, unit of work ≈ `@Transactional`, identity map ≈ persistence context, autoflush ≈ `FlushMode.AUTO`, `version_id_col` ≈ `@Version`;</li><li>why the domain classes are not mapped directly (`__slots__`, `Final`, copies);</li><li>`Mapped[]` typing without a mypy plugin, and why `version: Mapped[int]` needs `= mapped_column()`;</li><li>`TypeDecorator`, and why its errors arrive as `StatementError`;</li><li>flush order (inserts before deletes) and the explicit flush;</li><li>`hide_parameters`;</li><li>no lazy loading in async (`MissingGreenlet`), and why we define no relationships;</li><li>SQLite transactions (`BEGIN IMMEDIATE`, busy timeout, WAL);</li><li>parametrized contract tests.</li></ul> Ends with the navigation footer. |
| `docs/python-guide/README.md`, `09-fastapi.md` footer, root `README.md` | **Modified:** index entry for page 10; 09's "next" link; the Documentation section. |
| `docs/python-guide/07-testing.md` | **Modified:** a short section, "contract tests: one test, several implementations" (fixture `params`, `ids`, async fixtures with teardown). |
| `docs/python-guide/08-async.md` | **Modified:** one paragraph in §5 on locks vs database transactions and invariant 3; in §7, the unit of work over a real session. |

## Implementation steps

> **Revision 3 changes (binding, from [plan review 2](reviews/plan-review-2.md); they override the steps below where they differ):**
> - **S1:** In step 8, until each `Sqlite*Repository` exists, `SqliteUnitOfWork` exposes it through a property that raises `NotImplementedError` (temporary; removed as each repository lands), so mypy stays green. In `tests/shared/test_shared_unit_of_work.py`, mark tests one by one (not the whole module) with `memory_only` according to the repositories they use, and unmark each in the sub-step that adds its repository. The conftest hook finds `[sqlite]` items through `item.callspec.params` and reports them with `config.hook.pytest_deselected`. The marker and hook are deleted in 8f as planned.
> - **S2:** The N9 test patches `banking.api.main.hash_password` (the name `main.py` imports), not `banking.api.security.hash_password`, so that the cached dummy hash from `warm_up()` doesn't make it depend on test order. Add one sentence to guide 07 §7 on using `monkeypatch` as a call-counting spy.
> - **Nice to know from review 2:** use distinctive username/hash values in the M1 test; add the SQLite classes to the `has_no_update_or_delete` params in 8c and 8f; every new lifespan test uses the `clean_environment` fixture.

Each step starts with the failing test or tests named in it. At the end of every step,
`pytest`, `ruff check .`, `ruff format --check .` and `mypy` are green.

1. **Dependencies.** Add `sqlalchemy[asyncio]` and `aiosqlite` to `pyproject.toml`. Run
   `pip install -e ".[dev]"`, then `pip-audit --skip-editable`, and record the result for the
   scribe. No code yet. If `pip-audit` reports a vulnerability, stop and tell the owner.
2. **Move the period check.** Test first: `test_check_period_bounds_*` in
   `tests/test_transaction.py` (naive, non-datetime, `start > end`, the same messages as
   today). Then move the code and make the in-memory ledger use it. The existing ledger tests
   stay green, unchanged.
3. **Transaction currency invariant.** Test first:
   `test_transaction_with_balance_after_in_another_currency_raises_value_error`. Then
   `__post_init__`.
4. **Rebuildable entities.** Tests first:
   - `test_client_with_given_id_keeps_it`
   - `test_client_with_non_uuid_id_raises_type_error`
   - `test_client_restore_keeps_id_name_and_status` (parametrized over the three statuses)
   - `test_client_restore_anonymised_with_another_name_raises_value_error` (S5)
   - `test_client_restore_active_client_may_bear_the_placeholder_name`
   - `test_account_restore_keeps_balance_and_status`
   - `test_account_restore_rejects_impossible_state` (parametrized: other currency, negative,
     closed with money)
   - `test_user_restore_keeps_is_active`

   Then add `id=` and `restore()` to `Client`, `Account` and `User`.
5. **Shared test harness (in memory only).** Add `backend_uow` to `conftest.py` with the
   single param `"memory"`. Move the contract tests to `tests/shared/` and switch them to
   `backend_uow`. Add the new round-trip tests:
   - `test_closed_and_anonymised_client_round_trip`
   - `test_closed_account_round_trips_status_and_zero_balance`
   - `test_inactive_user_round_trips`
   - `test_money_round_trips_with_its_exponent`
   - `test_entry_with_details_round_trips` (S2)

   All green on memory: a pure test move, plus tests that pin today's behaviour.
6. **Types.** Tests first, in `tests/sqlite/test_sqlite_types.py`:
   - `test_utc_datetime_stores_utc_and_returns_datetime_utc`
   - `test_utc_datetime_converts_other_zones_to_utc`
   - `test_utc_datetime_rejects_naive_value`
   - `test_decimal_text_round_trips_exactly` (parametrized: `"0"`, `"0.01"`, `"10.5"`,
     `"999999999999999.99"`, `"1E+2"`)
   - `test_decimal_text_rejects_float`

   These call the bind and result processors directly (N2). Then write `types.py`.
7. **Engine and schema.** Tests first, in `tests/sqlite/test_sqlite_database.py`:
   - `test_require_sqlite_url_accepts_aiosqlite_file`
   - `test_require_sqlite_url_rejects`, parametrized: `sqlite:///x.db`,
     `postgresql+asyncpg://host/db`, `sqlite+aiosqlite://`, `sqlite+aiosqlite:///:memory:`,
     `sqlite+aiosqlite:///file:x?mode=memory&uri=true`
   - `test_create_schema_creates_tables_and_stamps_version`
   - `test_create_schema_twice_is_harmless`
   - `test_create_schema_refuses_another_schema_version`
   - `test_new_connections_use_wal`
   - `test_database_errors_do_not_show_parameters` (M1): insert two `UserRow`s with the same
     username through a raw session and assert the password hash, the username and the word
     `parameters: (` are not in `str(error)`

   Then write `models.py` and `database.py`.
8. **Turn on the SQLite backend, one shared module at a time (S3).**
   - First, in one green step, add `"sqlite"` to `backend_uow`'s params, build
     `SqliteUnitOfWork` with the six repository attributes, register the `memory_only` marker,
     and put `pytestmark = pytest.mark.memory_only` in every `tests/shared/` module. The
     `conftest` hook deselects their `[sqlite]` items, so the suite stays green.
   - Each sub-step below removes the marker from its modules (red on `[sqlite]`) and makes them
     green:
     - **8a.** The unit of work (`test_shared_unit_of_work.py`) and `SqliteClientRepository`
       (`test_shared_client_repository.py`).
     - **8b.** `SqliteAccountRepository`.
     - **8c.** `SqliteTransactionRepository`, including redaction and the period queries.
     - **8d.** `SqliteUserRepository`, including delete with its flush (S1) and the in-block
       deleted-ID rule.
     - **8e.** `SqliteIdempotencyRepository`.
     - **8f.** `SqliteAuditLogRepository`, including `dict(entry.details)` (S2). Then remove
       the hook and the marker registration: nothing uses them any more.
9. **SQLite-only guarantees.** Tests first, in `tests/sqlite/test_sqlite_unit_of_work.py` and
   `test_sqlite_concurrency.py` (see Test plan): version checks, `BEGIN IMMEDIATE`, the nested
   unit of work, the read-modify-write race without `Bank` locks, the flush on delete,
   connections returned to the pool, persistence across engines, money stored as text. Most of
   these should already pass. One that fails shows a gap left in step 8, to be fixed here.
10. **`Bank` on SQLite.** `tests/sqlite/test_sqlite_bank.py` (see Test plan). It must pass with
    **no change to `bank.py`**. If it doesn't, stop and report: that would be a design
    deviation for the owner.
11. **Settings.** Tests first:
    - `test_database_url_defaults_to_none`
    - `test_database_url_from_environment_is_accepted`
    - `test_invalid_database_url_is_rejected_without_echoing_it` (parametrized like step 7)

    Then add the field and the validator.
12. **Lifespan.** Tests first, in `tests/api/test_api_main.py`:
    - `test_lifespan_without_database_url_uses_memory` (the existing test, renamed if needed)
    - `test_lifespan_with_database_url_keeps_data_across_restarts`: two
      `app.router.lifespan_context(app)` runs on one `tmp_path` file; a client created in the
      first run is listed in the second
    - `test_lifespan_restart_keeps_the_existing_admin`
    - `test_lifespan_restart_does_not_hash_the_admin_password` (N9): `hash_password` is
      monkeypatched to count its calls, and the count is 0 on the second start
    - `test_lifespan_refuses_an_admin_username_held_by_a_customer`

    Then write `_open_storage` and `_ensure_admin`.
13. **Docs and `.gitignore`.** As listed under Changes by file, with the navigation footers.
14. **Final checks.** `pytest --cov=banking` (≥ 90 %), `ruff check .`, `ruff format --check
    .`, `mypy`, `pip-audit --skip-editable`. Run the mutation checks below by hand and report
    which ones were caught.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| SQLAlchemy async (`aiosqlite`) implementations of all six repositories, satisfying the same Protocols | <ul><li>Every test in `tests/shared/test_shared_{client,account,transaction,user,idempotency,audit_log}_repository.py`, run for `[memory]` and `[sqlite]`.</li><li>mypy checks Protocol conformance where `SqliteUnitOfWork`'s properties return the Protocol types.</li><li>`test_sqlite_names_are_importable_from_subpackage` (`__all__`).</li></ul> |
| The unit of work maps onto a database transaction (commit/rollback) | Shared `test_shared_unit_of_work.py`, both backends: <ul><li>`test_exception_after_staging_two_updates_and_two_transactions_changes_nothing`</li><li>`test_reads_inside_block_see_own_staged_changes`</li><li>`test_cancellation_inside_block_discards_staged_changes`</li><li>`test_entering_an_active_unit_of_work_raises_runtime_error`</li><li>`test_repositories_before_entering_raise_runtime_error`</li><li>`test_repositories_after_exit_raise_runtime_error`</li><li>`test_unit_of_work_can_be_reused_after_rollback`</li><li>`test_concurrent_units_of_work_keep_their_changes_apart`</li><li>the commit/discard tests for users, deletes, redaction, idempotency and audit</li></ul> SQLite only: <ul><li>`test_data_survives_a_new_engine_on_the_same_file`</li><li>`test_unit_of_work_returns_its_connection_to_the_pool`: `engine.pool.checkedout() == 0` after success and after failure</li><li>`test_sqlite_unit_of_work_repr_shows_whether_active`</li></ul> |
| A setting chooses in-memory or SQLite; tests run the shared repository tests against both | <ul><li>`test_database_url_defaults_to_none`</li><li>`test_database_url_from_environment_is_accepted`</li><li>`test_invalid_database_url_is_rejected_without_echoing_it`</li><li>`test_lifespan_without_database_url_uses_memory`</li><li>`test_lifespan_with_database_url_keeps_data_across_restarts`</li><li>`test_lifespan_restart_keeps_the_existing_admin`</li><li>`test_lifespan_restart_does_not_hash_the_admin_password`</li><li>`test_lifespan_refuses_an_admin_username_held_by_a_customer`</li><li>the `backend_uow` parametrization itself: each shared test id ends in `[memory]` or `[sqlite]`</li></ul> |
| Concurrency safety for transfers and withdrawals at the database level | `tests/sqlite/test_sqlite_concurrency.py`: <ul><li>`test_concurrent_read_modify_write_without_bank_locks_loses_no_update`: two units of work deposit 30.00 into one account through the repositories, with `await asyncio.sleep(0)` between read and write and **no `Bank` lock**. The result is 60.00, because the second waits for the first's `BEGIN IMMEDIATE`.</li><li>`test_a_reading_unit_of_work_already_holds_the_write_lock`: a second unit of work in another task can't start while the first has only *read*. Busy timeout 0.1 s, so the second gets `OperationalError`.</li><li>`test_nested_unit_of_work_in_one_task_fails_with_database_locked`: documents invariant 3, with a 0.1 s busy timeout.</li><li>`test_update_after_a_concurrent_change_raises_stale_data_error` (N6): open a raw session from `session_maker` (in `async with session.begin():`), build `SqliteAccountRepository(session)`, `get` the account, bump its `version` with `update(AccountRow).where(...).values(version=AccountRow.version + 1).execution_options(synchronize_session=False)` (what another writer would do), change the loaded account's balance, call `update`. Expect `StaleDataError` from `await session.flush()`, not from the `update()` call.</li><li>`test_update_increments_version`: changes a real value (N4).</li></ul> `tests/sqlite/test_sqlite_bank.py`: <ul><li>`test_concurrent_withdrawals_never_overdraw`: ten withdrawals of 30.00 from 100.00 through `asyncio.gather`. Three succeed, the balance is 10.00, and the ledger sum equals the balance.</li><li>`test_opposite_concurrent_transfers_finish_and_keep_the_total`: A→B and B→A, 10 times each. No deadlock, and the total is unchanged.</li><li>`test_concurrent_keyed_retries_move_money_once`</li></ul> |
| Schema creation/migrations approach documented | <ul><li>`test_create_schema_creates_tables_and_stamps_version`</li><li>`test_create_schema_twice_is_harmless`</li><li>`test_create_schema_refuses_another_schema_version`</li><li>documented in `architecture.md`, `development.md` and guide page 10 (code review checks)</li></ul> |
| *Constraint:* `Bank` unchanged | `tests/sqlite/test_sqlite_bank.py` end to end: <ul><li>`test_client_lifecycle_on_sqlite`: create a client, rename it, open an account with an opening deposit, deposit, withdraw, transfer, a statement with bounds, the balances report, the audit log, close the client with payouts, anonymise. The login is then deleted and the username is free again.</li><li>`test_keyed_deposit_replays_after_restart`: the idempotency record and the ledger survive a new engine.</li></ul> `git diff main -- src/banking/bank.py` is empty. |
| *Constraint:* exact money, UTC timestamps | <ul><li>shared `test_money_round_trips_with_its_exponent`</li><li>SQLite only: `test_money_columns_are_stored_as_text` (`SELECT typeof(balance) FROM accounts` is `'text'`)</li><li>SQLite only: `test_timestamps_come_back_with_datetime_utc` (`tzinfo is UTC` on a ledger entry, an audit entry and an idempotency record)</li><li>shared `test_bounds_in_other_time_zones_compare_as_instants`, which runs on SQLite too</li></ul> |
| *Constraint:* no personal data in errors (M1) | `test_database_errors_do_not_show_parameters` |
| *Contract:* a username deleted in a block is free in that block (S1) | <ul><li>shared `test_username_of_user_deleted_in_this_block_is_free`</li><li>SQLite only: `test_delete_flushes_so_the_username_is_free_at_once`, which builds `SqliteUserRepository` on a raw session, calls `delete`, then `session.add(UserRow(...same username...))` with no query in between, and expects `flush()` to succeed</li></ul> |

**Contract tests moving to `tests/shared/`.** All the `async` tests of the six
`test_in_memory_*_repository.py` files and of `test_in_memory_unit_of_work.py` move,
**except** those that read in-memory internals. These stay in `tests/in_memory/`:

- every `repr` test, including the `test_storage_repr_*` tests;
- `test_deleted_user_is_gone_after_commit` and
  `test_user_added_and_deleted_in_one_block_is_never_committed`, which inspect
  `InMemoryStorage`. The shared suite gets behavioural equivalents that read through a new unit
  of work;
- `test_apply_ignores_a_tombstone_for_an_unknown_user`;
- `test_redact_client_name_without_entries_stages_nothing` and
  `test_redact_client_name_leaves_entries_showing_the_placeholder_alone`, which read via `repr`.
  The shared suite gets a behavioural version of the second;
- `test_staged_changes_are_invisible_to_other_units_of_work_until_exit`, which nests units of
  work, and invariant 3 forbids that on SQLite;
- `test_in_memory_names_are_importable_from_subpackage`.

The `has_no_update_or_delete` tests become shared, parametrized over both classes.

### Mutation checks

Change one thing at a time, run the suite, confirm that the named test fails, then revert.

| Mutation | Must be caught by |
| --- | --- |
| Drop `hide_parameters=True` | `test_database_errors_do_not_show_parameters` |
| `_on_begin` emits `BEGIN` (deferred) instead of `BEGIN IMMEDIATE` | `test_a_reading_unit_of_work_already_holds_the_write_lock`; `test_concurrent_read_modify_write_without_bank_locks_loses_no_update` (fails with `database is locked`, as confirmed in plan review 1) |
| Remove the `begin` / `connect` listeners (the driver's legacy implicit transactions) | the same two tests |
| Remove `version_id_col` from `AccountRow` | `test_update_after_a_concurrent_change_raises_stale_data_error`, `test_update_increments_version` |
| Drop the `flush()` in `SqliteUserRepository.delete` | `test_delete_flushes_so_the_username_is_free_at_once` (`IntegrityError` on the unique username) |
| Store `entry.details` without `dict(...)` | `test_entry_with_details_round_trips[sqlite]` and every audit test with details (`mappingproxy is not JSON serializable`) |
| Drop the `ANONYMISED` name check in `Client.restore` | `test_client_restore_anonymised_with_another_name_raises_value_error` |
| `DecimalText` → `Numeric(17, 2)` | `test_money_columns_are_stored_as_text`, `test_money_round_trips_with_its_exponent[sqlite]` |
| `UtcDateTime.process_result_value` returns the naive value | many shared ledger and audit tests on `[sqlite]` (`Transaction` rejects it), `test_timestamps_come_back_with_datetime_utc` |
| `process_bind_param` drops the tzinfo without `astimezone(UTC)` | `test_bounds_in_other_time_zones_compare_as_instants[sqlite]`, `test_utc_datetime_converts_other_zones_to_utc` |
| `__aexit__` always commits | the shared rollback and cancellation tests on `[sqlite]` |
| `__aexit__` never closes the session | `test_unit_of_work_returns_its_connection_to_the_pool` |
| Drop the in-block deleted-ID set in `SqliteUserRepository` | `test_add_of_a_user_deleted_in_this_block_raises_value_error[sqlite]` |
| `restore()` ignores `status` / `is_active` | `test_closed_and_anonymised_client_round_trip[sqlite]`, `test_inactive_user_round_trips[sqlite]` |
| `_ensure_admin` always creates | `test_lifespan_restart_keeps_the_existing_admin` |
| `_ensure_admin` hashes before the lookup | `test_lifespan_restart_does_not_hash_the_admin_password` |
| Remove the settings validator | `test_invalid_database_url_is_rejected_without_echoing_it` |
| Drop `seq` from `ORDER BY` in `list_by_account` / `list_newest_first` | **May survive.** SQLite usually returns rows in index order, and the index ends in the rowid (`seq`). The explicit `ORDER BY` is the contract, not luck, and the reviewer checks it by reading. Report whether this mutation survived. |
| Redaction `UPDATE` without `client_name != placeholder` | **Survives.** The result is identical; the filter only avoids rewriting rows. Accepted, and listed for honesty. |

## Standards that apply

- [06 §2 properties](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  `restore` sets private state from inside the class; no setters.
- 06 §4: module functions, not a `Database` utility class.
- 06 §5 Protocols: structural conformance, no inheritance from the Protocols.
- 06 §7 exceptions: `from None`, the same domain errors as in memory, and safe messages
  (`hide_parameters`).
- 06 §8 typing: `Mapped[]`, `TypeDecorator[T]`, `Self`, and no `type: ignore` (N5: plan
  review 1 confirmed mypy needs none).
- 06 §11 context managers: `__aexit__` returns `None`.
- 06 §12 modules: `__all__`, no re-export from `banking`.
- [07 §4 fixtures](../../../python-guide/07-testing.md#4-fixtures) and §6 parametrize: the
  backend fixture.
- 07 §10 async tests: SQLite really suspends, so the race tests are real.
- 07: no mocks; real SQLite files under `tmp_path`.
- [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks): what each lock
  still protects; invariant 3.
- 08 §6 never block the loop: aiosqlite runs SQLite on its own thread, so the busy wait happens
  there, not in the event loop.
- 08 §7: the unit of work as an async context manager.
- [09 §5 lifespan](../../../python-guide/09-fastapi.md#5-startup-and-shutdown-lifespan): the
  engine is created and disposed there. Also 09's "Settings from the environment".

## Reasoning: why this approach

**1. A separate ORM layer, not mapping the domain classes.** In JPA you would put `@Entity` on
`Account` itself, and SQLAlchemy can do the same ("imperative mapping"). Here it is the wrong
fit:

- `Account`, `User` and `Client` use `__slots__`, and SQLAlchemy instruments mapped classes
  through per-instance state that slotted classes don't offer.
- Mapping would make every loaded `Account` a *managed* object bound to a session. Today's
  contract hands out **copies**, and `Bank` relies on that ("snapshots are returned").
- The domain would start importing SQLAlchemy, and the "sync core" would no longer be pure.

So the persistence model is a separate set of `*Row` classes (the "data mapper" with
explicit translation), and each repository translates in both directions. That costs a few
lines per repository. In return, the domain doesn't know a database exists, the copy
semantics come for free (every read builds a new object), and every Python-to-storage
conversion has one obvious home (S2: `dict(entry.details)`).

**2. `BEGIN IMMEDIATE`, not row locks or plain `BEGIN`.**

- SQLite has no row locks and no `SELECT ... FOR UPDATE` (`with_for_update()`). The finest
  lock it has is "one writer for the whole file".
- Python's `sqlite3` driver, by default, starts a transaction only before the first *write*.
  The reads of a unit of work would then each run on their own, and a statement's two ledger
  queries could see different data. That is why SQLAlchemy documents disabling the driver's
  handling and emitting `BEGIN` from a `begin` event (the recipe in `database.py`).
- Plain `BEGIN` is DEFERRED: the transaction reads first and upgrades to a writer at its first
  `UPDATE`. SQLite's documentation says that upgrade "will fail with SQLITE_BUSY" when another
  connection has written in the meantime. In WAL mode that is `SQLITE_BUSY_SNAPSHOT`, which
  waiting can't fix. Two deposits on *different* accounts, which `Bank` deliberately allows in
  parallel, would then fail at random with a 500.
- `BEGIN IMMEDIATE` takes the write lock up front. SQLite "guarantees that no subsequent
  operations on the same database through the next COMMIT will return SQLITE_BUSY", and the
  busy timeout retries a waiting `BEGIN IMMEDIATE`.

The cost: every unit of work, reads included, runs one at a time. For a single-process
learning app with short transactions, that is the right trade. Every read is consistent, and
plan review 1 confirmed that the event loop stays responsive while a transaction waits.

**3. Optimistic `version` columns as well.** With `BEGIN IMMEDIATE`, a lost update can't
happen, so the version check never fires in normal operation. It is there for three reasons:

- the CR names optimistic locking as a learning goal;
- it is the mechanism that keeps working on PostgreSQL at `READ COMMITTED`, where `BEGIN
  IMMEDIATE` doesn't exist;
- it turns the one remaining way to lose an update (someone changes the transaction mode)
  into a loud `StaleDataError` instead of silently wrong balances.

The domain objects don't carry the version. `Bank` reads and writes in the *same* unit of
work, and the session's identity map remembers the version that was read: the Hibernate
`@Version` mechanism without a domain field. The one write it can't protect is an `update()`
with no earlier read in the block, a blind write. That is last-write-wins, as in memory, and
`Bank` never does it.

**4. Money as text.** SQLite has no decimal type. A `NUMERIC` column stores `0.1` as an IEEE
double, and our maximum `999999999999999.99` has 17 significant digits, one more than a double
holds. `str(Decimal)` → `TEXT` → `Decimal(text)` is exact and keeps the exponent (`10.5` stays
`10.5`; plan review 1 checked `1E+2` too). The domain does all the arithmetic, so the database
never needs to compute with the text. Integer cents would be exact and summable in SQL, but
they lose the exponent and hard-code "2 decimals" into the schema. We need neither SQL
arithmetic nor that coupling.

**5. Timestamps.** SQLite has no time-zone type. `UtcDateTime` stores naive UTC text in
SQLAlchemy's fixed-width format, so a text comparison is a time comparison. On the way out it
attaches `datetime.UTC`, the exact object `Transaction.__post_init__` checks with `is`, which
is the normalisation CR 03's plan asked for. Because the decorator also runs on query
parameters, a statement bound in `+01:00` is converted before it is compared.

**6. `create_all` plus `user_version`, not Alembic yet.** There is exactly one schema version,
and the app creates its own database. Alembic would add a dependency, an `env.py` (async
template), a `migrations/` folder and a revision that says only "create everything": ceremony
with nothing to migrate. The danger of `create_all` is the *second* version, because it never
alters an existing table. The `PRAGMA user_version` guard turns that into a clear startup
error. The CR that first changes the schema brings in Alembic and stamps existing databases.
(Q2: the owner may prefer Alembic now, as a learning goal.)

**7. Shared tests through one parametrized fixture.** `@pytest.fixture(params=[...])` runs
every test that uses the fixture once per param. It is the Python counterpart of a JUnit
abstract test class with one subclass per implementation, without the inheritance. The tests
talk only to the Protocols, so a test that passes on both backends is a statement about the
*contract*. The backend fixture is separate from `new_uow`, so the ~100 tests that reach into
`InMemoryStorage` or wrap `InMemoryUnitOfWork` (the race tests) keep working unchanged. A
temporary `memory_only` marker lets each repository switch its shared module to SQLite in its
own green step (S3), and then disappears.

**8. Why `restore()` needs `id=` in `__init__`.** `id` is `Final`, and mypy accepts assigning a
`Final` attribute only in `__init__`. A `restore()` that sets `obj.id` would fail `mypy
--strict`, and `object.__setattr__` tricks would hide that. So the ID enters through
`__init__`, and `restore()` calls `__init__`, so all validation runs, then sets the private
state from inside the class. `restore()` also refuses states no method can produce, because a
database row is input like any other:

- an account that is closed but holds money;
- an anonymised client whose name isn't the placeholder (S5).

The second check protects the one invariant about personal data: a corrupt or hand-edited row
must not quietly bring an erased name back.

**9. Python vs Java, briefly.**

- No `@Transactional` annotation: the transaction boundary is the visible `async with uow:`.
- No lazy loading: in async SQLAlchemy, touching an unloaded relationship raises
  `MissingGreenlet`, because the implicit I/O would need an `await`. We define no
  relationships at all, because the domain links by ID.
- The types live in `Mapped[...]` annotations, which mypy reads natively; SQLAlchemy 2.x needs
  no plugin. But a bare annotation creates no attribute, hence
  `version: Mapped[int] = mapped_column()` (N1).
- Two Hibernate habits carry over directly: flush order puts inserts before deletes (S1), and
  bind values are not logged (M1).

**Plan review 1:** every finding is accepted. Nothing in this revision disagrees with the
review.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Imperative mapping of the domain classes (`registry.map_imperatively(Account, ...)`) | No row classes or translation code; closest to JPA | Clashes with `__slots__` and `Final`; loaded objects become session-bound, which breaks the copy contract; SQLAlchemy leaks into the domain | Reasoning §1 |
| SQLAlchemy Core only (no ORM) | Less magic; explicit SQL | No identity map, so no `version_id_col`, and optimistic locking would be hand-written; misses the CR's "counterpart of JPA" goal | The ORM is the learning goal |
| Raw `aiosqlite`, no SQLAlchemy | Smallest dependency | Hand-written SQL, type conversion and transactions | The CR names SQLAlchemy 2.0 async |
| Plain `BEGIN` (deferred) + WAL, retry on busy | Readers run in parallel | Random `SQLITE_BUSY` / `BUSY_SNAPSHOT` on parallel writers to different accounts; a retry loop would have to live in `Bank` | Reasoning §2 |
| Pool of one connection (`pool_size=1, max_overflow=0`) | Waiting happens in the asyncio pool queue, with no busy polling | Serialization by the pool, not the database: the AC asks for the database level, and a second process would still need `BEGIN IMMEDIATE` | Default pool + `BEGIN IMMEDIATE`; listed under Risks |
| Version columns only, no `BEGIN IMMEDIATE` | Portable, textbook optimistic locking | On SQLite the deferred-upgrade `SQLITE_BUSY` comes first; conflicts become 500s or need retries | Both: the lock for SQLite, the version as the portable check |
| `Numeric` money column | Standard type | Stored as a float on SQLite; loses precision near `MAX_AMOUNT` | Reasoning §4 |
| Integer minor units (cents) | Exact; SQL `SUM` works | Loses the `Decimal` exponent; bakes "2 decimals" into the schema | Reasoning §4 |
| Alembic now | Real migrations from day one | Ceremony with nothing to migrate | Q2, Reasoning §6 |
| `:memory:` SQLite in tests | Fast | One shared connection (`StaticPool`), so concurrent units of work would share one transaction and the race tests would mean nothing | Files under `tmp_path` (fast enough, realistic) |
| Parametrize `new_uow` for the whole suite | Strongest "Bank unchanged" proof | Doubles the run time; breaks ~100 tests that use in-memory internals | Q7: shared contract tests + a SQLite `Bank` suite |
| Turn SQLite on for all shared modules at once | One step | The suite stays red across six sub-steps, hiding regressions (plan review 1, S3) | Temporary `memory_only` marker, removed module by module |
| Rely on `add`'s select to autoflush a pending delete | One line less | Works only by accident; reordering `add` would break the CR 15 contract (S1) | Explicit `flush()` in `delete` |
| Foreign keys | Database-enforced references | Splits the repository contract between backends | Q5 |
| `session.merge()` for idempotency saves | One call (like JPA `merge`) | Unclear autoflush interplay with a pending row of the same key in one block | Explicit select-then-update-or-add |

## Risks

- **A nested unit of work fails with a timeout (invariant 3).** A future `Bank` method that
  opens a unit of work inside another, or waits for a lock inside one, doesn't hang: it waits
  for the busy timeout (about 5 s) and then fails with `database is locked`, while the event
  loop keeps serving other tasks. Guards: the invariant in `architecture.md`, the test that
  documents it, and the SQLite `Bank` suite, which runs every write path.
- **Busy timeout under load.** Every unit of work waits for the file's write lock, up to 5 s
  by default. Many concurrent requests, or long ones, could raise `database is locked` (a 500).
  That is acceptable for this app. The fallback is the one-connection pool in the alternatives
  table.
- **Errors carry SQL, not data.** With `hide_parameters=True`, an error message still contains
  the SQL text (table and column names), never the values. A future logging change must not
  turn on SQLAlchemy's `echo`, which logs the parameters separately. `development.md` says so.
- **Python's `sqlite3` transaction modes are changing.** Python 3.12 added `autocommit`, and
  SQLAlchemy's docs say the driver's legacy default lasts through 3.15. The
  `isolation_level = None` + `begin` recipe is SQLAlchemy's documented approach today. If a
  later Python changes it, `test_a_reading_unit_of_work_already_holds_the_write_lock` fails
  loudly.
- **The version only moves when a value changes (N4).** SQLAlchemy compares attribute history
  with `==`, so copying equal values onto a row emits no `UPDATE`. So
  `Decimal("150.0")` replacing `Decimal("150.00")` counts as "no change", and the new exponent
  is not written, while in memory the deepcopy would keep it. The domain can't produce an
  equal balance with a new exponent (every operation changes the value), so this isn't a bug
  today. It is documented in `architecture.md`, and `test_update_increments_version` changes a
  real value.
- **Cancellation during commit or close.** `__aexit__` awaits I/O. A second cancellation while
  closing could leave a connection in an unknown state, which SQLAlchemy's pool then resets or
  discards. The single-cancel case is tested (the shared cancellation test).
- **A commit can now fail.** In memory a commit couldn't fail. On SQLite it can raise
  `database is locked`, `StaleDataError`, or a unique-index violation from another process. The
  exception leaves `Bank` as a 500, with the values hidden (M1). Nothing is stored: the
  rollback happens in `close()`. The idempotency claim and the locks are still released
  (`finally` / `async with`).
- **Schema drift.** `create_all` never alters a table. The `user_version` guard turns a
  mismatch into a startup error, and the next schema change must bring Alembic (Q2).
- **Personal data on disk.** Names, usernames and password hashes now live in a file, which is
  git-ignored with its `-wal`, `-shm` and `-journal` companions. `development.md` says the file
  holds personal data. A hard close still erases the name, the login and the name snapshots,
  with an `UPDATE` and a `DELETE`. Known limit: old values can stay in free pages or the WAL
  until they are overwritten. It is documented; `PRAGMA secure_delete` could be a later CR.
- **Library versions move.** On PyPI on 2026-12-14, as checked by plan review 1, the latest
  versions were:
  - SQLAlchemy 2.1.10 (2026-12-04), 2.0 line 2.0.59;
  - aiosqlite 0.22.1;
  - Alembic 1.20.1 (2026-10-22), not used yet.

  The developer re-checks PyPI when pinning and runs `pip-audit`. Plan review 1 found no known
  vulnerabilities with SQLAlchemy 2.1.10, aiosqlite 0.22.1 and greenlet 3.5.6.

Sources for version-specific behaviour, checked 2026-12-14 (versions corrected by plan
review 1):

- SQLAlchemy:
  - [SQLAlchemy 2.1 SQLite dialect](https://docs.sqlalchemy.org/en/21/dialects/sqlite.html):
    the aiosqlite `BEGIN` recipe, `AsyncAdaptedQueuePool` for files, `StaticPool` for
    `:memory:`, the DATETIME storage format, the `autocommit` notes.
  - [SQLAlchemy 2.0 SQLite dialect](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html)
  - [SQLAlchemy 2.1 migration notes](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html):
    Python >= 3.11, `greenlet` only with `[asyncio]`.
  - [SQLAlchemy versioning (`version_id_col`)](https://docs.sqlalchemy.org/en/21/orm/versioning.html)
  - [`create_engine(hide_parameters=...)`](https://docs.sqlalchemy.org/en/21/core/engines.html#sqlalchemy.create_engine.params.hide_parameters)
  - [SQLAlchemy on PyPI](https://pypi.org/project/SQLAlchemy/)
- SQLite:
  - [SQLite: BEGIN TRANSACTION](https://www.sqlite.org/lang_transaction.html)
  - [SQLite result codes (SQLITE_BUSY, SQLITE_BUSY_SNAPSHOT)](https://www.sqlite.org/rescode.html)
- Other libraries:
  - [aiosqlite on PyPI](https://pypi.org/project/aiosqlite/)
  - [Alembic on PyPI](https://pypi.org/project/alembic/)
  - [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html)

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First plan for the revived CR 16 (dropped 2026-12-13, revived 2026-12-14). It applies the database notes recorded since CR 02: <ul><li>CR 02 Q6: ID equality is not needed, because repositories still return copies.</li><li>CR 03: normalise read timestamps to `datetime.UTC`.</li><li>CR 04 Q15: database-level protection.</li><li>CR 08: reads need snapshot isolation; here they are serializable.</li><li>CR 10 / CR 14: the existence check stays a separate unit of work before the lock.</li><li>CR 11 Q10: "create if missing" for the admin.</li><li>CR 12: unique `(user_id, key)`.</li><li>CR 13 N5: audit IDs are unique.</li><li>CR 15: one-statement redaction and delete; lock invariant 1.</li><li>The drop record's follow-ups: rebuild entities without replay; an `id` keyword.</li></ul> |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | <ul><li>**M1:** `hide_parameters=True` on the engine, with `test_database_errors_do_not_show_parameters`, a mutation check, a constraint row in the test plan and a Risks bullet.</li><li>**S1:** `users.delete` flushes explicitly, with `test_delete_flushes_so_the_username_is_free_at_once` and a mutation check.</li><li>**S2:** audit `details` stored as `dict(entry.details)`, with the shared `test_entry_with_details_round_trips` and a mutation check.</li><li>**S3:** step 8 switches the shared modules to SQLite one at a time through a temporary `memory_only` marker, removed in 8f; the marker is registered in `pyproject.toml` meanwhile.</li><li>**S4:** versions corrected: SQLAlchemy 2.1.10 / 2.0.59, aiosqlite 0.22.1, Alembic 1.20.1; PyPI sources added.</li><li>**S5:** `Client.restore` rejects `ANONYMISED` with another name, with two tests and a mutation check.</li><li>**N1:** `version: Mapped[int] = mapped_column()`.</li><li>**N2:** `TypeDecorator` errors arrive as `StatementError`; noted in Design, `types.py` and guide 10.</li><li>**N3:** "deadlock" replaced by "fails with a timeout".</li><li>**N4:** a version moves only on a real value change; added to Risks, and the version test changes a value.</li><li>**N5:** no `type: ignore` allowance.</li><li>**N6:** the stale-data test procedure spelled out.</li><li>**N7:** `*.db-journal` in `.gitignore`.</li><li>**N8:** "requires Python >= 3.12".</li><li>**N9:** `_ensure_admin` hashes only when it creates, with `test_lifespan_restart_does_not_hash_the_admin_password` and a mutation check.</li></ul> Status back to Draft. |
| 3 | [Plan review 2](reviews/plan-review-2.md) (approved with changes, no Must-fix) | Binding note at the top of Implementation steps (S1 step-8 sequencing, S2 spy target, review-2 Nice-to-know). Added by the orchestrator, as the 2-round review limit was reached. Status Approved (owner autopilot pre-approval). |
