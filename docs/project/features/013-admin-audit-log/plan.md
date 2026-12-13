# Plan for CR-013: Admin audit log

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

Every administrative action that changes the bank is recorded as an `AuditEntry` in an
append-only audit log, written **in the same unit of work as the action**, so the action and its
entry are stored together or not at all. Admins read the log at `GET /api/v1/admin/audit-log`,
newest first, with `limit` / `offset` pagination.

Today three `Bank` methods are admin actions that change state: `create_client`,
`rename_client` and `open_account`. CR 14 (closing) and CR 15 (anonymising) add the other three
actions the CR names; they append their entries the same way. Money operations (deposit,
withdrawal, transfer) are **not** logged here: the ledger already records them with
`performed_by`.

Mapping the CR's fields to names in code:

| CR wording | Field | Notes |
| --- | --- | --- |
| ID | `id: UUID` | `uuid4()`, like `Transaction.id` |
| timestamp | `timestamp: datetime` | UTC, from `Bank`'s injected clock |
| admin user ID | `performed_by: UUID` | The same name as on `Transaction` and on `open_account`: "the user who did it" |
| action (enum) | `action: AuditAction` | A `StrEnum` with the six values the CR lists |
| target ID | `target_id: UUID` | The client or account acted on; the action says which kind |
| details | `details: Mapping[str, str]` | Read-only, and **never personal data** (Q1) |

Decisions already made by earlier CRs that this plan applies:

- **CR 05 note:** each admin method already has exactly one unit of work, so the entry is one
  more staged write in the same block. Prove it with a failing-audit fake and by failing each
  write in turn. (CR 05's suggestion to record the old name is overridden by Q1.)
- **CR 11 note** (Q2 there deferred it here): `create_client` and `rename_client` gain a
  required keyword-only `performed_by: UUID`, passed as `admin.id` from `AdminDep`.
  `open_account` already has it.
- **CR 12 note:** the entry is staged like `_remember` stages the idempotency record. Admin
  endpoints get no idempotency key.
- **CR 10 note:** the `limit` / `offset` query uses the `StatementQuery` pattern: a query model
  with `extra="forbid"`, read with `Annotated[..., Query()]`.
- **CR 09 Q9:** a bare JSON array can't grow later without a breaking change, so this paginated
  endpoint returns an envelope (Q6).
- **CR 16 is dropped:** storage is in memory only. Nothing here is planned for a database.

## Open questions

The owner pre-approved autopilot plans, so each question has a default that this plan uses.
**Flagged** marks a default that changes the agreed design or departs from the CR's wording.
**Owner** marks one the owner should confirm (Q1 and Q3 are with the owner; the defaults are
kept until they reply).

| # | Question | Default (used by this plan) |
| --- | --- | --- |
| Q1 | **Flagged, Owner: departs from the CR's example and from the CR 05 note.** What do `details` hold, given that CR 15 must be able to erase personal data and the log is append-only? | **No personal data, ever:** only IDs and non-personal values (currency codes). So `CLIENT_RENAMED` records **no** old or new name (its `details` are empty). This departs from two sources: the CR's example "old and new name", and the CR 05 plan's note, which suggested taking the old name from `client.name` before `client.rename(...)`. Names, usernames and transfer titles never go in. Then CR 15 has nothing to erase from the audit log, and the log can stay strictly append-only. The audit log keeps IDs, as the ledger does (the owner's CR 15 decision: same IDs, never deleted). If the owner wants the names, the fallback is under Alternatives: CR 15 would then need one deliberate "redact" write on an append-only store. |
| Q2 | Which actions are logged now? | `create_client` (`CLIENT_CREATED`), `rename_client` (`CLIENT_RENAMED`), `open_account` (`ACCOUNT_OPENED`). **Not logged:** reads (`list_clients`, `get_client`, `balances_report`, reading the audit log itself), money operations (AC 5), and `create_admin`. `create_admin` is only called by the lifespan at startup: no admin performs it, so there is no `performed_by` to record, and there is no admin-creation endpoint. |
| Q3 | **Flagged, Owner: changes `Bank`'s API** (as planned in CR 11's note). How does `Bank` learn who acted? | `create_client(..., *, username, password_hash, performed_by: UUID)` and `rename_client(client_id, new_name, *, performed_by: UUID)`: required and keyword-only, like `open_account`'s. A required parameter makes mypy list every call site that must pass the admin. `performed_by` is a `UUID`, not `actor: User`, because `Bank` checks no roles for admin methods (the router's `require_admin` does) and only records the ID. |
| Q4 | Define all six `AuditAction` values now, or only the three used? | **All six**, as the CR lists them in the entry's criterion. The values are part of the API's documented enum from the start, and CR 14 and CR 15 only start emitting them. The same precedent as `TransactionType.CLOSING_PAYOUT`, which CR 03 added for CR 14. |
| Q5 | What `details` does each action carry? | `CLIENT_CREATED`: `{"user_id": "<the new login's ID>"}`. `CLIENT_RENAMED`: `{}` (Q1). `ACCOUNT_OPENED`: `{"client_id": "...", "currency": "USD"}`. The initial balance is **left out**: the opening `DEPOSIT` is a money operation, already in the ledger with `performed_by` (AC 5). Values are strings, so the API shape is a plain `{string: string}` object. |
| Q6 | Response shape and page limits? | An envelope `{"items": [...], "total": 3, "limit": 50, "offset": 0}`. `total` lets a client know when to stop paging. `limit` defaults to **50** (1 to **100**); `offset` defaults to 0 (at least 0). An offset past the end gives `items: []` and the real `total`. Bad values or an unknown parameter give `422 validation_error` (for an admin; a customer gets 403 first). |
| Q7 | "Newest first" by what? | By `timestamp`, descending. Equal timestamps (common with the fixed test clock, and possible with a coarse real clock) list the **later-stored entry first**: committed entries in commit order, then the current unit of work's staged ones. With concurrent units of work, commit order can differ from the order the entries were built in (review N2), so "later-stored", not "later-appended", is the exact rule. This mirrors the ledger query (sorted by time, stable on storage order). |
| Q8 | Does `Bank` check that `performed_by` is a stored admin? | **No**, as in `open_account`: the API passes `admin.id` from `require_admin`, and `Bank` doesn't check roles for admin methods (CR 11 Q1). It guards the type (`TypeError` for a non-`UUID`). |
| Q9 | Are failed or forbidden attempts logged? | **No.** A failed action's unit of work is discarded with its entry, which is the point of "same unit of work". A customer's 403 never reaches `Bank`. A security-event log of failed attempts is a different feature (follow-up). |
| Q10 | Does the API show `performed_by`? | **Yes.** The endpoint is admin-only and "which admin did what" is the CR's motivation. `TransactionOut` hides it because customers read transactions. There is no endpoint that resolves a user ID to a username yet (follow-up). |
| Q11 | A rename to the same name? | Logged like any other rename. The admin performed the action, and comparing names would mean reading a name only to drop it. |

