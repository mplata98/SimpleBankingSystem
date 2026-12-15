# 10. Databases with SQLAlchemy (async)

[SQLAlchemy](https://docs.sqlalchemy.org/en/21/) is Python's most used database toolkit: a SQL
expression language plus an ORM, roughly JDBC, jOOQ and JPA/Hibernate in one library. This page
explains it for a Java developer, using the SQLite storage this project added in CR 16
([`src/banking/sqlite/`](../../src/banking/sqlite/)). It builds on
[page 8 (async)](08-async.md). Patterns were checked against SQLAlchemy 2.1 and aiosqlite 0.22.

---

## 1. The pieces, mapped to JPA

| JPA / Hibernate | SQLAlchemy 2.x (async) | In this repo |
| --- | --- | --- |
| `DataSource` + connection pool | `AsyncEngine` (`create_async_engine`) | `create_sqlite_engine()` in [`database.py`](../../src/banking/sqlite/database.py) |
| `EntityManagerFactory` | `async_sessionmaker` | `session_maker(engine)` |
| `EntityManager` (persistence context) | `AsyncSession` | one per `SqliteUnitOfWork` |
| `@Transactional` method | `async with` a unit of work that commits or rolls back | [`unit_of_work.py`](../../src/banking/sqlite/unit_of_work.py) |
| First-level cache | Identity map (one object per row per session) | see section 4 |
| `FlushMode.AUTO` | `autoflush=True` (the default) | every read is a `select()` |
| `@Entity` | A class on a `DeclarativeBase` | the `*Row` classes in [`models.py`](../../src/banking/sqlite/models.py) |
| `@Version` | `__mapper_args__ = {"version_id_col": version}` | clients, accounts, users |
| `AttributeConverter` | `TypeDecorator` | [`types.py`](../../src/banking/sqlite/types.py) |
| `hibernate.hbm2ddl.auto=create` | `Base.metadata.create_all` | `create_schema()` |
| Flyway / Liquibase | Alembic | not yet: see section 7 |

The async API is a thin layer over the sync one. SQLAlchemy runs its sync core inside a
**greenlet** (the `[asyncio]` extra installs it) and only switches back to the event loop where
the driver really waits. The driver, `aiosqlite`, runs the standard `sqlite3` module on a
thread of its own, so a slow query or a lock wait never blocks the event loop.

---

## 2. Keep the domain unmapped

**DON'T** map the domain classes (`Client`, `Account`) directly, the way a JPA project puts
`@Entity` on its domain model. Here that would break three things at once:

- the domain classes use `__slots__` and `Final` attributes, and the ORM instruments classes by
  adding its own attribute state;
- a mapped object belongs to its session: change it, and the next flush writes it. But the
  repository contract says loaded objects are **copies**: nothing changes until `update()`;
- the domain would import SQLAlchemy, and `import banking` would pull in a database library.

**DO** keep a separate persistence model (the *data mapper* pattern): one small `*Row` class
per table, and translation in the repository.

```python
# src/banking/sqlite/client_repository.py
def _to_client(row: ClientRow) -> Client:
    """A new Client from its row: every read hands out its own copy."""
    return Client.restore(id=row.id, name=row.name, status=row.status)
```

`Client.restore()` is a classmethod on the domain class: it runs the normal `__init__` (so every
name rule still applies) and then sets the stored status. A corrupt row can't produce an
invalid object.

---

## 3. Declaring tables with `Mapped[]`

```python
class ClientRow(Base):
    __tablename__ = "clients"

    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    name: Mapped[str]
    status: Mapped[ClientStatus]
    version: Mapped[int] = mapped_column()

    __mapper_args__ = {"version_id_col": version}
```

- **The annotation is the column type.** `Mapped[str]` is a non-null VARCHAR,
  `Mapped[str | None]` a nullable one, `Mapped[ClientStatus]` an enum column. mypy understands
  `Mapped[]` natively since 2.0: **no mypy plugin** is needed (the old one is deprecated).
- **`type_annotation_map`** on `Base` chooses the column type for an annotation project-wide:
  here every `Decimal` becomes `DecimalText` and every `datetime` becomes `UtcDateTime`, so no
  column can forget them.
- **Why `version` needs `= mapped_column()`.** A bare `version: Mapped[int]` only declares a type;
  Python creates no class attribute for it, so the class body can't refer to `version` in
  `__mapper_args__`. The empty `mapped_column()` creates the attribute.
- **No `relationship()`.** In async code a lazy load can't happen behind an attribute access (an
  attribute can't `await`), so touching an unloaded relationship raises `MissingGreenlet`. The
  domain links by ID anyway, so the rows have no relationships at all, and nothing can load
  lazily.

---

## 4. The session: autoflush, the identity map and flush order

**Every read is a `select()`, never `session.get()`.** A `select()` first **flushes** the
session's pending changes (autoflush), so the block reads its own writes. `session.get()` may
answer from the identity map without any SQL, so it would skip that.

```python
row = await self._session.scalar(select(ClientRow).where(ClientRow.id == client_id))
```

**The identity map is weak.** Hibernate's persistence context keeps every loaded entity until
the session closes. SQLAlchemy's identity map only holds *weak* references to unchanged objects:
once nothing else refers to a row, Python frees it. That surprised this project. `get()` turned
the row into a `Client` and dropped it; `update()` then selected it again and got the **current**
row from the database, with the current `version`, so the optimistic check compared a version
with itself and never fired. The versioned repositories therefore keep a dict of the rows they
have read for the session's lifetime (`self._rows`). The stale-data test in
[`tests/sqlite/test_sqlite_concurrency.py`](../../tests/sqlite/test_sqlite_concurrency.py)
found it.

**Flush order: inserts before deletes.** Within one flush SQLAlchemy emits INSERTs and UPDATEs
before DELETEs (its unit of work sorts by table dependencies, not by call order). Deleting a user
and adding one with the same username in one block would therefore hit the unique index. The
fix is an **explicit flush** right after the delete:

```python
await self._session.delete(row)
await self._session.flush()  # the DELETE runs now, so the username is free at once
```

**Equal values are not "changes".** SQLAlchemy compares old and new attribute values with `==`.
`Decimal("150.0") == Decimal("150.00")`, so copying the second over the first writes nothing.
Usually that is what you want; know it when the exact representation matters.

---

## 5. Custom column types: `TypeDecorator`

SQLite has no decimal and no time-zone type. `TypeDecorator` wraps a built-in type and converts
on the way in (`process_bind_param`) and out (`process_result_value`), like JPA's
`AttributeConverter`:

```python
class DecimalText(TypeDecorator[Decimal]):
    impl = String
    cache_ok = True  # no per-instance state: statements using it may be cached

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> str | None:
        ...
        return str(value)  # exact: every digit and the exponent

    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else Decimal(value)
```

**Errors from a `TypeDecorator` arrive wrapped.** An exception raised in `process_bind_param`
reaches the caller as `sqlalchemy.exc.StatementError`, not as your `TypeError`. So the
repositories validate their arguments **before** any SQL runs, and the types only guard against
a bug.

---

## 6. SQLite transactions, from Python

- **Python's `sqlite3` begins transactions late.** By default it sends `BEGIN` only before the
  first write, and a plain `BEGIN` is DEFERRED: a reader that later writes must upgrade its
  lock, which fails if another connection wrote meanwhile. The engine turns the driver's
  handling off (`isolation_level = None` in a `connect` event) and sends **`BEGIN IMMEDIATE`**
  from a `begin` event: the write lock is taken up front, so a transaction never fails halfway.
- **Busy timeout.** A second `BEGIN IMMEDIATE` waits for the lock, up to the timeout passed as
  `connect_args={"timeout": ...}` (5 s here), then raises `database is locked`.
- **WAL** (`PRAGMA journal_mode=WAL`, per connection): readers don't block the writer. With
  `BEGIN IMMEDIATE` everywhere it matters less, but it is the recommended mode for an app.
- **One writer at a time** is SQLite's model. Locks between `asyncio` tasks still matter; see
  [08 §5](08-async.md#5-shared-state-and-locks) for how the two kinds of lock fit together.

**`hide_parameters=True`** on the engine keeps bound values (names, usernames, password hashes)
out of error messages and logs; they show `[SQL parameters hidden due to hide_parameters=True]`.
**Never** turn on `echo=True` in this app: it logs the values separately.

---

## 7. The schema: `create_all` now, Alembic later

`Base.metadata.create_all` creates missing tables and never alters an existing one. That is
enough while there is one schema version. `create_schema()` stamps `PRAGMA user_version = 1` on
a new database and refuses to start on any other version, so a mismatch is a clear startup error
instead of a half-working app. The first change to a table brings
[Alembic](https://alembic.sqlalchemy.org/), SQLAlchemy's migration tool (Flyway's counterpart).

---

## 8. Testing two implementations with one test suite

The same repository contract tests run against the in-memory and the SQLite storage, through a
parametrized fixture; see [07 §6](07-testing.md#6-parametrize-instead-of-copy-paste). The
SQLite tests use **real database files** under `tmp_path`, not mocks: a file costs milliseconds,
and only the real database shows flush order, lock waits and type round trips.

---

## Checklist

- [ ] The domain imports nothing from SQLAlchemy; repositories translate rows to domain objects.
- [ ] Every read is a `select()`; no `relationship()`, so nothing loads lazily.
- [ ] Arguments are validated before SQL runs.
- [ ] A delete that frees a unique value is flushed at once.
- [ ] Money and times use the project's `TypeDecorator`s; never a float.
- [ ] The engine hides parameters; `echo` stays off.
- [ ] Tests use a fresh database file under `tmp_path`.

## Further reading

- [SQLAlchemy 2.1: ORM quick start](https://docs.sqlalchemy.org/en/21/orm/quickstart.html)
- [SQLAlchemy: asyncio extension](https://docs.sqlalchemy.org/en/21/orm/extensions/asyncio.html)
- [SQLAlchemy: SQLite dialect, transaction notes](https://docs.sqlalchemy.org/en/21/dialects/sqlite.html)
- [SQLite: transactions](https://www.sqlite.org/lang_transaction.html)

---

<sub>← [9. Web APIs with FastAPI](09-fastapi.md) · [Guide index](README.md)</sub>
