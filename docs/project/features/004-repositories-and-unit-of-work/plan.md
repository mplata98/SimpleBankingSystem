# Plan for CR-004: Repositories and Unit of Work

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the **storage layer**, the first async code in the package
([architecture.md, sync core / async shell](../../architecture.md#sync-core-async-shell)):

- Three async **repository `Protocol`s**: `ClientRepository`, `AccountRepository` and
  `TransactionRepository` (the ledger). The ledger is **append-only**: no update or delete
  methods exist. It lists one account's transactions oldest first, optionally within a date range.
- **In-memory implementations** backed by dicts. Unknown IDs raise the new `ClientNotFoundError`
  / `AccountNotFoundError`.
- A **Unit of Work** used as `async with uow:`. Writes made inside the block are *staged*. They
  become visible to anyone else only when the block exits normally, and are discarded if it
  raises. A test proves it: an exception after staging two account updates and two transactions
  (the shape of a CR 07 transfer) leaves storage unchanged.
- The request leaves one decision to the architect: how to stop uncommitted changes leaking. This
  plan uses **copies plus a staging area** (Q2, Q4).

This CR also lands follow-ups from earlier features:

- **CR 03 follow-up 1 (atomic transfer legs):** a transfer's two `Account` mutations become safe
  because the accounts a block loads are private copies, and nothing reaches storage unless the
  whole block succeeds. CR 07 needs no "validate both legs first" workaround.
- **CR 03 follow-up 4:** the `usd()` test helper, now in three test files, moves to a shared
  `tests/helpers.py`, along with `FIXED_TIME` / `fixed_clock`. The new storage tests need it too.
- **CR 03 follow-up 5 (the `Bank(...)` comments in the guides):** done here, because this CR
  decides `Bank`'s constructor shape (Q1). Guides 07 §4, 08 §9 and 09 §5 / §7 change
  `# repositories, unit of work and clock (CR 05)` to `# unit-of-work factory and clock (CR 05)`.
- **CR 03 follow-up 2 (rebuilding `Account` for CR 16)** is deliberately **not** done here (Q13):
  copying keeps every field without calling `__init__`, so CR 04 doesn't need it.

Out of scope: `Bank` (CR 05), per-account locks (CR 06), users / idempotency / audit storage
(CR 11 to 13), SQLite (CR 16).

## Open questions

The owner has pre-approved plans; each default below is what the plan uses.

> **For the owner: approving this plan settles how CR 05's first acceptance criterion is met.**
> CR 05 says "`Bank` receives its repositories, unit of work and clock through `__init__`". Under
> Q1, `Bank` receives **a unit-of-work factory and a clock**, and reaches the repositories through
> the unit of work (`uow.accounts`). CR 05's request is not rewritten; the decision is recorded as
> a row in [architecture.md "Key design decisions"](../../architecture.md#key-design-decisions),
> and CR 05's plan will cite it. If you prefer the literal reading, say so before approving: the
> "Alternatives considered" table shows what it would cost.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | How does `Bank` get "a unit of work" when many operations run at once? CR 05 says it "receives its repositories, unit of work and clock through `__init__`". | **`Bank` receives a UoW *factory*** (`type UnitOfWorkFactory = Callable[[], UnitOfWork]`) and creates one UoW per operation: `async with self._new_uow() as uow:`. The **repositories come from the UoW** (`uow.clients`, `uow.accounts`, `uow.transactions`), not as separate `__init__` arguments. One shared UoW instance can't work, because its staging area would mix concurrent operations (Reasoning). **This is how CR 05's first AC is met** (see the note above); it is recorded as a Key design decision in `architecture.md`. |
| Q2 | How can uncommitted changes not leak? | **Copies.** Mutable entities (`Client`, `Account`) are stored as a `copy.deepcopy` and returned as a fresh `deepcopy`, so mutating a loaded object changes nothing until `update()` is called and the block commits. `Transaction` is frozen, so it is stored and returned as is. |
| Q3 | Commit automatically at the end of the block, or require an explicit `await uow.commit()`? | **Automatic on normal exit**, as the request says. Any exception, including `asyncio.CancelledError`, discards the staged changes and propagates. `__aexit__` never suppresses an exception. |
| Q4 | Inside a block, do reads see the block's own staged writes? | **Yes** (read-your-writes, like a database transaction). Each UoW holds a private staging area, and its repositories read "staged, else committed" through `collections.ChainMap`. Other blocks see committed data only. |
| Q5 | `save()` (upsert) or `add()` + `update()`? | **`add()` + `update()`.** `add` of an existing ID raises `ValueError`, and `update` of an unknown ID raises `ClientNotFoundError` / `AccountNotFoundError`. An upsert would silently create a record that a buggy caller thought already existed. The ledger has only **`append()`**. |
| Q6 | Date-range semantics for the ledger? | **Half-open `[start, end)` on `timestamp`**, each bound optional and keyword-only. Bounds must be timezone-aware `datetime`s (any zone, because aware datetimes compare as instants): a non-`datetime` raises `TypeError`, a naive one `ValueError`, and `start > end` `ValueError`. CR 08 turns its dates into these datetimes. Half-open ranges tile with no gap or overlap (January = `[Jan 1, Feb 1)`). |
| Q7 | "Time order" when two timestamps are equal (fixed test clocks, both legs of a transfer)? | **Oldest first; equal timestamps keep append order.** `sorted()` is stable. |
| Q8 | Any remove / delete? | **None on any repository.** "Removing" a client is a soft close (CR 14); financial records are never deleted (architecture). The guide 08 §8 example that shows `remove()` is updated. |
| Q9 | `list_by_client` for a client with no accounts, or an unknown client? | **Empty list.** A repository doesn't check references to other repositories; `Bank` checks that the client exists (CR 05). `list_by_account` works the same way. |
| Q10 | What is re-exported from `banking`? | **The two new exceptions only.** The in-memory classes are importable from `banking.in_memory` (its `__init__` re-exports them), and the Protocols from `banking.repositories` / `banking.unit_of_work`. The top-level package stays domain plus (later) `Bank`; only the composition root (tests, CR 09's `lifespan`) builds storage. |
| Q11 | `Client` and `Account` keep identity equality (`==` is `is`), so a loaded copy never equals the original. Switch to ID-based equality? | **No.** Two copies of one account with different balances would then compare equal, so `assert loaded == account` would hide bugs. Tests compare `id` and the fields that matter. Guide 07's `assert ... is client` examples change accordingly. |
| Q12 | Where do shared test helpers go? | `usd()`, `FIXED_TIME` and `fixed_clock()` move to **`tests/helpers.py`** (plain functions, imported as `from helpers import usd`). Shared **fixtures** (`client`, `storage`, `new_uow`) go to **`tests/conftest.py`**. pytest discourages importing `conftest.py`, and `usd()` is called inside `parametrize` lists, where fixtures aren't available. |
| Q13 | Add the `Account` / `Client` rehydration path for CR 16 now? | **No.** `deepcopy` keeps every field (including `id` and `_balance`) without calling `__init__`. The right shape for CR 16 depends on its mapping choice: SQLAlchemy can't instrument `__slots__` classes, so CR 16 will likely map separate row models back to domain objects. Recorded under "Notes for later CRs". |
| Q14 | Can a UoW instance be reused, or entered twice? | **Reusable one block at a time.** Each `async with` gets a fresh staging area. Entering an instance that is already active raises `RuntimeError` ("create one per operation"). Reading `uow.clients` etc. outside a block raises `RuntimeError`. |
| Q15 | Does the UoW detect two blocks updating the same account? | **No: last commit wins.** Preventing that lost update is the job of CR 06's per-account `asyncio.Lock`, which must enclose the **whole** `async with uow:` block, including the commit at exit. CR 16 adds database-level protection. |
| Q16 | Which runtime type guards? | Guards go **where a wrong type would corrupt storage or silently give a wrong answer**: `add` / `update` / `append` check `isinstance` (`TypeError`), and the date bounds are checked (Q6). Read IDs are not guarded, because a non-`UUID` can never match and simply gives "not found". IDs reach the repositories only through `Bank`, whose input the API validates (CR 09). |
| Q17 | Test file names under `tests/in_memory/`? | **Prefixed with the subpackage**: `test_in_memory_unit_of_work.py` etc. Without `__init__.py`, pytest and mypy treat every test file as a top-level module named after its file, so `tests/in_memory/test_unit_of_work.py` would clash with a later `tests/test_unit_of_work.py` or CR 16's `tests/sqlite/test_unit_of_work.py`. Guide 07 §1 gets the tie-breaker rule. |

## Design

**Layer:** storage (async). Domain classes are unchanged, apart from two new exceptions. Nothing
under `api/` changes. **No change to the layering**: the plan fills in what
[architecture.md "Storage"](../../architecture.md#storage-repositories-ledger-and-unit-of-work)
leaves open. It does add **one consequential decision** to architecture.md's "Key design
decisions" table: `Bank` receives a UoW factory and reaches repositories through the UoW (Q1).
That shapes every service constructor from CR 05 to CR 15, so it belongs in the architecture page,
not only in this plan.

Module dependencies (no cycles): `repositories` → domain modules; `unit_of_work` →
`repositories`; `in_memory/*` → `repositories`, `unit_of_work`, domain. Nothing in the domain
imports storage.

### `src/banking/exceptions.py` (add)

```python
class ClientNotFoundError(BankingError):
    """No client with the given ID is stored."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} not found")
        self.client_id = client_id


class AccountNotFoundError(BankingError):
    """No account with the given ID is stored."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Account {account_id} not found")
        self.account_id = account_id
```

The message holds the ID only, with no personal data. From CR 10 the API answers "not yours"
with the same 404 as "not found", so the message never says whose the account is.

### `src/banking/repositories.py` (new): the three Protocols

```python
from datetime import datetime
from typing import Protocol
from uuid import UUID

from banking.account import Account
from banking.client import Client
from banking.transaction import Transaction


class ClientRepository(Protocol):
    """Stores clients. Implementations hand out copies: change one, then call update()."""

    async def add(self, client: Client) -> None:
        """Stage a new client.

        Raises:
            TypeError: If client is not a Client.
            ValueError: If a client with this ID is already stored.
        """
        ...

    async def get(self, client_id: UUID) -> Client:
        """Return a copy of the client.

        Raises:
            ClientNotFoundError: If no client has this ID.
        """
        ...

    async def update(self, client: Client) -> None:
        """Stage the client's new state (replaces the stored one).

        Raises:
            TypeError: If client is not a Client.
            ClientNotFoundError: If no client has this ID.
        """
        ...

    async def list_all(self) -> list[Client]:
        """Return copies of all clients, in the order they were added."""
        ...


class AccountRepository(Protocol):
    """Stores accounts. Implementations hand out copies: change one, then call update()."""

    async def add(self, account: Account) -> None: ...          # TypeError, ValueError (duplicate)
    async def get(self, account_id: UUID) -> Account: ...       # AccountNotFoundError
    async def update(self, account: Account) -> None: ...       # TypeError, AccountNotFoundError
    async def list_by_client(self, client_id: UUID) -> list[Account]: ...  # added order; [] if none


class TransactionRepository(Protocol):
    """The ledger: append-only. There is deliberately no update or delete."""

    async def append(self, transaction: Transaction) -> None: ...  # TypeError, ValueError (same ID)
    async def list_by_account(
        self,
        account_id: UUID,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Transaction]: ...
    # oldest first; equal timestamps in append order; start <= timestamp < end.
    # TypeError: bound not a datetime. ValueError: naive bound, or start > end.
```

The full `Raises:` docstrings (shown for `ClientRepository`) are written for every method, as
06 §13 requires. The comments above only abbreviate them for the plan. Protocol bodies are `...`,
which coverage already excludes (`pyproject.toml`). No `@runtime_checkable`: conformance is
checked statically by mypy, and nothing needs `isinstance(x, ClientRepository)`.

### `src/banking/unit_of_work.py` (new): the UoW Protocol

```python
from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self

from banking.repositories import AccountRepository, ClientRepository, TransactionRepository


class UnitOfWork(Protocol):
    """An all-or-nothing scope: ``async with uow:`` commits on normal exit, discards on error.

    The repositories are only available inside the block. Create one per operation.
    """

    @property
    def clients(self) -> ClientRepository: ...
    @property
    def accounts(self) -> AccountRepository: ...
    @property
    def transactions(self) -> TransactionRepository: ...

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


type UnitOfWorkFactory = Callable[[], UnitOfWork]
"""Creates a fresh unit of work; Bank (CR 05) holds one and calls it per operation."""
```

- **Read-only properties in the Protocol:** `Bank` can use `uow.accounts` but can't replace it.
  A property's return type is covariant, so an implementation *may* narrow it (return
  `InMemoryAccountRepository`). This plan deliberately does **not** narrow it; see the next section.
- **`__aexit__ -> None`**, not `bool`: returning a true value would swallow the exception. With
  `None`, mypy also knows that code after the `async with` runs only if the block didn't raise.

### `src/banking/in_memory/` (new package)

| Module | Contents |
| --- | --- |
| `__init__.py` | Re-exports the five classes below; `__all__`. |
| `client_repository.py` | `InMemoryClientRepository` |
| `account_repository.py` | `InMemoryAccountRepository` |
| `transaction_repository.py` | `InMemoryTransactionRepository` |
| `unit_of_work.py` | `InMemoryStorage` (the "database") and `InMemoryUnitOfWork`, two inseparable classes in one module |

```python
# in_memory/unit_of_work.py
from banking.repositories import AccountRepository, ClientRepository, TransactionRepository


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class InMemoryStorage:
    """The committed data: what a database would hold. Lost on restart."""

    # frozen=True stops rebinding (storage.clients = {}), not mutating the dicts: like Java's
    # `private final Map<...>`, the reference is final, the map is not. apply() relies on that.
    clients: dict[UUID, Client] = field(default_factory=dict)
    accounts: dict[UUID, Account] = field(default_factory=dict)
    transactions: dict[UUID, Transaction] = field(default_factory=dict)

    def apply(self, changes: "InMemoryStorage") -> None:
        """Copy every entry of ``changes`` into this storage. Plain dict updates: cannot fail."""

    def __repr__(self) -> str: ...  # InMemoryStorage(clients=2, accounts=3, transactions=5)


class InMemoryUnitOfWork:
    """Unit of work over an InMemoryStorage: writes are staged and applied on normal exit."""

    def __init__(self, storage: InMemoryStorage) -> None:
        self._storage: Final = storage
        # set in __aenter__, cleared in __aexit__ (not Final: Final can only be set in __init__)
        self._staging: InMemoryStorage | None = None
        self._clients: InMemoryClientRepository | None = None
        self._accounts: InMemoryAccountRepository | None = None
        self._transactions: InMemoryTransactionRepository | None = None

    @property
    def clients(self) -> ClientRepository:      # Protocol type: mypy checks conformance HERE
        if self._clients is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._clients
    @property
    def accounts(self) -> AccountRepository: ...           # same shape
    @property
    def transactions(self) -> TransactionRepository: ...   # same shape

    async def __aenter__(self) -> Self: ...
    async def __aexit__(self, exc_type, exc, traceback) -> None: ...  # typed as in the Protocol
    def __repr__(self) -> str: ...  # InMemoryUnitOfWork(active=False)


# in_memory/client_repository.py (account and transaction repositories follow the same shape)
class InMemoryClientRepository:
    """ClientRepository over committed data plus this unit of work's staged changes."""

    def __init__(self, *, committed: dict[UUID, Client], staged: dict[UUID, Client]) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def add(self, client: Client) -> None: ...
    async def get(self, client_id: UUID) -> Client: ...
    async def update(self, client: Client) -> None: ...
    async def list_all(self) -> list[Client]: ...
    def __repr__(self) -> str: ...  # InMemoryClientRepository(clients=2, staged=1)
```

**Why the properties return the Protocol types (review S1).** In Java, `implements` puts the
conformance check on the class. With a `Protocol` the check happens wherever mypy sees a concrete
object used as the Protocol type, so we choose that place. Returning `InMemoryClientRepository`
would leave the only such place in `tests/conftest.py`, two hops away (UoW Protocol → property
type → repository Protocol), and the plan review showed that mypy's incremental cache misses
drift there (a false green locally, then stale errors after the fix; CI's cold cache would catch
it). With `-> ClientRepository`, each `return self._clients` is the check, in the module that
imports both sides, and a mismatch is reported at once and pointed at the implementation. Nothing
needs the narrower type: the `repr` tests build `InMemoryClientRepository(committed={}, staged={})`
directly.

**`repr=False` on the dataclass (review N4):** a hand-written `__repr__` already wins over the
generated one, but `repr=False` makes that intent visible.

**Behaviour:**

- **`InMemoryUnitOfWork.__aenter__`**: if a block is already active, raise
  `RuntimeError("InMemoryUnitOfWork is already active; create one per operation")`. Otherwise
  create a fresh, empty `InMemoryStorage` as the **staging area**, and build the three
  repositories with `committed=storage.x, staged=staging.x`. Return `self`.
- **`__aexit__`**: if `exc_type is None`, call `self._storage.apply(staging)`. In every case
  (use `try` / `finally`), drop the staging area and the repositories, so the instance is
  inactive again. Return `None`, so the exception propagates. `apply` runs three `dict.update`
  calls with **no `await` and no validation**. No other coroutine can run in between, and
  nothing in it can raise halfway, so a commit is atomic ("build first, assign last" applied to
  storage). Every check already ran in the repository methods, when the change was staged.
- **Properties** return the active repository, or raise
  `RuntimeError("Use the repositories inside 'async with uow:'")`.
- **Repositories** (all three):
  - `add` / `update` / `append` first check `isinstance` (`TypeError`, Q16). `add` / `append`
    then reject an ID already in the view (`ValueError(f"Client {client.id} already exists")`;
    `ValueError(f"Transaction {transaction.id} is already in the ledger")`). `update` requires the
    ID to be in the view (`ClientNotFoundError` / `AccountNotFoundError`). Then they store
    `copy.deepcopy(obj)` (transactions as is) with `self._view[obj.id] = ...`, which ChainMap
    writes to the staging dict.
  - `get` does `self._view[id]`, turning `KeyError` into the domain error with
    `raise ClientNotFoundError(client_id) from None`. `from None`, because the `KeyError` adds no
    information. It returns a `deepcopy`.
  - `list_all` / `list_by_client` iterate `self._view.values()` and return new lists of
    `deepcopy`s. ChainMap iterates the committed keys first, then the newly staged ones, and
    takes each value from the staging dict when present, so the order is "the order they were
    added".
  - `list_by_account` validates the bounds (Q6), filters on `account_id` and the half-open range,
    and returns `sorted(..., key=lambda t: t.timestamp)` (stable, Q7). The list is new, so callers
    can't change the ledger through it.
- **`__repr__`** on the storage, repositories and UoW shows **counts, never contents**. Client
  names are personal data and reprs end up in logs. `__str__` is not defined: these are
  infrastructure objects with no user-facing text, so `str()` falls back to `repr()`.

**How `Bank` will use it** (illustrative, CR 06, so the API is checked against its first real
caller):

```python
async def withdraw(self, account_id: UUID, money: Money, performed_by: UUID) -> Transaction:
    async with self._lock_for(account_id):           # CR 06: the lock encloses the whole block
        async with self._new_uow() as uow:           # fresh staging area for this operation
            account = await uow.accounts.get(account_id)          # a private copy
            client = await uow.clients.get(account.client_id)
            transaction = account.withdraw(
                money, client=client, performed_by=performed_by, clock=self._clock
            )                                                     # may raise: nothing staged yet
            await uow.accounts.update(account)
            await uow.transactions.append(transaction)
        # committed here, still under the lock
    return transaction
```

The composition root (CR 05 tests, CR 09 `lifespan`) builds storage once and shares it:
`storage = InMemoryStorage(); bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage), clock=utc_now)`.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | **Modified.** `ClientNotFoundError(client_id)`, `AccountNotFoundError(account_id)`. |
| `src/banking/__init__.py` | **Modified.** Re-export the two exceptions; extend `__all__` alphabetically. |
| `src/banking/repositories.py` | **New.** `ClientRepository`, `AccountRepository`, `TransactionRepository` Protocols. |
| `src/banking/unit_of_work.py` | **New.** `UnitOfWork` Protocol, `UnitOfWorkFactory` alias. |
| `src/banking/in_memory/__init__.py` | **New.** Re-exports and `__all__`. |
| `src/banking/in_memory/client_repository.py` | **New.** `InMemoryClientRepository`. |
| `src/banking/in_memory/account_repository.py` | **New.** `InMemoryAccountRepository`. |
| `src/banking/in_memory/transaction_repository.py` | **New.** `InMemoryTransactionRepository`. |
| `src/banking/in_memory/unit_of_work.py` | **New.** `InMemoryStorage`, `InMemoryUnitOfWork` (properties typed with the Protocols). |
| `tests/helpers.py` | **New.** `usd()`, `FIXED_TIME`, `fixed_clock()` (moved, not duplicated). |
| `tests/conftest.py` | **New.** Fixtures `client` (moved from `test_account.py`), `storage` (`InMemoryStorage()`), `new_uow` (typed `UnitOfWorkFactory`, returns `lambda: InMemoryUnitOfWork(storage)`). |
| `tests/test_money.py`, `tests/test_account.py`, `tests/test_transaction.py` | **Modified.** Delete the local `usd` / `FIXED_TIME` / `fixed_clock` / `client` definitions; import from `helpers` / use the conftest fixture. No test changes otherwise. |
| `tests/in_memory/test_in_memory_client_repository.py` | **New.** See Test plan. |
| `tests/in_memory/test_in_memory_account_repository.py` | **New.** |
| `tests/in_memory/test_in_memory_transaction_repository.py` | **New.** Includes the file-local `deposit_at()` arrangement helper. |
| `tests/in_memory/test_in_memory_unit_of_work.py` | **New.** |
| `tests/test_exceptions.py`, `tests/test_package.py` | **Modified.** New exceptions in the hierarchy test, message tests, exported names. |
| `docs/project/architecture.md` | **Modified.** Status line (CR 04 implemented). Package layout: `repositories.py` (three Protocols), `unit_of_work.py` (Protocol + factory alias), `in_memory/` module list. "Storage" section: the UoW factory and one UoW per operation; copies (Q2); staging with read-your-writes (Q4); commit on normal exit, discard on any exception (Q3); `add` / `update` / `append`, no deletes (Q5, Q8); half-open date range (Q6); last commit wins, locks in CR 06 (Q15). **Key design decisions table, two rows:** `\| UoW factory; repositories reached through the UoW \| One staging area per operation (concurrency-safe); every write goes through a UoW; maps onto a DB session (CR 16). \|` and `\| Copies + per-UoW staging area \| Uncommitted changes can't leak through shared objects or shared storage; read-your-writes inside a block. \|` |
| `docs/python-guide/08-async.md` | **Modified.** §5: both `withdraw` examples use the real UoW shape (`async with self._new_uow() as uow:`, `uow.accounts.get` / `update`, `uow.transactions.append`), still marked CR 06. §7: add a short "A real async context manager: the Unit of Work" part showing `InMemoryUnitOfWork.__aenter__` / `__aexit__` (linking the file), with the Java try-with-resources comparison and why `__aexit__` returns `None`. Keep or trim the `transaction_scope` example to show `@asynccontextmanager` as the shorter alternative. Add a short `ChainMap` note there: no Java stdlib equivalent (a hand-written "overlay map"); `maps[0]` is the writable layer; Python's own name lookup (locals → globals → builtins) works the same way; `del` only touches the first map. §8: the `ClientRepository` example becomes the real Protocol (no `remove`, Q8), linking `repositories.py`. §9 (line with `return Bank(...)`): comment becomes `# unit-of-work factory and clock (CR 05)`. |
| `docs/python-guide/06-pythonic-practices.md` | **Modified.** §5: after the illustrative `StatementFormatter`, one paragraph pointing to the real Protocols in `repositories.py` and the `InMemory*` classes that satisfy them without inheriting, and noting that the conformance check happens where the concrete object is used as the Protocol type (here, the UoW properties). §11: one line that `async with` is the async form (link 08 §7). |
| `docs/python-guide/07-testing.md` | **Modified.** §1 layout: add `conftest.py` contents, `helpers.py`, and `in_memory/` mirroring `src/banking/in_memory/`. Rule: test file basenames must be unique across `tests/` (no `__init__.py`, so each file is a top-level module); **tie-breaker: prefix with the subpackage** (`tests/in_memory/test_in_memory_unit_of_work.py`). One sentence: `from helpers import ...` relies on pytest's default prepend import mode; switching to `--import-mode=importlib` needs `pythonpath = ["tests"]`. §4: `usd()` now lives in `tests/helpers.py` (shared plain helpers) versus fixtures in `conftest.py`; the `Bank(...)` comment becomes `# unit-of-work factory and clock (CR 05)`. §4 and §10: `assert ... is client` becomes `assert (await bank.get_client(client.id)).id == client.id`, with one sentence explaining that repositories return copies (Q11). §5: one short example of the "local coroutine under `pytest.raises`" shape (PT012). |
| `docs/python-guide/09-fastapi.md` | **Modified.** §5 `lifespan` and §7 `api` fixture: the `Bank(...)` comments become `# unit-of-work factory and clock (CR 05)` (startup comment keeps "startup;"). |

`CLAUDE.md` needs no change: its testing bullets (fixtures in `conftest.py`, one test file per
module) still hold.

## Implementation steps

Each step: write the named tests, watch them fail, implement, run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` after steps 1, 4, 6 and 8. Read the test-writing notes below
first.

1. **Test helpers (refactor, no behaviour change).** Create `tests/helpers.py` and
   `tests/conftest.py` (only the `client` fixture for now). Remove the duplicates from the three
   test files and import `from helpers import FIXED_TIME, fixed_clock, usd`. Proof: the existing
   199 tests still pass, and mypy and ruff are clean (ruff classifies `helpers` as first-party
   because `tests` is in its `src` list). This is the one step without a new failing test, because
   it changes no behaviour.
2. **Exceptions.** Extend `test_banking_errors_derive_from_banking_error` with
   `ClientNotFoundError` and `AccountNotFoundError`. Add
   `test_client_not_found_error_message_names_client_id` and
   `test_account_not_found_error_message_names_account_id` (full message and attribute). Implement,
   re-export, and extend `test_public_names_are_importable_from_package`.
3. **Client repository + minimal UoW.** Tests in
   `tests/in_memory/test_in_memory_client_repository.py` (list below). Implement
   `ClientRepository`, the `UnitOfWork` Protocol with only `clients` (the other two properties
   come in steps 4 and 5), `UnitOfWorkFactory`, `InMemoryStorage` with `clients`,
   `InMemoryClientRepository`, and `InMemoryUnitOfWork` (enter, commit on normal exit, discard
   otherwise; `clients` property typed `-> ClientRepository`). Add the `storage` and `new_uow`
   fixtures to `conftest.py`.
4. **Account repository.** Tests in `tests/in_memory/test_in_memory_account_repository.py`. Add
   `AccountRepository`, the `accounts` property (`-> AccountRepository`) and field, and
   `InMemoryAccountRepository`.
5. **Ledger.** Tests in `tests/in_memory/test_in_memory_transaction_repository.py`. Add
   `TransactionRepository`, the `transactions` property (`-> TransactionRepository`) and field,
   and `InMemoryTransactionRepository` (append-only, ordering, date range and its guards).
6. **Unit of Work semantics.** Tests in `tests/in_memory/test_in_memory_unit_of_work.py`: the
   rollback AC test, visibility, cancellation, re-entry, outside-block access (before entering,
   after exit), reuse, concurrent isolation. Harden `InMemoryUnitOfWork` (`try` / `finally`,
   active guard, property guard).
7. **`__repr__`.** `test_storage_repr_shows_counts_not_contents`,
   `test_unit_of_work_repr_shows_whether_active`, `test_client_repository_repr_shows_counts`, and
   one each for the account and transaction repositories (built directly with
   `committed=..., staged=...`). Implement.
8. **Package.** `banking/in_memory/__init__.py` re-exports and `__all__`.
   `test_in_memory_names_are_importable_from_subpackage` goes in
   `tests/in_memory/test_in_memory_unit_of_work.py`. It checks `__all__` exactly, like
   `test_package.py`.
9. **Docs.** `architecture.md` (including both Key design decisions rows), then guide pages 08,
   06, 07 and 09 as in Changes by file. Snippets must match the real signatures. Final run:
   `pytest --cov=banking`, `ruff check .`, `ruff format --check .`, `mypy`. Before declaring
   done, also run `mypy --no-incremental` once, so a stale cache can't hide a Protocol mismatch.

**Tests per file** (all async unless noted; the `new_uow` fixture is typed `UnitOfWorkFactory`,
so the tests talk to the Protocols, and CR 16 can parametrize that fixture to run them against
SQLite too):

- `test_in_memory_client_repository.py`: `test_added_client_can_be_read_after_commit` (compare
  `id`, `name`, `status`), `test_get_unknown_client_raises_client_not_found`
  (`match=re.escape(f"Client {unknown_id} not found")`),
  `test_list_all_returns_clients_in_added_order`, `test_list_all_on_empty_storage_returns_empty_list`,
  `test_add_existing_client_raises_value_error`, `test_update_persists_rename`,
  `test_update_unknown_client_raises_client_not_found`,
  `test_changing_a_loaded_client_without_update_changes_nothing` (rename the copy, commit, re-read:
  old name), `test_changing_a_client_after_add_changes_nothing` (the original object is renamed
  after `add`: the stored copy keeps the old name),
  `test_changing_a_client_after_update_changes_nothing` (load, rename to "Ann Jones", `update`,
  then rename the same object to "Ann Brown" before the block exits; a fresh block reads
  "Ann Jones"), `test_get_returns_a_new_copy_each_time` (`is not`),
  `test_add_non_client_raises_type_error` / `test_update_non_client_raises_type_error`
  (parametrized `None`, `"Ann Smith"`, `uuid4()`).
- `test_in_memory_account_repository.py`: `test_added_account_can_be_read_after_commit` (`id`,
  `client_id`, `currency`, `balance`, `status`), `test_get_unknown_account_raises_account_not_found`,
  `test_list_by_client_returns_only_that_clients_accounts` (two clients; one has two USD accounts
  and one EUR account: several in the same currency),
  `test_list_by_client_without_accounts_returns_empty_list`, `test_add_existing_account_raises_value_error`,
  `test_update_persists_new_balance`, `test_update_unknown_account_raises_account_not_found`,
  `test_changing_a_loaded_account_without_update_changes_nothing` (deposit on the copy, no
  `update`: stored balance unchanged),
  `test_changing_an_account_after_add_changes_nothing` (open with 100.00, `add`, deposit 30.00 on
  the same object before the block exits; a fresh block reads 100.00),
  `test_changing_an_account_after_update_changes_nothing` (load, deposit 30.00, `update`, deposit
  another 30.00 on the same object; a fresh block reads 130.00),
  `test_add_non_account_raises_type_error`, `test_update_non_account_raises_type_error`.
- `test_in_memory_transaction_repository.py` (entries built with `deposit_at()`, see the notes):
  `test_list_by_account_returns_only_that_accounts_transactions`,
  `test_list_by_account_returns_oldest_first` (appended newest first),
  `test_equal_timestamps_keep_append_order` (all at `FIXED_TIME`),
  `test_list_by_account_filters_by_half_open_range` (parametrized over `(start, end, expected
  ids)`: start only, end only, both; a transaction exactly at `start` is included, exactly at
  `end` excluded; ids `start-only`, `end-only`, `both`),
  `test_list_by_account_with_naive_bound_raises_value_error` (parametrized `start` / `end`),
  `test_list_by_account_with_non_datetime_bound_raises_type_error`,
  `test_list_by_account_with_start_after_end_raises_value_error`,
  `test_bounds_in_other_time_zones_compare_as_instants` (an `end` of `+01:00` excludes a UTC
  transaction at the same instant), `test_append_same_transaction_twice_raises_value_error`,
  `test_append_non_transaction_raises_type_error`,
  `test_ledger_has_no_update_or_delete` (sync; parametrized over `"update"`, `"delete"`,
  `"remove"`: `assert not hasattr(InMemoryTransactionRepository, name)`),
  `test_changing_returned_list_does_not_change_ledger`.
- `test_in_memory_unit_of_work.py`:
  - **AC rollback test** `test_exception_after_staging_two_updates_and_two_transactions_changes_nothing`:
    commit a client and two USD accounts with 100.00 each (block 1). Define a local coroutine
    `transfer_then_crash()` whose block loads both, withdraws 30.00 from one and deposits 30.00
    into the other, `update`s both, `append`s both transactions, then
    `raise SimulatedCrashError` (a test-local `Exception` subclass). Act:
    `with pytest.raises(SimulatedCrashError): await transfer_then_crash()`. In block 3: both
    balances are still 100.00 and both ledgers hold only their opening deposits.
  - `test_staged_changes_are_invisible_to_other_units_of_work_until_exit` (a second `new_uow()`
    block, opened inside the first after staging, reads the old balance; after exit the new one).
  - `test_reads_inside_block_see_own_staged_changes`.
  - `test_cancellation_inside_block_discards_staged_changes` (local coroutine that stages a
    client, then `raise asyncio.CancelledError`; awaited under
    `pytest.raises(asyncio.CancelledError)`).
  - `test_entering_an_active_unit_of_work_raises_runtime_error` (open the block outside;
    `pytest.raises` wraps only the inner `async with uow:` line's entry via a one-statement
    `await uow.__aenter__()`, or a local coroutine, whichever reads more clearly).
  - `test_repositories_before_entering_raise_runtime_error` (sync, parametrized over
    `"clients"`, `"accounts"`, `"transactions"`, using `getattr`).
  - `test_repositories_after_exit_raise_runtime_error` (async, same parametrization).
  - `test_unit_of_work_can_be_reused_after_rollback` (a local coroutine stages a client and
    raises; the next block on the same instance doesn't see it).
  - `test_concurrent_units_of_work_keep_their_changes_apart`: two coroutines, each in its own UoW,
    deposit into different accounts with an `await asyncio.sleep(0)` between staging and exit to
    force interleaving. The second also raises. Run them with
    `asyncio.gather(..., return_exceptions=True)`. The first account's deposit is committed, the
    second's is not. This proves the staging area is per UoW, not shared.

**Test-writing notes for the developer (lessons from CR 01 to 03 reviews, plus this plan's review):**

- **`pytest.raises` holds one simple statement (ruff `PT012`, enabled in this repo).** A
  `with pytest.raises(...)` whose body is an `async with` with several statements fails
  `ruff check`. Two shapes pass (both verified with ruff, mypy and pytest in the plan review):

  ```python
  # A single call that raises: open the block outside, keep pytest.raises to one statement.
  async with new_uow() as uow:
      with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
          await uow.clients.get(unknown_id)

  # The block itself is the subject (rollback, cancellation, reuse): name it as a local coroutine.
  async def transfer_then_crash() -> None:
      async with new_uow() as uow:
          ...                                  # load both, withdraw/deposit, 2x update, 2x append
          raise SimulatedCrashError

  with pytest.raises(SimulatedCrashError):
      await transfer_then_crash()
  ```

  Prefer the local coroutine to `# noqa: PT012`: it needs no suppression and matches the
  concurrency test. PT012 exists because, with several statements inside `pytest.raises`, a test
  can pass even if the exception came from the wrong line
  ([ruff PT012](https://docs.astral.sh/ruff/rules/pytest-raises-with-multiple-statements/)).
- **Ledger tests build `Transaction`s directly, with explicit timestamps.** With `fixed_clock`
  every transaction gets the same `FIXED_TIME`, so "appended newest first" and "exactly at
  `start` / `end`" can't be arranged through `Account`. Use a file-local arrangement helper in
  `test_in_memory_transaction_repository.py` (no logic, one constructor call):

  ```python
  CLIENT_ID: Final = UUID(int=1)


  def deposit_at(account_id: UUID, timestamp: datetime) -> Transaction:
      """A 10.00 USD DEPOSIT on ``account_id`` at ``timestamp``."""
      return Transaction(
          account_id=account_id,
          client_id=CLIENT_ID,
          client_name="Ann Smith",
          type=TransactionType.DEPOSIT,
          amount=usd("10.00"),
          timestamp=timestamp,
          balance_after=usd("10.00"),
          performed_by=SYSTEM_USER_ID,
      )
  ```

  Timestamps are `FIXED_TIME + timedelta(hours=n)`, readable in the test. This is honest
  arrangement: the ledger doesn't check that `balance_after` adds up (that is `Account`'s job).
  It stays file-local because only this file needs it; move it to `helpers.py` if a later CR does.
- **mypy strict checks `tests/`.** Wrong-type tests annotate the value `value: object` and use a
  **narrow** ignore with a reason: `await uow.clients.add(value)  # type: ignore[arg-type]  # runtime guard`.
  `warn_unused_ignores` fails on a wrong or stale code. If mypy reports a different code, use
  that one.
- **mypy's incremental cache can hide Protocol drift.** If a Protocol error appears or
  disappears unexpectedly, rerun with `mypy --no-incremental` (or delete `.mypy_cache`) before
  chasing it.
- **`match=` is a regex:** always `re.escape(...)` literal text, and make it specific (the full
  message with the ID).
- **Arrange through the public API**: commit setup data in its own `async with new_uow() as uow:`
  block, and assert by reading in a fresh block. Don't poke `storage.clients[...]` in behaviour
  tests; the `storage` fixture is for the `repr` test only.
- **Compare entities by fields, not `==`** (Q11): `assert loaded.id == account.id` and
  `assert loaded.balance == usd("100.00")`.
- **No logic in tests:** the local coroutines (rollback, cancellation, reuse, concurrency),
  `deposit_at()` and `SimulatedCrashError` are arrangement. Loops and `if`s stay out. Assert with
  `isinstance(results[1], SimulatedCrashError)`.
- **`asyncio.sleep(0)` is a yield point, not a delay**, so it doesn't break 08 §9's "no real
  sleeps" rule. Say so in a comment.
- **Test basenames must be unique across `tests/`** (Q17): files under `tests/in_memory/` are
  prefixed `test_in_memory_...`.
- Use literals from the request in assertions (`"100.00"`), and the fixed clock (`fixed_clock`)
  for every operation that goes through `Account`, so timestamps are deterministic.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| Async `Protocol`s `ClientRepository`, `AccountRepository`, `TransactionRepository` | Structural, checked by mypy (strict, run in CI): each `InMemoryUnitOfWork` property is typed with its Protocol, so `return self._clients` fails type-checking if an `InMemory*Repository` drifts from its Protocol; the `new_uow` fixture is typed `UnitOfWorkFactory`, so `InMemoryUnitOfWork` itself is checked against `UnitOfWork`. Every test in `tests/in_memory/` calls them through the Protocol types with `await`. |
| In-memory implementations backed by dicts; unknown IDs raise `ClientNotFoundError` / `AccountNotFoundError` | `test_added_client_can_be_read_after_commit`, `test_get_unknown_client_raises_client_not_found`, `test_update_unknown_client_raises_client_not_found`, `test_added_account_can_be_read_after_commit`, `test_get_unknown_account_raises_account_not_found`, `test_update_unknown_account_raises_account_not_found`; messages: `test_client_not_found_error_message_names_client_id`, `test_account_not_found_error_message_names_account_id` (`tests/test_exceptions.py`) |
| `AccountRepository` can list accounts by client | `test_list_by_client_returns_only_that_clients_accounts`, `test_list_by_client_without_accounts_returns_empty_list` |
| `TransactionRepository` is append-only | `test_ledger_has_no_update_or_delete`, `test_append_same_transaction_twice_raises_value_error`, `test_changing_returned_list_does_not_change_ledger` (entries themselves are frozen: CR 03's `test_transaction_is_frozen`) |
| ... lists an account's transactions in time order | `test_list_by_account_returns_only_that_accounts_transactions`, `test_list_by_account_returns_oldest_first`, `test_equal_timestamps_keep_append_order` |
| ... optionally filtered by a date range | `test_list_by_account_filters_by_half_open_range`, `test_bounds_in_other_time_zones_compare_as_instants`, `test_list_by_account_with_naive_bound_raises_value_error`, `test_list_by_account_with_non_datetime_bound_raises_type_error`, `test_list_by_account_with_start_after_end_raises_value_error` |
| `async with uow:`; changes visible to others only after normal exit | `test_staged_changes_are_invisible_to_other_units_of_work_until_exit`, `test_added_client_can_be_read_after_commit`, `test_concurrent_units_of_work_keep_their_changes_apart` |
| If the block raises, nothing is applied | `test_cancellation_inside_block_discards_staged_changes`, `test_unit_of_work_can_be_reused_after_rollback`, `test_concurrent_units_of_work_keep_their_changes_apart` |
| Rollback test: exception after two account updates and two transactions leaves storage unchanged | `test_exception_after_staging_two_updates_and_two_transactions_changes_nothing` |
| (Notes) Uncommitted changes can't leak: copies on every read and write path | `get`: `test_changing_a_loaded_client_without_update_changes_nothing`, `test_changing_a_loaded_account_without_update_changes_nothing`, `test_get_returns_a_new_copy_each_time`; `add`: `test_changing_a_client_after_add_changes_nothing`, `test_changing_an_account_after_add_changes_nothing`; `update`: `test_changing_a_client_after_update_changes_nothing`, `test_changing_an_account_after_update_changes_nothing` |
| (Q4, Q14, Q16) Read-your-writes, lifecycle guards, type guards | `test_reads_inside_block_see_own_staged_changes`, `test_entering_an_active_unit_of_work_raises_runtime_error`, `test_repositories_before_entering_raise_runtime_error`, `test_repositories_after_exit_raise_runtime_error`, the `..._non_client_` / `..._non_account_` / `..._non_transaction_raises_type_error` tests |
| `__repr__` (CLAUDE.md) | the five `..._repr_...` tests (step 7) |
| Public names | `test_public_names_are_importable_from_package`, `test_in_memory_names_are_importable_from_subpackage` |

## Standards that apply

- [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  structural typing; the in-memory classes don't inherit from the Protocols.
- [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  the UoW factory is a plain callable (`lambda`), not a `UnitOfWorkFactory` class.
- [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): domain errors
  for "not found", built-ins (`TypeError`, `ValueError`, `RuntimeError`) for programming errors,
  `raise ... from None` when translating a `KeyError`.
- [06 §10 Traps](../../../python-guide/06-pythonic-practices.md#10-common-traps): don't hand out
  internal mutable state (copies, new lists); aware datetimes.
- [06 §11 Context managers](../../../python-guide/06-pythonic-practices.md#11-resources-and-context-managers)
  and [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators):
  `__aenter__` / `__aexit__`.
- [08 §4](../../../python-guide/08-async.md#4-timeouts-and-cancellation): cancellation must not be
  swallowed, and it also discards staged changes.
- [08 §8](../../../python-guide/08-async.md#8-designing-with-async-where-it-goes): async methods
  that don't await are fine because they implement an async interface.
- [08 §9](../../../python-guide/08-async.md#9-testing-async-code) and
  [07 §4 / §10](../../../python-guide/07-testing.md#4-fixtures): auto-mode async tests, shared
  fixtures in `conftest.py`, no real sleeps.
- [07 §5](../../../python-guide/07-testing.md): `pytest.raises` around one statement (ruff `PT012`).

## Reasoning: why this approach

**Protocols, not abstract base classes.** In Java you'd write `interface ClientRepository` and
`class InMemoryClientRepository implements ClientRepository`. Python's `Protocol` is
*structural*: any class with matching method signatures conforms, with no `implements` and no
inheritance, and mypy checks it where the object is used as the Protocol type. That keeps
`InMemory*` and CR 16's SQL classes free of a shared base. The guide's rule "no interface with
one implementation" doesn't apply: the architecture already commits to a second implementation
(CR 16), and the Protocol is what lets `Bank` stay unchanged when it lands.

**Choosing where the Protocol check happens (review S1).** Because there is no `implements`,
*we* choose where mypy compares a class with its Protocol: any place a concrete object flows into
a Protocol-typed slot. Typing the `InMemoryUnitOfWork` properties with the Protocols makes the
UoW module that place, right next to the implementations. The alternative (narrow return types,
the check left to `tests/conftest.py`) was shown in the plan review to give false greens under
mypy's incremental cache. Narrowing would buy nothing, since no caller needs the concrete type.

**The UoW owns the repositories (the "Cosmic Python" shape).** Code reaches storage only as
`uow.accounts`, inside an `async with` block. That makes it impossible to write outside a unit of
work, which is what makes "all or nothing" hold for every `Bank` method, not only those that
remember. It is also exactly how CR 16 will work: a SQLAlchemy `AsyncSession` is opened in
`__aenter__`, the repositories wrap it, and `__aexit__` commits or rolls back. Java readers: this
is Spring's `@Transactional` made explicit. The `async with` block *is* the transaction boundary,
and `__aexit__` plays the role of try-with-resources' `close()`, but it also learns whether the
block failed, through its `exc_type` argument.

**One UoW per operation, through a factory (Q1).** A UoW's staging area belongs to one
operation. With a single shared instance, two concurrent requests (two tasks on one event loop)
would stage into the same buffer, and one request's exception would discard the other's work.
So `Bank` holds a `Callable[[], UnitOfWork]` and calls it per operation. In Python a factory is
just a function or `lambda`, not a `FactoryBean` class (06 §4). The re-entry guard (Q14) turns
the "shared instance" mistake into an immediate `RuntimeError` instead of a rare data bug. A
second payoff shows up in CR 07: a test can hand `Bank` a small hand-written failing UoW through
the same factory (a fake, not a mock).

**Why the CR 05 decision is made here, and recorded in the architecture (review S2).** The UoW's
shape and `Bank`'s constructor are two sides of one decision: once the UoW owns the repositories
and is created per operation, `Bank` can't usefully receive repositories separately. Deciding it
in CR 05 would mean designing the UoW Protocol here without knowing its caller. Because the
decision changes how an owner-written AC is met, and every service CR inherits it, it is (a)
flagged to the owner at the top of "Open questions", (b) recorded as a row in architecture.md's
Key design decisions, and (c) applied to the guide comments now, so no page tells a reader the
old shape. CR 05's request text stays as written.

**Copies, staging and ChainMap (Q2, Q4).** The request asks that uncommitted changes can't
leak. Two mechanisms close the two ways they could:

1. *Leaking through shared objects.* If `get()` returned the stored `Account` itself, a
   `withdraw()` on it would change storage immediately, before any commit, even if the block
   later raised. So reads return `deepcopy`s and writes store `deepcopy`s. Storage and callers
   never share a mutable object. `Transaction` is frozen, so it needs no copy. `deepcopy` rather
   than `copy.copy`: today every attribute of `Client` and `Account` is immutable, so a shallow
   copy would do, but a deep copy stays correct if a later CR adds a mutable attribute, and the
   cost is irrelevant in memory. Copying works on these `__slots__` classes, and keeps the `Final`
   `id`, because it bypasses `__init__` (verified in CR 03's plan review and again in this one).
   Each write path (`add`, `update`) and the read path (`get`, lists) has its own copy call, so
   each gets its own test (review S3).
2. *Leaking through storage.* Staged writes go to a per-UoW staging dict, which no other UoW
   reads. `collections.ChainMap(staged, committed)` does the bookkeeping: lookups try `staged`
   first, then `committed`, and **writes always go to the first map**. Overlay lookup comes for
   free (read-your-writes, Q4), and the repository code stays plain dict code. The staging area
   is simply a second, empty `InMemoryStorage`, so commit is `storage.apply(staging)`. New stores
   (users, idempotency and audit in CR 11 to 13) only add a field and a line in `apply`.
   One ChainMap limit worth knowing: `del view[key]` deletes only from the first map, and raises
   `KeyError` if the key lives only in a later one. That suits this CR (no deletes, Q8), but a
   store that must delete committed entries (CR 12) needs a tombstone or a delete list.

**The commit can't fail halfway.** Every check (types, duplicates, existence) runs when a change
is staged. The commit is then three `dict.update` calls with no `await`. asyncio only switches
tasks at an `await` (08 §1), so no other coroutine can observe a half-applied commit, and a
`dict.update` with ready-made values has nothing that can raise. This is CR 03's "build first,
assign last" rule, applied to storage. For SQLite the database provides the same guarantee.

**Auto-commit on normal exit (Q3).** The request asks for it, and it reads naturally:
`async with uow:` means "this block is one transaction". The usual argument for an explicit
`commit()` (in the book *Architecture Patterns with Python*) is that forgetting it is safe, since
nothing is saved. Here the opposite failure mode (forgetting `update()`) is covered by tests in
CR 05 to 07 that re-read state from a fresh UoW. `BaseException` subclasses such as
`CancelledError` also discard the staged changes, because `__aexit__` commits only when
`exc_type is None`.

**`add` / `update` / `append`, no deletes (Q5, Q8).** Separate methods make the caller's intent
visible and let the repository catch two classic bugs: adding the same object twice, and updating
something that was never stored. The ledger has only `append` because the architecture makes it
append-only, and the cleanest way to forbid an operation is to not have it. The Protocol has no
`update`, so mypy rejects `uow.transactions.update(...)` before any test runs. The runtime
`hasattr` test documents the rule for readers.

**Half-open date ranges with aware bounds (Q6).** `[start, end)` is the convention for time
intervals: consecutive periods never overlap or leave a gap, and "January" is simply
`[2026-01-01, 2026-02-01)`. Python compares two *aware* datetimes as instants even when their
zones differ. A naive datetime can't be compared with an aware one at all: it raises `TypeError`,
but only when there is a transaction to compare with, so an empty ledger would silently accept
it (confirmed in the plan review). The guard makes the error consistent. The awareness test is
`dt.utcoffset() is None`, the definition in the `datetime` docs, which also covers a `tzinfo`
that returns `None`.

**Runtime guards where they protect something (Q16).** An `add("Ann")` from an untyped caller
would put a `str` into the store, and the failure would surface much later as an
`AttributeError` far from its cause. That is why writes check types. A wrong-type ID on a read
can't match anything, so it fails safely as "not found". Guarding it would add code without
preventing any damage.

**Reprs show counts, not contents.** A repository's `repr` might end up in a log or a traceback.
Dumping every stored client would leak names (personal data, the same rule as CR 02's
`InvalidClientNameError`) and would be unreadable with real data volumes.

**Test infrastructure.** Shared fixtures go in `conftest.py`, which is pytest's mechanism for
them. `usd()` is not a fixture: it is called at collection time inside `parametrize` lists, so it
must be a plain function, and pytest discourages importing `conftest.py`. `tests/helpers.py`
imported as `helpers` works without packages. pytest's default prepend import mode puts `tests/`
on `sys.path` when it loads `tests/conftest.py`, and mypy adds the directories of the files it
checks to its search path (see the [mypy docs on how imports are found](https://mypy.readthedocs.io/en/stable/running_mypy.html)).
The same "each file is a top-level module" mechanism is why test basenames must be unique, and
why the in-memory test files carry a `test_in_memory_` prefix (Q17): CR 16's second backend would
otherwise produce a second `test_unit_of_work.py`. The ledger tests build `Transaction`s directly
(review S4) because the order and range tests are about timestamps, which a single fixed clock
can't vary; going through `Account` with several clocks would be more arrangement for no extra
coverage.

**Error tests and PT012 (review M1).** A test that needs an exception to escape a whole
`async with` block names that block as a local coroutine and awaits it under `pytest.raises`.
This keeps `pytest.raises` to one statement, so the test can only pass if the exception came out
of that call, which is ruff `PT012`'s point, and it needs no `noqa`.

**Proportionality.** No locks (CR 06), no `Bank` (CR 05), no rehydration (Q13), no explicit
`rollback()` method, no version columns. The Protocols have only the methods that CR 05 to 08
need, as checked against their requests: `create_client` → `add`, `get_client` → `get`,
`list_clients` → `list_all`, `rename_client` → `get` + `update`, `open_account` → `add` +
`append`, `list_accounts` → `list_by_client`, `statement` → `list_by_account(start, end)`, and
the balances report → `list_all` + `list_by_client`.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Repositories injected into `Bank` separately; the UoW only collects writes (`uow.save_account(a)`) | Matches CR 05's wording literally | Writes can bypass the UoW; the UoW duplicates every write method; no read-your-writes; doesn't match how a DB session works (CR 16) | UoW owns the repositories (Q1) |
| One shared UoW instance in `Bank` (`async with self._uow:`) | Simplest call site | Concurrent operations share one staging area; one failure discards another's work | Factory, one UoW per operation |
| Shared UoW whose per-block state lives in a `contextvars.ContextVar` | Keeps `async with self._uow:` | Hidden, task-local magic; hard to explain and debug | Too clever for a study project |
| `uow.begin()` returning an `@asynccontextmanager` | Concurrency-safe with one shared object | Hides `__aenter__` / `__aexit__`, which are a learning goal | Kept as the guide's "shorter alternative" mention |
| Write directly and keep an undo log; restore on error | No staging layer | Other tasks can see writes before commit, and a phantom if it then rolls back; breaks the AC | Staging |
| Repositories return the stored objects (no copies) and the UoW snapshots them | No copying cost | A mutation is visible to every reader at once; the rollback has to restore objects others may hold | Copies (Q2) |
| `copy.copy` instead of `copy.deepcopy` | Faster; enough today | Silently wrong if a mutable attribute is ever added | `deepcopy` |
| Per-entity "staged" wrapper classes instead of `ChainMap` | Explicit | Three more classes doing hand-written overlay logic | `ChainMap` does it, and teaches the stdlib |
| UoW properties return the concrete `InMemory*Repository` types (covariant narrowing) | Concrete type available to callers | Only conformance check left in `conftest.py`, missed by mypy's incremental cache (review S1); no caller needs it | Properties return the Protocol types |
| Explicit `await uow.commit()` | Forgetting it is safe | The request asks for commit on exit; more ceremony in every `Bank` method | Q3 |
| `save()` upsert | One method; familiar from JPA | Hides "updated something never stored" bugs | `add` + `update` (Q5) |
| `delete()` on clients (requirements: "removed") | Literal reading | Financial history must stay; the architecture chose soft close | No deletes (Q8) |
| Closed date range `[start, end]` | Matches how people say "to the 31st" | Gaps or double counting at boundaries with datetimes | Half-open (Q6) |
| Ledger stored per account (`dict[UUID, list[Transaction]]`) | O(1) per-account listing | Duplicate-ID check needs a second index; more code | One `dict` by transaction ID, filtered (fine in memory) |
| ID-based `__eq__` on `Client` / `Account` now | `loaded == original` works | Equal objects with different balances hide test bugs; changes CR 02/03 semantics | Q11 |
| `@runtime_checkable` Protocols | `isinstance` checks possible | Checks only method *names*, not signatures; nothing needs it | Static checking by mypy |
| Re-export storage classes from `banking` | One import | Mixes infrastructure into the domain's public API | `banking.in_memory` (Q10) |
| `usd()` as a fixture, or imported from `conftest` | No new module | Fixtures don't work in `parametrize`; importing `conftest` is discouraged by pytest | `tests/helpers.py` (Q12) |
| Ledger tests through `Account` with several clocks | Uses only the domain API | More arrangement; the tests are about timestamps, not balances | File-local `deposit_at()` (review S4) |
| `# noqa: PT012` on multi-statement `pytest.raises` blocks | Shortest diff | A suppression per test; weaker guarantee about which line raised | Local coroutine (review M1) |
| Unprefixed test names under `tests/in_memory/` (`test_unit_of_work.py`) | Mirrors the source basename exactly | Clashes with a future `tests/test_unit_of_work.py` or CR 16's backend tests | `test_in_memory_` prefix (Q17) |
| Add `Account` / `Client` rehydration now (CR 03 follow-up 2) | Ready for CR 16 | Unused here; the shape depends on CR 16's mapping | Deferred (Q13) |

## Risks

- **Lost update between two UoWs** (Q15): last commit wins. Until CR 06 adds locks, nothing
  prevents it. CR 06's lock must wrap the *whole* `async with uow:` block. If it is released
  before the commit, the next waiter reads stale data. Noted for CR 06 below.
- **A repository reference kept after the block** (`repo = uow.accounts`, then used after
  exit) writes into a discarded staging dict, silently. The property guard catches only
  `uow.accounts` itself. Accepted: `Bank` always goes through `uow.`, and code review can spot a
  stored reference. A cheap mitigation exists (see the CR 16 note) if it ever bites.
- **Differences from SQLAlchemy semantics** (CR 16): a session's identity map returns the *same*
  object for two `get`s in one session, while this design returns two copies. `Bank` code that
  loads each object once per operation and calls `update()` explicitly works with both. CR 16's
  shared tests will expose any reliance on either behaviour.
- **Test import mechanics** (Q12): `from helpers import ...` relies on pytest's default prepend
  import mode and on mypy finding `tests/helpers.py` (both confirmed in the plan review). If
  either fails, or the project switches to `--import-mode=importlib`, the fix is
  `pythonpath = ["tests"]` under `[tool.pytest.ini_options]` and `mypy_path = "tests"` under
  `[tool.mypy]`. Step 1 proves it before any new test depends on it.
- **mypy's incremental cache** can show a false green or stale errors for Protocol drift.
  Mitigated by typing the UoW properties with the Protocols (S1), the `--no-incremental` run in
  step 9, and CI's cold cache.
- **Duplicate test basenames** would break collection (no `__init__.py`). Mitigation: the
  `test_in_memory_` prefix (Q17) and the tie-breaker rule in guide 07 §1.
- **Changing three existing test files** in step 1. Mitigation: a pure move, proven by the
  unchanged count of 199 passing tests before anything else.

### Notes for later CRs (not acted on here)

- **CR 05:** `Bank.__init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now)`; this
  is how its first AC is met (Q1, architecture.md Key design decisions). Read methods also open a
  UoW (a read-only block commits nothing). Tests compare entities by `id`, because they are
  copies (Q11). `open_account` stages `accounts.add(account)` and, when there is an opening
  deposit, `transactions.append(opening)` in one block.
- **CR 06:** the per-account lock encloses the whole UoW block, including its exit (Q15).
- **CR 07:** load both accounts and both clients in one block. If the second leg raises, the
  first leg's debited *copy* is never staged, so CR 03 follow-up 1 is solved without extra code.
  CR 07's AC "force a failure during the second write" can't simply reuse this CR's rollback
  test, because the failure must happen *inside* `Bank.transfer`. Use the factory: pass a small
  hand-written fake, e.g. a UoW whose account repository raises on the second `update`, as
  `Bank(new_uow=lambda: FailingUnitOfWork(storage))`. A fake, not `monkeypatch` or a mock
  (07 §7).
- **CR 08:** turn the statement's dates into a half-open UTC `[start, end)` before calling
  `list_by_account`. The balances report uses `list_all` + `list_by_client`.
- **CR 11 to 13:** a new store = a Protocol in `repositories.py`, a property on `UnitOfWork`, a
  field in `InMemoryStorage` (and a line in `apply`), and an in-memory class.
- **CR 12:** idempotency keys expire, so that store, unlike the ledger, needs a delete.
  `ChainMap` can't express "delete a committed entry" (`del` only touches the staging map, and
  raises `KeyError` for a committed-only key). Stage deletions as a tombstone or a per-UoW
  delete set that `apply` processes.
- **CR 15:** the request asks the architect whether historic `client_name` snapshots are also
  anonymised. The ledger Protocol deliberately has no update, so rewriting snapshots would be an
  explicit architecture change. Keeping them, or storing names outside the ledger, should be
  weighed there.
- **CR 16:** a `SqlUnitOfWork` opens an `AsyncSession` in `__aenter__` and commits or rolls back
  in `__aexit__`. Parametrize the `new_uow` fixture so the in-memory behaviour tests run against
  both backends (they may then move to a backend-neutral folder; keep basenames unique). Add the
  rehydration path (Q13) and normalise timestamps read back with `.astimezone(UTC)` (CR 03's risk
  note). Consider closing the "kept repository reference" risk: each repository takes a
  `check_active: Callable[[], None]` from its UoW and calls it first in every method, mirroring
  a closed `AsyncSession`, which raises on use.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, including CR 03 follow-ups 1 (atomic transfer legs, via copies and staging) and 4 (`usd()` into `tests/helpers.py`); follow-up 2 (rehydration) deferred to CR 16 with reasons. |
| 2 | [reviews/plan-review-1.md](reviews/plan-review-1.md) | **M1:** test-writing note with the two PT012-safe shapes; rollback, cancellation and reuse tests use a local coroutine under `pytest.raises`. **S1:** `InMemoryUnitOfWork` properties return the Protocol types; reasoning, alternative and risk added; `mypy --no-incremental` in step 9. **S2:** owner callout that approving settles CR 05's first AC; Key design decisions row for the UoW factory in `architecture.md`; `Bank(...)` comments in guides 07 §4, 08 §9, 09 §5 / §7 fixed in this CR (CR 03 follow-up 5). **S3:** `test_changing_a_client_after_update_changes_nothing`, `test_changing_an_account_after_add_changes_nothing`, `test_changing_an_account_after_update_changes_nothing`. **S4:** file-local `deposit_at()` helper with explicit timestamps for ledger tests. **Nice to know:** N1 split outside-block test into before-entering / after-exit; N2 `test_in_memory_` file prefix (Q17) and guide 07 §1 tie-breaker; N3 corrected CR 07 note (injected fake UoW); N4 `repr=False` and a `frozen` comment on `InMemoryStorage`; N5 ChainMap notes in guide 08 §7 and the CR 12 delete note; N6 `check_active` idea noted for CR 16; N7 import-mode sentence in guide 07 §1. |