## Design

### Layers

No change to the architecture's shape: sync core, async shell, thin API.

```
GET /admin/audit-log ─▶ routes/admin.py (require_admin on the router) ─▶ Bank.audit_log() ─▶ uow.audit_log
POST /clients, PATCH /clients/{id}, POST /clients/{id}/accounts
    ─▶ routes/clients.py (admin.id) ─▶ Bank admin method: action writes + _audit(...) in ONE unit of work
```

- **Domain (sync), `src/banking/audit.py`:** `AuditAction`, `AuditEntry`, `AuditLogPage`, the
  page-size constants.
- **Repository (async):** the `AuditLogRepository` Protocol in `repositories.py`;
  `InMemoryAuditLogRepository` in `in_memory/audit_log_repository.py`; `uow.audit_log`.
- **Service (async):** `Bank` stages an entry in each admin method's existing block, and gains a
  read method, `audit_log`.
- **API:** `GET /admin/audit-log` in `routes/admin.py`; schemas in `api/schemas/audit.py`.

### Domain: `src/banking/audit.py`

```python
"""AuditEntry: the immutable record of one admin action, and the actions that are recorded."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final, override
from uuid import UUID, uuid4

AUDIT_LOG_DEFAULT_LIMIT: Final = 50
"""Entries per page when the caller gives no limit."""

AUDIT_LOG_MAX_LIMIT: Final = 100
"""The largest page a caller may ask for."""


class AuditAction(StrEnum):
    """An administrative action that changes the bank.

    Money operations are not here: the ledger records them, with performed_by.
    """

    CLIENT_CREATED = "CLIENT_CREATED"
    CLIENT_RENAMED = "CLIENT_RENAMED"
    ACCOUNT_OPENED = "ACCOUNT_OPENED"
    ACCOUNT_CLOSED = "ACCOUNT_CLOSED"  # CR 14
    CLIENT_CLOSED = "CLIENT_CLOSED"  # CR 14
    CLIENT_ANONYMISED = "CLIENT_ANONYMISED"  # CR 15


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditEntry:
    """One admin action: who did what to which client or account, and when.

    details never hold personal data (names, usernames, titles): the log is append-only, so a
    hard close (CR 15) could not erase them. IDs and codes only.

    Raises (on construction):
        ValueError: If timestamp's tzinfo is not datetime.UTC.
        TypeError: If a details key or value is not a str.
    """

    id: UUID = field(default_factory=uuid4)
    timestamp: datetime  # UTC, from Bank's clock
    performed_by: UUID  # the admin user's ID
    action: AuditAction
    target_id: UUID  # the client or account acted on; the action names the kind
    # hash=False: the proxy hashes its underlying dict, which is unhashable; details still take
    # part in ==. The other fields, the unique id among them, keep equal entries' hashes equal.
    details: Mapping[str, str] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        """Check the timestamp and details; store details as a read-only copy."""
        if self.timestamp.tzinfo is not UTC:
            raise ValueError(f"Audit timestamp must be timezone-aware UTC, got {self.timestamp!r}")
        details = dict(self.details)  # a copy: the caller's dict can't change the entry later
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in details.items()):
            raise TypeError("Audit details must map str keys to str values")
        # frozen=True blocks self.details = ...; object.__setattr__ is the documented way to
        # finish initialising a frozen dataclass in __post_init__.
        object.__setattr__(self, "details", MappingProxyType(details))

    @override
    def __str__(self) -> str:
        """A log line: time, action, target, who, and the details if any.

        Example: ``2026-01-15 09:30:00 UTC ACCOUNT_OPENED <id> by <id> (currency=USD)``.
        """
        ...

    # __repr__ is the dataclass-generated one.


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditLogPage:
    """One page of the audit log, newest first, and how many entries the log holds."""

    entries: tuple[AuditEntry, ...]  # a tuple: frozen is shallow
    total: int
    limit: int
    offset: int
    # Generated repr (it includes every entry's repr); no __str__: the API returns JSON.
```

`details` are read-only (`MappingProxyType`) because `frozen=True` is **shallow**: a frozen
dataclass holding a plain `dict` can't be rebound, but its dict can still be changed. Python
3.15's built-in `frozendict` (PEP 814) would fit better, but the project supports 3.12
(`requires-python = ">=3.12"`).

### Repository: `repositories.py` and `in_memory/`

```python
class AuditLogRepository(Protocol):
    """The audit log: append-only, like the ledger. There is deliberately no update or delete."""

    async def append(self, entry: AuditEntry) -> None:
        """Stage a new entry.

        Raises:
            TypeError: If entry is not an AuditEntry.
            ValueError: If an entry with this ID is already in the log.
        """
        ...

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        """Return at most ``limit`` entries after skipping ``offset``, newest first.

        Newest by timestamp; equal timestamps list the later-stored entry first (committed
        entries in commit order, then this unit of work's staged ones). Expects limit >= 1 and
        offset >= 0 (Bank checks).
        """
        ...

    async def count(self) -> int:
        """Return the number of entries (this unit of work's staged ones included)."""
        ...
```

`InMemoryAuditLogRepository(*, committed: dict[UUID, AuditEntry], staged: dict[UUID, AuditEntry])`
uses `ChainMap(staged, committed)`, like the ledger. Entries are frozen, so they are stored and
returned as they are, without copies. The core of the query:

```python
entries = list(self._view.values())  # storage order: committed (commit order), then staged
# reversed() first, then a stable sort: entries with equal timestamps stay later-first.
# (A ChainMap's values view is not reversible, hence the list.)
newest_first = sorted(reversed(entries), key=lambda entry: entry.timestamp, reverse=True)
return newest_first[offset : offset + limit]
```

`InMemoryStorage` gains `audit_log: dict[UUID, AuditEntry]`, one line in `apply()`, and
`audit_log=N` in its repr. `UnitOfWork` and `InMemoryUnitOfWork` gain the `audit_log` property,
which raises `RuntimeError` outside a block like the others.

### Service: `Bank`

Changed signatures (Q3):

```python
async def create_client(
    self, name: str, *, username: str, password_hash: PasswordHash, performed_by: UUID
) -> Client: ...

async def rename_client(self, client_id: UUID, new_name: str, *, performed_by: UUID) -> Client: ...

# unchanged signature; now also logs ACCOUNT_OPENED
async def open_account(
    self, client_id: UUID, currency: Currency, initial_balance: Money, *, performed_by: UUID
) -> Account: ...
```

The **Raises** sections of `create_client` and `rename_client` gain two lines (review S3).
`open_account` already documents the clock's `ValueError`:

```python
Raises:
    TypeError: If performed_by is not a UUID, ...  # the new guard
    ValueError: If the clock does not return a UTC datetime.  # AuditEntry is now built here;
        # the whole action is discarded with it
```

New:

```python
async def audit_log(
    self, *, limit: int = AUDIT_LOG_DEFAULT_LIMIT, offset: int = 0
) -> AuditLogPage:
    """Return one page of the audit log, newest first, with the total number of entries.

    Raises:
        TypeError: If limit or offset is not an int (a bool is rejected too).
        ValueError: If limit is not between 1 and AUDIT_LOG_MAX_LIMIT, or offset is negative.
    """
    _require_page(limit, offset)
    async with self._new_uow() as uow:  # one block: the page and the total agree
        entries = await uow.audit_log.list_newest_first(limit=limit, offset=offset)
        total = await uow.audit_log.count()
    return AuditLogPage(entries=tuple(entries), total=total, limit=limit, offset=offset)

async def _audit(
    self,
    uow: UnitOfWork,
    action: AuditAction,
    *,
    target_id: UUID,
    performed_by: UUID,
    details: Mapping[str, str],
) -> None:
    """Stage the action's entry in the action's own unit of work: logged with it, or not at all."""
    entry = AuditEntry(
        timestamp=self._clock(),
        performed_by=performed_by,
        action=action,
        target_id=target_id,
        details=details,
    )
    await uow.audit_log.append(entry)
```

`_require_page(limit: int, offset: int) -> None` is a module-level guard next to `_require_uuid`.
It rejects `bool` explicitly, because `bool` is a subclass of `int` and `True` would otherwise be
a limit of 1.

How each admin method changes (the audit write is always **last** in the block, after the
action's own writes):

```python
async def rename_client(self, client_id: UUID, new_name: str, *, performed_by: UUID) -> Client:
    _require_uuid(client_id, "client_id")
    _require_uuid(performed_by, "performed_by")
    async with self._new_uow() as uow:
        client = await uow.clients.get(client_id)
        client.rename(new_name)  # may raise: nothing is staged yet, so nothing is logged
        await uow.clients.update(client)
        # No names in details (Q1): the log is append-only and CR 15 must be able to forget them.
        await self._audit(
            uow,
            AuditAction.CLIENT_RENAMED,
            target_id=client.id,
            performed_by=performed_by,
            details={},
        )
    return client
```

- `create_client`: `_require_uuid(performed_by, ...)` first, then the name and `User` checks as
  today; inside the users lock and the block: `clients.add`, `users.add`, then
  `_audit(CLIENT_CREATED, target_id=client.id, details={"user_id": str(user.id)})`.
- `open_account`: after `accounts.add` and the optional opening `append`:
  `_audit(ACCOUNT_OPENED, target_id=account.id, details={"client_id": str(client.id), "currency": account.currency.value})`.

**Check order** is CR 05's with one addition: `performed_by`'s type guard runs with the other ID
guards, before any unit of work. `create_client` now checks `performed_by` before the name.

**Concurrency: nothing new to lock.** An append is a new key (`uuid4`) in the block's own
staging dict, and a commit is a `dict.update` with no `await`, so two concurrent actions can't
lose each other's entries: there is no read-check-write. `create_client` keeps its users lock.
`rename_client` and `open_account` still take no lock (CR 05's reasoning is unchanged).
`test_concurrent_admin_actions_lose_no_audit_entry` pins this.

### API

`api/schemas/audit.py`:

```python
class AuditLogQuery(BaseModel):
    """Query parameters of GET /admin/audit-log."""

    model_config = ConfigDict(extra="forbid")  # ?limt=5 is a 422, not a silent default

    limit: int = Field(default=AUDIT_LOG_DEFAULT_LIMIT, ge=1, le=AUDIT_LOG_MAX_LIMIT)
    offset: int = Field(default=0, ge=0)


class AuditEntryOut(BaseModel):
    """One audit entry in responses (UTC timestamp, written with a trailing Z)."""

    id: UUID
    timestamp: datetime
    performed_by: UUID
    action: AuditAction
    target_id: UUID
    details: dict[str, str]

    @classmethod
    def from_domain(cls, entry: AuditEntry) -> Self: ...  # details=dict(entry.details)


class AuditLogPageOut(BaseModel):
    """A page of the audit log, newest first, and the total number of entries."""

    items: list[AuditEntryOut]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_domain(cls, page: AuditLogPage) -> Self:
        """Build the response schema from a domain AuditLogPage."""
        ...  # items=...: the domain's `entries` are the envelope's `items`
```

`routes/admin.py` (the router already carries `require_admin`, so the new route can't forget it):

```python
@router.get("/audit-log", responses=problem_responses(ErrorCode.VALIDATION_ERROR))
async def audit_log(page: Annotated[AuditLogQuery, Query()], bank: BankDep) -> AuditLogPageOut:
    """Return admin actions, newest first, a page at a time (?limit=&offset=)."""
    return AuditLogPageOut.from_domain(await bank.audit_log(limit=page.limit, offset=page.offset))
```

`routes/clients.py`: `create_client` and `rename_client` take `admin: AdminDep` and pass
`performed_by=admin.id`, as `open_account` already does. No new `ErrorCode`, no new exception:
`Bank`'s `TypeError` / `ValueError` for a bad page are programming errors that the schema makes
unreachable over HTTP. Pydantic's lax mode accepts `?limit=1.0` as 1, and a repeated parameter
takes the last value; both are normal FastAPI behaviour and are not tested as errors.

### What CR 14 and CR 15 do with this

- **CR 14:** `close_account(..., *, performed_by)` logs `ACCOUNT_CLOSED`, and `close_client`
  logs `CLIENT_CLOSED`, each with `_audit` in its own block. Payouts are `CLOSING_PAYOUT`
  ledger entries with `performed_by`, so they are not repeated in the audit log (AC 5). Detail
  values are `str`, so a list of closed account IDs would need a joined string; the suggested
  shape is one `ACCOUNT_CLOSED` entry per account closed, plus one `CLIENT_CLOSED`, which needs
  no list encoding.
- **CR 15:** `anonymise_client` logs `CLIENT_ANONYMISED`. **The audit log needs no change and
  nothing in it is erased**, because it holds no personal data (Q1): only IDs (kept, as in the
  ledger) and currency codes. After CR 15 deletes a login, `CLIENT_CREATED`'s `user_id` points
  at a user that no longer exists. That is intended, not a bug: it matches the "same IDs,
  never deleted" decision, and an ID that leads only to an anonymised record no longer
  identifies anyone in practice. CR 15 still decides the ledger's `client_name` snapshots.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/audit.py` | **New:** `AuditAction`, `AuditEntry`, `AuditLogPage`, `AUDIT_LOG_DEFAULT_LIMIT`, `AUDIT_LOG_MAX_LIMIT` |
| `src/banking/repositories.py` | New `AuditLogRepository` Protocol; module docstring lists it |
| `src/banking/in_memory/audit_log_repository.py` | **New:** `InMemoryAuditLogRepository` |
| `src/banking/in_memory/unit_of_work.py` | `InMemoryStorage.audit_log` field, `apply()` line, repr; `InMemoryUnitOfWork.audit_log` property, set and cleared like the others |
| `src/banking/in_memory/__init__.py` | Export `InMemoryAuditLogRepository` |
| `src/banking/unit_of_work.py` | `audit_log` property on the Protocol |
| `src/banking/bank.py` | `performed_by` on `create_client` / `rename_client`, with their **Raises** sections gaining the `performed_by` `TypeError` and the clock's `ValueError`; `_audit` in the three admin methods; `audit_log()`; `_require_page`; class docstring mentions the audit log |
| `src/banking/__init__.py` | Export `AuditAction`, `AuditEntry`, `AuditLogPage` |
| `src/banking/api/schemas/audit.py` | **New:** `AuditLogQuery`, `AuditEntryOut`, `AuditLogPageOut` |
| `src/banking/api/routes/admin.py` | `GET /audit-log`; module docstring |
| `src/banking/api/routes/clients.py` | `admin: AdminDep` on `create_client` and `rename_client`, passing `performed_by=admin.id` |
| `tests/test_audit.py` | **New:** domain tests |
| `tests/in_memory/test_in_memory_audit_log_repository.py` | **New:** repository tests |
| `tests/in_memory/test_in_memory_unit_of_work.py` | `"audit_log"` in the outside-block parametrize lists; commit / discard / repr tests; the 3 repr strings gain `audit_log=0`; the `__all__` set |
| `tests/test_bank.py` | Audit tests (content, atomicity both ways, rejected actions, concurrency, no personal data, money operations, `audit_log()` paging and guards); `CrashingAuditLog(UnitOfWork)` and `CrashingClientUpdates(UnitOfWork)` fakes; `performed_by=TEST_USER_ID` at direct `create_client` / `rename_client` calls (mypy lists them); the 3 repr strings gain `audit_log=0` (and must stay exact: see step 2) |
| `tests/helpers.py` | `add_client` passes `performed_by=TEST_USER_ID` |
| `tests/api/test_api_admin.py` | Audit-log endpoint tests; module docstring covers both routes |
| `tests/api/test_api_clients.py` | The three admin routes record the logged-in admin |
| `tests/api/test_api_main.py` | Route set and `ADMIN_ROUTES` gain `GET /api/v1/admin/audit-log`; the 403-before-422 test gains a `GET /api/v1/admin/audit-log?limit=0` case |
| `tests/test_package.py` | `__all__` set gains the three names |
| `docs/project/architecture.md` | Status line; package layout (`audit.py`, repositories, `in_memory/audit_log_repository.py`, `schemas/audit.py`, `admin.py` comment); "Who acts" paragraph (around line 339: "record nothing about who acted until CR 13's audit log" becomes the new `performed_by`); "Users (CR 11)" paragraph (around line 348: `create_client(name, *, username, password_hash, performed_by)`); Storage details (audit log); Closing section (audit log holds no personal data); HTTP details for the endpoint; key decisions rows |
| `docs/project/api-errors.md` | `forbidden` → "Returned by" gains `GET /api/v1/admin/audit-log`; `validation_error` mentions bad `limit` / `offset` and unknown query parameters on that endpoint, as it does for the statement's `from` / `to` |
| `docs/python-guide/06-pythonic-practices.md` | §3: "frozen is shallow": `tuple` for sequences, `MappingProxyType` for mappings (`AuditEntry.details`), `frozendict` from 3.15, `field(hash=False)`. §8 (around line 474): the `PasswordHash` "mypy: error" example gains `performed_by=admin.id`, so it still shows exactly one error |
| `docs/python-guide/09-fastapi.md` | §3: the `create_client` route example gains `admin: AdminDep` and `performed_by=admin.id`, to match `routes/clients.py`; and a paginated query model (`AuditLogQuery`, `ge` / `le`, `extra="forbid"`), with why the response is an envelope |

## Implementation steps

Each step starts with failing tests, then the code that makes them pass. Run `pytest`, `ruff`
and `mypy` after each step.

1. **Domain.** Write `tests/test_audit.py`, then `audit.py`:
   - the six action values;
   - a built entry keeps its fields, and its `id` is a fresh UUID;
   - frozen (`FrozenInstanceError`);
   - read-only details (`TypeError` on item assignment), and a copy (changing the source dict
     changes nothing);
   - `ValueError` for a naive or non-UTC timestamp;
   - `TypeError` for a non-str details key or value;
   - equal fields are equal, and `hash(entry)` works;
   - `str` with and without details, and `repr`.

   Then export the three names in `banking/__init__.py` and update `test_package.py`.
2. **Repository and unit of work.** Repository tests first:
   - read-your-writes in one block;
   - visible after commit, gone after discard;
   - duplicate ID `ValueError` and non-entry `TypeError`;
   - newest first by timestamp even when stored out of time order;
   - equal timestamps list the later-stored entry first;
   - `limit` / `offset` slicing, and an offset past the end;
   - `count` includes staged entries **and** committed ones (one of each);
   - no `update` / `delete` / `remove` attributes;
   - repr counts.

   Then the unit-of-work tests: the `"audit_log"` parametrize entries, commit / discard, and the
   storage repr. Then the Protocol, the in-memory class, the storage field and `apply` line, the
   property and the export. Update the six repr strings in `test_in_memory_unit_of_work.py` and
   `test_bank.py` in this step. **Keep them as exact `repr(storage)` comparisons.** In
   `test_create_client_stores_nothing_when_a_write_fails` and
   `test_open_account_stores_no_opening_deposit_when_account_write_fails`, the `audit_log=0` is
   what makes them atomicity checks (mutations B2 and D2). Don't "simplify" them into
   per-repository assertions: a summary of the whole store also catches writes to repositories
   added later.
3. **`performed_by` on `create_client` and `rename_client` (no audit yet).** Tests first:
   `test_create_client_with_string_performed_by_raises_type_error` and
   `test_rename_client_with_string_performed_by_raises_type_error`. Then the parameters, guards
   and Raises sections, `add_client` in `helpers.py`, every direct call in `tests/` (mypy lists
   them), and the two routes (`admin: AdminDep`). Everything else must still pass unchanged.
4. **Admin actions write entries.** `test_bank.py` tests first:
   - one test per action for the content;
   - the bank's clock is used;
   - rejected actions log nothing;
   - the failing-audit fake (all three actions);
   - the failing-action-write fakes, including the new `CrashingClientUpdatesUnitOfWork`;
   - the concurrency test;
   - no personal data;
   - money operations add no entries.

   Then `_audit` and the three calls, and the clock's `ValueError` in the two Raises sections.
   Before moving on, run the atomicity tests against all six mutations (B, B2, C, C2, D, D2).
5. **`Bank.audit_log`.** Tests first:
   - newest first;
   - `limit` / `offset` paging;
   - `total` counts every entry (3 entries, `limit=2`);
   - an empty log;
   - the guard cases (parametrized: `limit` 0, 101, `True`, `"5"`; `offset` -1, `1.0`).

   Then `_require_page` and `audit_log`.
6. **API.** `test_api_admin.py` and `test_api_clients.py` tests first, plus the three changes
   in `test_api_main.py`. Then `schemas/audit.py` and the route. Fixture note (review N6): with
   `add_client` passing `performed_by`, the `opened_account` / `customer` fixtures write
   `CLIENT_CREATED` and `ACCOUNT_OPENED` entries, and the `admin` fixture writes none. Audit-log
   tests that pin exact JSON use only the `api` fixture and arrange their own entries.
7. **Docs.** Everything listed under Changes by file:
   - `architecture.md`, including the paragraphs around lines 339 and 348;
   - `api-errors.md`;
   - guide 06 §3 and the §8 mypy example;
   - guide 09 §3, both the `create_client` example and the query model.
8. **Finish.** `pytest --cov=banking` (at least 90%; new modules at 100%), `ruff check .`,
   `ruff format --check .`, `mypy`, `pre-commit run --all-files`. Then run the mutation checks
   below, one at a time, each reverted afterwards (with `PYTHONDONTWRITEBYTECODE=1`). No
   dependency changes, so `pip-audit` is optional.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| An immutable `AuditEntry`: ID, timestamp, admin user ID, action (enum), target ID, details | In `tests/test_audit.py`: `test_audit_actions_are_the_six_admin_actions`, `test_entry_keeps_its_fields_and_gets_a_fresh_id`, `test_entry_is_frozen`, `test_entry_details_are_read_only`, `test_changing_the_source_dict_changes_no_entry`, `test_entry_rejects_a_non_utc_timestamp` (parametrized: naive, `+01:00`, a zero-offset zone other than `UTC`), `test_entry_rejects_non_str_details` (parametrized: key, value), `test_entries_with_equal_fields_are_equal`, `test_entry_is_hashable`, `test_entry_str_is_a_log_line` (with and without details), `test_entry_repr_shows_every_field` |
| Append-only `AuditLogRepository` (async Protocol + in-memory) | In `tests/in_memory/test_in_memory_audit_log_repository.py`: `test_appended_entry_is_visible_in_the_same_unit_of_work`, `test_committed_entry_is_visible_to_a_later_unit_of_work`, `test_discarded_entry_is_not_stored`, `test_append_existing_id_raises_value_error`, `test_append_non_entry_raises_type_error`, `test_list_newest_first_orders_by_timestamp_not_storage_order`, `test_entries_with_equal_timestamps_list_the_later_stored_first`, `test_list_pages_with_limit_and_offset`, `test_offset_past_the_end_gives_an_empty_page`, `test_count_includes_committed_and_staged_entries` (one committed, one staged: `count() == 2`), `test_repository_has_no_update_or_delete`, `test_repr_shows_counts_only`. In `test_in_memory_unit_of_work.py`: `test_audit_entries_are_committed_on_normal_exit`, `test_audit_entries_are_discarded_on_error`, `test_storage_repr_counts_audit_entries`, and `"audit_log"` in both outside-block parametrize lists. The `new_uow` fixture is typed as the Protocol alias, so mypy checks that the in-memory classes satisfy the Protocols. |
| Each admin action is logged in the same unit of work as the action itself | In `tests/test_bank.py`. **Content:** `test_create_client_logs_client_created_with_the_login_id`, `test_rename_client_logs_client_renamed`, `test_open_account_logs_account_opened_with_client_and_currency`, `test_audit_entry_records_performed_by_and_the_bank_clock` (`SettableClock`). **Atomicity, the audit write fails** (`CrashingAuditLogUnitOfWork`): `test_create_client_stores_nothing_when_audit_write_fails`, `test_rename_client_keeps_old_name_when_audit_write_fails`, `test_open_account_stores_nothing_when_audit_write_fails` (no account, no opening deposit). **Atomicity, the action's write fails:** the existing `test_create_client_stores_nothing_when_a_write_fails` and `test_open_account_stores_no_opening_deposit_when_account_write_fails` (their exact repr strings now include `audit_log=0`), and the new `test_rename_client_logs_nothing_when_client_update_fails` (`CrashingClientUpdatesUnitOfWork`). The mutation table maps each direction for each action to its test. **Rejected actions:** `test_rejected_admin_action_logs_nothing` (parametrized: invalid name on create, taken username, invalid rename, unknown client on rename, unknown client on open, negative initial balance). **Guards:** `test_create_client_with_string_performed_by_raises_type_error`, `test_rename_client_with_string_performed_by_raises_type_error`. **Concurrency:** `test_concurrent_admin_actions_lose_no_audit_entry` (`racing_bank`, 10 concurrent renames give 10 entries). **CR 15:** `test_audit_log_holds_no_personal_data`, parametrized over `"Ann Smith"`, `"Ann Jones"` and `"ann.smith"`, with one assertion on `repr(page)` (snippet below). In `tests/api/test_api_clients.py`: `test_create_client_records_the_logged_in_admin`, `test_rename_client_records_the_logged_in_admin`, `test_open_account_records_the_logged_in_admin`. |
| `GET /api/v1/admin/audit-log` (admin only), newest first, with `limit`/`offset` pagination | In `tests/test_bank.py`: `test_audit_log_lists_entries_newest_first`, `test_audit_log_pages_with_limit_and_offset`, `test_audit_log_total_counts_every_entry` (3 entries, `limit=2`: `total == 3` and `len(page.entries) == 2`), `test_audit_log_of_a_new_bank_is_empty`, `test_audit_log_with_invalid_page_raises` (parametrized `TypeError` / `ValueError` cases). In `tests/api/test_api_admin.py`: `test_audit_log_returns_admin_actions_newest_first` (the full JSON of one page), `test_audit_log_paginates_with_limit_and_offset`, `test_audit_log_defaults_to_limit_50_and_offset_0`, `test_audit_log_with_offset_past_the_end_returns_no_items_and_the_total`, `test_audit_log_with_invalid_page_returns_422_validation_error` (parametrized: `limit=0`, `limit=101`, `limit=abc`, `offset=-1`; not `1.0`, which lax mode accepts), `test_audit_log_with_unknown_parameter_returns_422_validation_error` (`?limt=5`). In `tests/api/test_api_main.py`: the route-set test, and `ADMIN_ROUTES` gains `audit-log`, so `test_admin_endpoint_called_by_customer_returns_403_forbidden[audit-log]` and the 401 walk cover it. The 403-before-422 test gains a `?limit=0` case: a customer never learns the query model. |
| Money operations are **not** duplicated here | `test_money_operations_add_no_audit_entries` in `tests/test_bank.py` (deposit, withdrawal and transfer by an admin: `total` unchanged); `test_open_account_logs_account_opened_with_client_and_currency` asserts that the details hold **no** amount; `test_audit_actions_are_the_six_admin_actions` pins the enum (no money action); `test_money_requests_add_no_audit_entries` in `tests/api/test_api_admin.py` |

Test-writing notes:

- **Fakes** follow the existing `Crashing*` style in `tests/test_bank.py`:

  ```python
  class CrashingAuditLog:
      """An AuditLogRepository whose append() always fails."""

      async def append(self, entry: AuditEntry) -> None:
          raise SimulatedCrashError

      async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
          return []

      async def count(self) -> int:
          return 0


  class CrashingAuditLogUnitOfWork(InMemoryUnitOfWork):
      """An InMemoryUnitOfWork whose audit log fails: after the action's writes were staged."""

      @property
      @override
      def audit_log(self) -> AuditLogRepository:  # Protocol type: mypy checks the fake
          return CrashingAuditLog()
  ```

  `CrashingClientUpdates` wraps the real `ClientRepository` and fails only `update()`, like
  `CrashingAccountUpdates`. A rename must read the client before the failing write.
- **The no-personal-data test** (review S4) is one assertion per forbidden string, with no
  loop. The generated `AuditLogPage.__repr__` includes every entry's repr, and so every
  `details` value. CR 14 and CR 15 extend it with parameters:

  ```python
  @pytest.mark.parametrize("personal", ["Ann Smith", "Ann Jones", "ann.smith"])
  async def test_audit_log_holds_no_personal_data(bank: Bank, personal: str) -> None:
      client = await add_client(bank, "Ann Smith", username="ann.smith")
      await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

      page = await bank.audit_log()

      assert personal not in repr(page)
  ```

- Arrange through the normal `bank`, then act with a `Bank` over the crashing unit of work on
  the **same** `storage`, and assert through a plain `new_uow()` block or `repr(storage)`.
- Entries are compared by fields, and the `id`s by value. No test reads the real time: the
  timestamps come from `fixed_clock` or `SettableClock`, and repository tests build entries
  with explicit `FIXED_TIME + timedelta(...)` times.

### Mutation checks

Apply each mutation alone, run the named test, and confirm it fails. Then revert.

| # | Mutation | Must fail |
| --- | --- | --- |
| A | `_audit` call removed from `rename_client` | `test_rename_client_logs_client_renamed` |
| B | `create_client`'s `_audit` moved to its own `async with self._new_uow()` **after** the action's block | `test_create_client_stores_nothing_when_audit_write_fails` |
| B2 | `create_client`'s `_audit` moved to its own unit of work **before** the action's block | `test_create_client_stores_nothing_when_a_write_fails[client-write]` and `[user-write]` (only because their exact repr strings include `audit_log=0`) |
| C | `rename_client`'s `_audit` moved to its own unit of work **before** the action's block | `test_rename_client_logs_nothing_when_client_update_fails` |
| C2 | `rename_client`'s `_audit` moved to its own unit of work **after** the action's block | `test_rename_client_keeps_old_name_when_audit_write_fails` |
| D | `open_account`'s `_audit` moved to its own unit of work **after** the block | `test_open_account_stores_nothing_when_audit_write_fails` |
| D2 | `open_account`'s `_audit` moved to its own unit of work **before** the block | `test_open_account_stores_no_opening_deposit_when_account_write_fails` (exact repr string with `audit_log=0`; the ledger-write test asserts only `list_accounts == []` and would not catch it) |
| E | `InMemoryStorage.apply` forgets `audit_log` | `test_audit_entries_are_committed_on_normal_exit` |
| F | `reverse=True` dropped from the sort (oldest first) | `test_list_newest_first_orders_by_timestamp_not_storage_order` |
| G | `reversed(...)` dropped before the sort (ties oldest first) | `test_entries_with_equal_timestamps_list_the_later_stored_first` |
| H | `offset` ignored in the slice | `test_list_pages_with_limit_and_offset` |
| I | `Bank.audit_log` builds `total=len(entries)` instead of `await uow.audit_log.count()` | `test_audit_log_total_counts_every_entry` (3 entries, `limit=2`) |
| I2 | The repository's `count` returns `len(self._view.maps[0])` (staged only) | `test_count_includes_committed_and_staged_entries` |
| J | `MappingProxyType` wrapping removed (the copied `dict` stored) | `test_entry_details_are_read_only` |
| K | `dict(self.details)` copy removed (the caller's mapping wrapped directly) | `test_changing_the_source_dict_changes_no_entry` |
| L | `hash=False` removed from `details` | `test_entry_is_hashable` (`TypeError: unhashable type: 'dict'`) |
| M | The duplicate-ID check removed from `append` | `test_append_existing_id_raises_value_error` |
| N | `rename_client` puts `{"old_name": ..., "new_name": ...}` in details | `test_audit_log_holds_no_personal_data[Ann Smith]` and `[Ann Jones]` |
| O | `open_account` logs the client's ID as `target_id` | `test_open_account_logs_account_opened_with_client_and_currency` |
| P | The rename route passes `performed_by=client_id` instead of `admin.id` | `test_rename_client_records_the_logged_in_admin` |
| Q | `le=AUDIT_LOG_MAX_LIMIT` removed from `AuditLogQuery.limit` | `test_audit_log_with_invalid_page_returns_422_validation_error[limit-101]` |
| R | `extra="forbid"` removed from `AuditLogQuery` | `test_audit_log_with_unknown_parameter_returns_422_validation_error` |
| S | `_require_page`'s `bool` check removed | `test_audit_log_with_invalid_page_raises[limit-True]` |
| T | The audit-log route moved to a router without `require_admin` | `test_admin_endpoint_called_by_customer_returns_403_forbidden[audit-log]` |
| U | The timestamp UTC check removed from `AuditEntry` | `test_entry_rejects_a_non_utc_timestamp` |

## Standards that apply

- [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  `AuditEntry` and `AuditLogPage` are frozen, slotted and `kw_only`. "Frozen is shallow", so
  the tuple and the `MappingProxyType`.
- [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  `AuditLogRepository` is structural, with one implementation and no ABC.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): no new
  `BankingError`. Bad page arguments are programming errors (`TypeError` / `ValueError`), as
  statement bounds are.
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Mapping[str, str]` in
  signatures (accept the read-only interface), and `Final` constants.
- [06 §13 documentation](../../../python-guide/06-pythonic-practices.md#13-documentation): the
  Raises sections list the new guard and the clock's `ValueError`.
- [07 §3 Arrange / Act / Assert](../../../python-guide/07-testing.md#3-structure-each-test-as-arrange-act-assert),
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste)
  and [07 §7 fakes](../../../python-guide/07-testing.md#7-mocks-and-test-doubles): one
  hand-written fake per write, injected through the unit-of-work factory, with no
  `unittest.mock`; the no-personal-data test has no loop.
- [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests): `racing_bank` for
  the concurrency test.
- [08 §5 shared state and locks](../../../python-guide/08-async.md#5-shared-state-and-locks):
  why appends need no lock.
- [09 §3 a route](../../../python-guide/09-fastapi.md#3-a-route-step-by-step),
  [09 §4 Depends](../../../python-guide/09-fastapi.md#4-dependency-injection-with-depends) and
  [09 §8 auth](../../../python-guide/09-fastapi.md#8-authentication-and-authorization): a thin
  route, a query model, and `AdminDep` for "who".

## Reasoning: why this approach

**1. The entry is staged inside the action's own block.** "Same unit of work" is the CR's real
requirement: an action without its entry, or an entry without its action, would make the log
lie. Every admin method already runs exactly one `async with self._new_uow() as uow:` block
(CR 05), so the entry is one more staged write, and the existing commit makes both visible at
once. This is the same move CR 12 made with `_remember`. In Spring you'd reach for a
`@Transactional` service plus an `AuditService` called in the same transaction. Here the unit
of work *is* the transaction, and it is passed explicitly, so there is no thread-local
transaction context to get wrong.

**2. Proving it takes two fakes per action, not one.** A failing audit write proves only that a
Bank which logs *after* the action (in a second block) is caught: the action committed first.
A Bank that logs *before* the action, in its own block, passes that test, because the audit
crash stops everything. So each action also needs a test where the **action's** write fails,
then asserts no entry was stored. `create_client` and `open_account` already have those fakes;
their exact `repr(storage)` assertions now include `audit_log=0`, which is what catches an
entry logged too early. `rename_client` needs `CrashingClientUpdates`, because
`CrashingClients` fails on `get()`, before anything could be logged. This is CR 05's "fail each
write in turn" rule. The mutation table lists both directions for each action (B/B2, C/C2,
D/D2), so the claim rests on evidence, not on reading the code.

**3. No personal data in the log (Q1).** The audit log and CR 15 pull in opposite directions:
an audit log is append-only by nature, and CR 15 must erase personal data. There are two ways
to reconcile them: keep personal data out of the log, or give CR 15 a way to rewrite entries.
Rewriting turns "append-only" into "append-only except...", and needs a write that the
`ChainMap` staging can't express cleanly (the same tombstone problem as CR 15's login delete).
Keeping it out costs one thing: the log no longer says what a client was renamed *from*. It
still says who renamed which client and when, which is the owner's motivation ("which admin
did what"). That is why the default departs from the CR's example (an "e.g.", not a
criterion) and from the CR 05 note, and why the owner is asked to confirm. The rule is stated
where future code will see it: in `AuditEntry`'s docstring and in
`test_audit_log_holds_no_personal_data`.

**4. `details` as a read-only `Mapping[str, str]`.** The CR wants free-form details per action,
and a dict of strings is the simplest shape that serialises directly to JSON. Strings only,
because every value we store is an ID or a code. Typed values would only be converted back to
strings at the API. In Java this would be an `ImmutableMap` or `Map.copyOf`. Python's
`dataclass(frozen=True)` stops `entry.details = ...` but not `entry.details["x"] = ...`, so
`__post_init__` copies the mapping and wraps it in `types.MappingProxyType`, the standard
library's read-only view. Two consequences, both handled:

- **The hash.** Since Python 3.12, a proxy hashes the mapping it wraps, and a `dict` is
  unhashable, so `hash(entry)` would raise. `details` is therefore excluded from the generated
  `__hash__` (`field(hash=False)`), but it still takes part in `==`. Hashing a subset of the
  fields that `==` compares is always safe: equal objects still have equal hashes. That is the
  `__hash__` contract, the same as Java's `equals` / `hashCode`.
- **Initialisation.** `__post_init__` must use `object.__setattr__`, the documented escape
  hatch for frozen dataclasses.

**5. `performed_by: UUID`, not `actor: User`, on the admin methods (Q3).** The account methods
take `actor: User` because `Bank` *authorizes* with it (CR 11). The admin methods authorize
nothing in `Bank` (the router's `require_admin` does), so a `User` would be carried only for its
ID. A `UUID` matches `open_account`, the ledger's field name, and CR 11's note. A *required*
keyword parameter, with no default, is what makes mypy list every caller.

**6. Ordering and pagination.** The ledger already sorts by timestamp with stable ties, so the
audit log uses the same rule, reversed. The ties matter in practice: every test uses a fixed
clock, so without a tie rule "newest first" would be undefined. `sorted(reversed(entries), ...,
reverse=True)` is the whole trick: Python's sort is stable even with `reverse=True` (equal keys
keep their input order), so reversing the input first puts later-stored entries first. The
input order is storage order: committed entries in commit order, then staged ones. Under
concurrency that can differ from the order the entries were built in, hence "later-stored".
An envelope with `total` follows CR 09's warning that a bare array can't grow without a
breaking change. The limits live in `audit.py` as constants used by both `Bank` and the
schema, so the rule is stated once. `Bank` checks them too, because Python callers bypass the
schema.

**7. Repository takes `limit` / `offset`.** A database would push them into SQL (`LIMIT` /
`OFFSET`), so they belong in the Protocol, not in `Bank` slicing a full list. The in-memory
version sorts everything on each call (O(n log n)), which is fine for an in-memory log.
`count()` is read in the same block, so `total` and the page agree.

**8. No lock.** A lock protects an invariant across a read-check-write. An append of a fresh
`uuid4` key has no such invariant: two concurrent blocks stage different keys, and each commit
is a `dict.update` with no `await`. Adding a lock "to be safe" would serialise unrelated admin
actions for nothing. The concurrency test proves no entry is lost.

**9. `create_admin` is not audited.** The only caller is the lifespan at startup. Recording it
would need a fake `performed_by` (the very `SYSTEM_USER_ID` that CR 11 removed), or the new
admin's own ID, which would claim the admin created itself.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Store old and new names in `CLIENT_RENAMED` details; CR 15 redacts that client's entries | Matches the CR's example; a fuller history | The log is no longer append-only; needs a rewrite through the `ChainMap` staging; easy for a later CR to forget a store | Personal data would outlive a hard close, or the append-only rule would break. **The owner's fallback if Q1 is rejected:** CR 15 adds `AuditLogRepository.redact(target_id)` that replaces the details of that client's entries, in the anonymise unit of work. |
| Store names encrypted with a per-client key, and delete the key on hard close ("crypto-shredding") | Append-only and erasable | Key management and a crypto dependency for a study project | Far beyond the CR's size |
| Log in a separate unit of work (or a background task, or an event bus) after the action | Keeps admin methods unchanged | An action can commit without its entry; a crash loses the trail | Breaks the CR's "same unit of work" criterion |
| A `@audited(AuditAction.X)` decorator on `Bank` methods | Pythonic-looking; no call in the body | The decorator can't reach the method's unit of work, so it would need its own (the previous row); details need values from inside the method | Wrong layer for an atomic write |
| Audit in the API layer (a middleware or a dependency) | No `Bank` change | Python callers bypass it; runs outside the unit of work; doesn't know the created IDs | Not atomic and not complete |
| Python's `logging` module as the audit log | No new storage | Not queryable through the API; not atomic with the action; log files leave the bank's control (personal data) | The CR wants a repository and an endpoint |
| Typed details per action (a dataclass per action) | mypy checks each action's details | Six small classes, a union type, and a custom API schema for a list of strings and IDs | Disproportionate. Free-form `str → str` with tests per action is enough. |
| `details` as `tuple[tuple[str, str], ...]` | Deeply immutable, hashable, deep-copyable | Awkward to read and build; converted to a dict at the API anyway | `MappingProxyType` reads like a dict and teaches the stdlib's read-only view |
| `frozendict` (PEP 814) | The right type | Built in only from Python 3.15; the project supports 3.12 | Revisit when the minimum Python is 3.15 |
| `actor: User` on `create_client` / `rename_client` | The same parameter as the account methods | `Bank` would hold a `User` only for its ID; differs from `open_account` | See Reasoning §5 |
| Cursor (keyset) pagination (`?before=<id>`) | Stable while new entries arrive | More complex; the CR asks for `limit` / `offset` | The CR's wording; drift is noted under Risks |
| A bare JSON array | Matches `GET /clients` | No room for `total` later without a breaking change (CR 09 Q9) | The envelope is cheap now and costly later |

## Risks

- **Offset pages drift, in two ways.** Both are accepted for an admin view, and cursor
  pagination is the fix if they ever matter (Alternatives):
  - **A duplicate.** An entry logged between two page requests shifts every later page down by
    one, so a reader sees one entry twice.
  - **A skip.** An entry stamped early but committed late (its timestamp comes from
    `self._clock()` inside the block, before the commit) is sorted **below** entries the reader
    has already paged past, so the reader never sees it. In memory the window between the
    clock call and the commit is tiny.
- **A later CR puts personal data in `details`.** Mitigated by the docstring rule, the
  `test_audit_log_holds_no_personal_data` test, and the CR 14 / CR 15 notes above. CR 14 and CR
  15 should extend that test with parameters for their actions.
- **`MappingProxyType` can't be deep-copied or pickled,** so `copy.deepcopy(entry)` and
  `dataclasses.asdict(entry)` raise `TypeError` (`copy.copy` and `dataclasses.replace` work).
  Nothing does either today: entries are frozen and stored uncopied, like `Transaction`, and
  the API builds its schema field by field. If a future need arises, convert to a plain `dict`
  at that point.
- **Two clock calls in `open_account`.** The opening `DEPOSIT` and the `ACCOUNT_OPENED` entry
  each call the clock, so with the real clock they may differ by microseconds. That is truthful
  (the entry is written after the deposit is built), and tests use a fixed clock.
- **Many test call sites change** for the required `performed_by`. That is mechanical, and
  mypy lists every one. `add_client` absorbs most of them. The six exact repr strings change
  too, in step 2, and must stay exact (mutations B2 and D2 depend on them).
- **Fixture entries in API tests.** The `customer` / `opened_account` chain now writes audit
  entries. Tests that pin exact audit JSON arrange their own data with the `api` fixture only
  (step 6).
- **`performed_by` is trusted.** A Python caller could record any UUID. That is the same trust
  as `open_account` today. The API always passes `admin.id`, and mutation P guards the routes.
- **O(n log n) per page.** Every page sorts the whole in-memory log. Fine at this scale; a
  database adapter (not planned) would use an index on `timestamp`.

### Notes for later CRs (not acted on here)

- **CR 14:**
  - `close_account` / `close_client` take `performed_by: UUID` and call `_audit` last in their
    own block.
  - Use the "fail each write in turn" tests in both directions, including a failing audit
    write.
  - Don't repeat `CLOSING_PAYOUT` amounts in details (AC 5 here).
  - Prefer one `ACCOUNT_CLOSED` entry per account closed, plus one `CLIENT_CLOSED`, over a
    joined string of account IDs.
  - Extend `test_audit_log_holds_no_personal_data` with parameters for the new actions.
- **CR 15:** `CLIENT_ANONYMISED` via `_audit`. The audit log needs no anonymising (Q1).
  `CLIENT_CREATED`'s `user_id` will point at a deleted login; that is intended. If the owner
  rejects Q1, CR 15 must add the redact operation from the Alternatives table.
- **Any future admin-creation endpoint** is an admin action and must be audited, with a new
  `AuditAction` value (Q2's reason for skipping `create_admin` holds only while the lifespan is
  its only caller).
- **Follow-ups (no CR yet):** resolve `performed_by` to a username for admins (a users
  endpoint); filter the log by `target_id` or action; a security log of failed and forbidden
  attempts; the audit log in `str()` form for a CLI.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. Applies the CR 05 note (one more staged write, fail-each-write tests), the CR 11 note (`performed_by: UUID` on `create_client` and `rename_client`), the CR 12 note (the `_remember` pattern), the CR 10 note (query model with `extra="forbid"`) and CR 09 Q9 (an envelope, not a bare array). Q1 (no personal data; departs from the CR's "old and new name" example, for CR 15) and Q3 (a `Bank` API change) are flagged. `frozendict` availability checked: built in only from Python 3.15 ([PEP 814](https://peps.python.org/pep-0814/), [What's new in 3.15](https://docs.python.org/whatsnew/3.15.html)), and the project supports 3.12. CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must-fix) | **S1:** mutation I restated as `Bank.audit_log` using `total=len(entries)`; its test arranges 3 entries with `limit=2`. New I2 (`count` staged only), killed by the renamed `test_count_includes_committed_and_staged_entries`. **S2:** mirror mutations B2, C2 and D2, with their killing tests. Step 4 runs all six; step 2 and Risks state that the exact `audit_log=0` repr strings must stay. **S3:** Changes by file and step 7 add guide 09 §3's `create_client` example, guide 06 §8's mypy example, `api-errors.md` (`forbidden`, `validation_error`), and `architecture.md` around lines 339 and 348. The Raises sections of `create_client` / `rename_client` gain the `performed_by` `TypeError` and the clock's `ValueError` (Design, steps 3 and 4). **S4:** `test_audit_log_holds_no_personal_data` is one parametrized assertion on `repr(page)`, with a snippet; mutation N names its cases. **Nice to know:** N1, the `hash=False` comment and Reasoning §4 reworded (a proxy hashes its dict); N2, ties are "later-stored" (commit order), with tests renamed; N3, the skip form of offset drift in Risks; N4, lax `?limit=1.0` noted and kept out of the 422 list; N5, a `?limit=0` case in the 403-before-422 test; N6, a fixture note in step 6 and Risks; N7, Q1 also names the CR 05 note, and the CR 15 note says a dangling `user_id` is intended; N8, a note on future admin-creation endpoints, the CR 14 `ACCOUNT_CLOSED`-per-account suggestion, and the `entries` → `items` comment in `from_domain`. Q1 and Q3 are with the owner; the defaults are kept. Design otherwise unchanged. |
