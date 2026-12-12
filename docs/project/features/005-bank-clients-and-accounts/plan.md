# Plan for CR-005: Bank service for clients and accounts

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the first version of **`Bank`**, the async service that callers use (tests now, the
FastAPI routes from CR 09). It sits between callers and storage
([architecture.md, sync core / async shell](../../architecture.md#sync-core-async-shell)): it
opens a unit of work, loads domain objects through the repositories, calls the synchronous domain
methods, and stages the results.

Operations in this CR:

- **Clients:** `create_client(name)`, `get_client(client_id)`, `list_clients()`,
  `rename_client(client_id, new_name)`. A rename changes only the stored `Client`; ledger entries
  written earlier keep the old `client_name` snapshot (the ledger is append-only, CR 04).
- **Accounts:** `open_account(client_id, currency, initial_balance)`, `get_account(account_id)`,
  `list_accounts(client_id)`. Opening with a positive balance writes the account **and** its
  opening `DEPOSIT` in **one** unit of work. A client may have several accounts, including
  several in one currency (`Account` already allows this; the test proves `Bank` doesn't block it).
- **Dependency injection:** `Bank` gets everything it needs through `__init__`. CR 04 already
  decided the shape: a **unit-of-work factory plus a clock**, with the repositories reached
  through the unit of work (see Q1).

Earlier notes that this plan picks up:

- **CR 04, follow-ups 6 and 7:** constructor `Bank(*, new_uow, clock=utc_now)`; read methods also
  open a UoW; tests compare entities by `id` (repositories return copies); `open_account` stages
  `accounts.add` and the opening `transactions.append` in one block.
- **CR 03, follow-up 3:** `open_account` passes `SYSTEM_USER_ID` as `performed_by` until CR 11.
- **CR 04, follow-up 4 (first half):** pin "a duplicate `add` inside one block raises" with a
  repository test. **Follow-up 3:** unpack `Account.open` in the `account` fixture instead of
  indexing `[0]`, since this CR edits `tests/conftest.py` and guide 07 §4 anyway.

The app stays in-memory: the owner dropped CR 16 (SQLite persistence) from version 1.0.0 on
2026-12-13, so nothing here plans for a database. Where a design choice is justified by how a
database would behave, the plan says "a future database adapter (not planned)".

Out of scope: deposits and withdrawals and the per-account locks (CR 06), transfers (CR 07),
statements and reading the ledger through `Bank` (CR 08), the API (CR 09), `performed_by` from a
logged-in user (CR 11), closing (CR 14).

## Open questions

The owner has pre-approved plans; each default below is what the plan uses.

> **For the owner: the first acceptance criterion is met through a decision you approved in
> CR 04.** The request says "`Bank` receives its repositories, unit of work and clock through
> `__init__`". Following CR 04 (Q1, and the "UoW factory; repositories reached through the UoW"
> row in [architecture.md, Key design decisions](../../architecture.md#key-design-decisions)),
> `Bank` receives **a unit-of-work factory and a clock**, and every repository arrives through the
> unit of work it creates (`uow.clients`). Everything is still injected through `__init__`;
> nothing is created inside `Bank`. `request.md` is not rewritten.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | How does `Bank` receive "its repositories, unit of work and clock"? | **`Bank(*, new_uow: UnitOfWorkFactory, clock: Clock = utc_now)`**, keyword-only (settled in CR 04, see the note above). Each method calls `async with self._new_uow() as uow:` and uses `uow.clients`, `uow.accounts` and `uow.transactions`. |
| Q2 | Type of `initial_balance`, and is it optional? | **`Money`, required.** `Account.open` already takes `Money` and raises `CurrencyMismatchError` if it is not in `currency`. No default: `open_account(client.id, Currency.USD, usd("0.00"))` says what it does, and CR 09's schema can supply `"0.00"` as the default. |
| Q3 | `performed_by` for the opening deposit? | **`SYSTEM_USER_ID`, hard-coded inside `open_account`, with no parameter yet** (CR 03 follow-up 3). CR 11 adds a **required** keyword-only `performed_by` to every admin method at once (`create_client`, `rename_client`, `open_account`; CR 13 then audits them all). A parameter with a `SYSTEM_USER_ID` default now would let CR 11 miss a call site; a required parameter added later makes mypy list every one. |
| Q4 | What does `rename_client` return? | **The renamed `Client`.** The request says only "changes the name", but CR 09's `PATCH /clients/{id}` returns the client, and returning it saves the route a second call (and a second unit of work). |
| Q5 | `list_accounts` for an unknown client? | **`ClientNotFoundError`.** The repository returns `[]` for an unknown client by design (CR 04 Q9: "`Bank` checks references"). An empty list would hide a wrong ID; CR 09 will map the error to 404. A client with no accounts gives `[]`. |
| Q6 | Runtime type guards on `Bank`'s arguments? | **IDs are guarded at `Bank`:** a non-`UUID` `client_id` / `account_id` raises `TypeError("client_id must be a UUID, not str")` before a unit of work opens. Without it, `get_client(str(client.id))` for an **existing** client would raise a misleading `ClientNotFoundError` (a string never equals a `UUID` key). CR 04 left read IDs unguarded in the repositories (Q16) because `Bank` sits in front of them; this is that front. **Other arguments are guarded by the domain classes** that already do it (`Client` for names, `Account.open` for currency and money), so `Bank` doesn't repeat those checks. |
| Q7 | Do read methods open a unit of work? | **Yes**, every method. Repositories are reachable only inside a block (CR 04), and in a future database adapter (not planned) a block would be a database session. A read-only block stages nothing, so its commit is a no-op. |
| Q8 | What objects do methods return? | **Snapshots.** Reads return the repository's copies. `create_client`, `rename_client` and `open_account` return the object they built or changed, which is safe because `add` / `update` stored a deep copy of it. Changing a returned object changes nothing stored; the class docstring says so, and a test proves it. |
| Q9 | Locks in this CR? | **None.** `open_account` creates a new account, which no other task can reference yet. Two concurrent renames of one client: the last commit wins, which is the correct result for a full replacement. Per-account locks come with CR 06; the rename-versus-close race is a CR 14 concern (see Risks). |
| Q10 | Should `open_account` / `rename_client` reject a `CLOSED` client? | **No checks yet.** Nothing can close a client before CR 14, which adds the checks (and probably a `ClientClosedError`). Recorded under "Notes for later CRs". |
| Q11 | Check order? | **ID guards first, then storage, then domain rules:** ID type guard → open UoW → load the client or account (`...NotFoundError`) → domain validation (`Client.rename`, `Account.open`, which also does the `TypeError` checks on `currency` and `initial_balance`). `create_client` builds the `Client` (validating the name) **before** opening a unit of work, since it needs nothing from storage. So `open_account(unknown_id, ..., negative)` raises `ClientNotFoundError`, not `InvalidAmountError`, and `open_account(unknown_id, "USD", ...)` raises `ClientNotFoundError`, not `TypeError`; the docstring says so. |
| Q12 | What is re-exported from `banking`? | **`Bank`** (architecture: `from banking import Bank`). `UnitOfWorkFactory`, `Clock` and the in-memory classes stay in their modules, as decided in CR 03 (Q12) and CR 04 (Q10): only the composition root uses them. |
| Q13 | `__repr__` / `__str__`? | **`__repr__` only:** `Bank(new_uow=<function ...>, clock=<function utc_now ...>)`, built from the reprs of the two dependencies, so a developer can see which storage factory and clock a `Bank` uses. No contents and no counts (counting would need an `await`, and `__repr__` can't await). No `__str__`: `Bank` has no user-facing text, so `str()` falls back to `repr()`, like the CR 04 storage classes. |
| Q14 | How do tests see the ledger before CR 08 adds statements? | **Through the `new_uow` fixture**, the public storage API: `async with new_uow() as uow: await uow.transactions.list_by_account(account.id)`. The `bank` fixture and `new_uow` share one `storage` per test. |
| Q15 | How to prove "in the same unit of work"? | **Two hand-written fakes, one failing each write**, so the tests fail whichever write a non-atomic `Bank` does first. `CrashingLedgerUnitOfWork` (ledger `append` raises): no account may be committed. `CrashingAccountsUnitOfWork` (account `add` raises): no ledger entry may be committed. Both are test-local subclasses of `InMemoryUnitOfWork`. No `unittest.mock` (07 §7). CR 07 and CR 13 reuse the technique: fail each write in turn. |

## Design

**Layer:** service (async). No domain, repository or API change. **No change to the
architecture:** `Bank` is the service the architecture describes, built on the CR 04 storage
layer exactly as CR 04's Key design decisions row says. Module dependencies stay acyclic:
`bank` → `unit_of_work` and the domain modules; nothing imports `bank` except
`banking/__init__.py` and tests.

### `src/banking/bank.py` (new)

```python
"""Bank: the async service that callers use to manage clients and accounts."""

from typing import Final, override
from uuid import UUID

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money
from banking.transaction import SYSTEM_USER_ID, Clock, utc_now
from banking.unit_of_work import UnitOfWorkFactory


class Bank:
    """The bank's operations on clients and accounts.

    Every method runs in its own unit of work: all of its changes are stored together, or none
    are. Returned clients and accounts are snapshots: changing one changes nothing stored; call a
    Bank method instead.
    """

    def __init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        # Dependency injection without a framework: the composition root (tests, CR 09's
        # lifespan) passes in how to reach storage and what time it is. Keyword-only, because
        # both are callables and easy to swap positionally.
        self._new_uow: Final = new_uow
        self._clock: Final = clock

    async def create_client(self, name: str) -> Client:
        """Register a new client and return it.

        Raises:
            TypeError: If name is not a str.
            InvalidClientNameError: If name is empty after stripping or too long.
        """

    async def get_client(self, client_id: UUID) -> Client:
        """Return the client.

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """

    async def list_clients(self) -> list[Client]:
        """Return all registered clients, in the order they were created."""

    async def rename_client(self, client_id: UUID, new_name: str) -> Client:
        """Change the client's name and return the client.

        Transactions recorded earlier keep the old name (their client_name is a snapshot).

        Raises:
            TypeError: If client_id is not a UUID, or new_name is not a str.
            ClientNotFoundError: If no client has this ID.
            InvalidClientNameError: If new_name is empty after stripping or too long. The old
                name is kept.
        """

    async def open_account(
        self, client_id: UUID, currency: Currency, initial_balance: Money
    ) -> Account:
        """Open an account for the client and return it.

        A positive initial balance is recorded as an opening DEPOSIT, stored in the same unit of
        work as the account. The client is looked up before the currency and initial balance
        are checked, so an unknown client is reported first.

        Raises:
            TypeError: If client_id is not a UUID, currency is not a Currency, or
                initial_balance is not Money.
            ValueError: If the clock does not return a UTC datetime.
            ClientNotFoundError: If no client has this ID.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """

    async def get_account(self, account_id: UUID) -> Account:
        """Return the account.

        Raises:
            TypeError: If account_id is not a UUID.
            AccountNotFoundError: If no account has this ID.
        """

    async def list_accounts(self, client_id: UUID) -> list[Account]:
        """Return the client's accounts, in the order they were opened (empty if none).

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """

    @override
    def __repr__(self) -> str:
        return f"Bank(new_uow={self._new_uow!r}, clock={self._clock!r})"


def _require_uuid(value: UUID, name: str) -> None:
    """Raise TypeError if ``value`` is not a UUID (guards untyped callers: JSON, REPL)."""
    if not isinstance(value, UUID):
        raise TypeError(f"{name} must be a UUID, not {type(value).__name__}")
```

**Method bodies** (the shape every later `Bank` method follows):

```python
async def create_client(self, name: str) -> Client:
    client = Client(name)                    # validates first: nothing to undo if it raises
    async with self._new_uow() as uow:
        await uow.clients.add(client)        # stores a deep copy
    return client                            # committed here; safe to return (Q8)

async def get_client(self, client_id: UUID) -> Client:
    _require_uuid(client_id, "client_id")
    async with self._new_uow() as uow:
        return await uow.clients.get(client_id)   # a read-only block: the commit is a no-op

async def rename_client(self, client_id: UUID, new_name: str) -> Client:
    _require_uuid(client_id, "client_id")
    async with self._new_uow() as uow:
        client = await uow.clients.get(client_id)     # a private copy
        client.rename(new_name)                       # may raise: nothing staged yet
        await uow.clients.update(client)
    return client

async def open_account(
    self, client_id: UUID, currency: Currency, initial_balance: Money
) -> Account:
    _require_uuid(client_id, "client_id")
    async with self._new_uow() as uow:
        client = await uow.clients.get(client_id)     # the owner, for the name snapshot
        account, opening = Account.open(
            client, currency, initial_balance, performed_by=SYSTEM_USER_ID, clock=self._clock
        )                                             # until CR 11: the system user (Q3)
        await uow.accounts.add(account)
        if opening is not None:                       # None for a zero balance
            await uow.transactions.append(opening)
    return account

async def list_accounts(self, client_id: UUID) -> list[Account]:
    _require_uuid(client_id, "client_id")
    async with self._new_uow() as uow:
        await uow.clients.get(client_id)              # existence check only (Q5)
        return await uow.accounts.list_by_client(client_id)
```

`list_clients` and `get_account` follow the `get_client` shape.

**Why `return` inside `async with` type-checks.** `UnitOfWork.__aexit__` is declared `-> None`
(CR 04). mypy therefore knows the block cannot swallow an exception, so there is no "missing
return statement" error after it. If `__aexit__` returned `bool`, mypy would have to assume the
block might be skipped, and every such method would need a dead `raise` at the end.

### `src/banking/__init__.py` (modify)

Add `from banking.bank import Bank` and `"Bank"` to `__all__` (alphabetical: after
`"AccountStatus"`).

### Tests: the `bank` fixture and the fakes for Q15

```python
# tests/conftest.py (add)
@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:
    """A Bank over the test's ``storage``, with a fixed clock."""
    return Bank(new_uow=new_uow, clock=fixed_clock)
```

A sync fixture is fine for async tests: building a `Bank` awaits nothing (08 §8: don't mark a
function `async` if it never awaits).

```python
# tests/test_bank.py (file-local arrangement, no logic)
class SimulatedCrashError(Exception):
    """Stands in for a storage failure (a lost connection, a full disk)."""


class CrashingLedger:
    """A TransactionRepository whose append() always fails."""

    async def append(self, transaction: Transaction) -> None:
        raise SimulatedCrashError

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return []


class CrashingLedgerUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose ledger fails."""

    @property
    @override
    def transactions(self) -> TransactionRepository:   # Protocol type: mypy checks the fake here
        return CrashingLedger()


class CrashingAccounts:
    """An AccountRepository whose add() always fails."""

    async def add(self, account: Account) -> None:
        raise SimulatedCrashError

    async def get(self, account_id: UUID) -> Account:
        raise SimulatedCrashError

    async def update(self, account: Account) -> None:
        raise SimulatedCrashError

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return []


class CrashingAccountsUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account repository fails."""

    @property
    @override
    def accounts(self) -> AccountRepository:            # Protocol type: mypy checks the fake here
        return CrashingAccounts()
```

Each property returns the **Protocol type**, so mypy checks the fake against
`TransactionRepository` / `AccountRepository` at that `return`, in this file (CR 04 review S1
lesson): if a later CR changes a Protocol, the fake fails type-checking at once.
[PEP 698](https://peps.python.org/pep-0698/) allows `@override` on properties. **Keep `@property`
outermost.** The other order type-checks too, but at runtime `override` would then try to set
`__override__` on the `property` object, which has no `__dict__`; `typing.override` silently
ignores the failure, so the marker is lost (PEP 698, "Limitations of setting `__override__`").
With `@property` outermost, the marker lands on the getter function (`fget.__override__`).

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/bank.py` | **New.** `Bank` (seven async methods, `__repr__`) and `_require_uuid`. |
| `src/banking/__init__.py` | **Modified.** Re-export `Bank`; extend `__all__`. |
| `tests/test_bank.py` | **New.** Behaviour tests (see Test plan), `SimulatedCrashError`, `CrashingLedger`, `CrashingLedgerUnitOfWork`, `CrashingAccounts`, `CrashingAccountsUnitOfWork`. |
| `tests/conftest.py` | **Modified.** Add the `bank` fixture. The `account` fixture unpacks `Account.open` (`account, _ = Account.open(...)`; `return account`) instead of `[0]` (CR 04 follow-up 3). |
| `tests/test_package.py` | **Modified.** Import `Bank`; add `Bank.__name__` to the expected `__all__`. |
| `tests/in_memory/test_in_memory_client_repository.py` | **Modified.** `test_add_same_client_twice_in_one_block_raises_value_error` (CR 04 follow-up 4, first half). |
| `docs/project/architecture.md` | **Modified.** Status line (CR 05 implemented). In "Sync core, async shell", a "Details (implemented in `bank.py`, CR 05)" list: constructor and composition root; one UoW per method, reads included; snapshots returned (Q8); ID type guards (Q6); check order (Q11); `list_accounts` checks the client (Q5); `SYSTEM_USER_ID` until CR 11 (Q3); no locks until CR 06 (Q9). |
| `docs/python-guide/06-pythonic-practices.md` | **Modified.** §4: a short "Dependency injection without a framework" paragraph: `Bank(new_uow=..., clock=...)` takes its collaborators as keyword arguments, the composition root (a test fixture, CR 09's `lifespan`) builds them, and a factory is a `lambda`. Java comparison: Spring's constructor injection, minus the container. |
| `docs/python-guide/07-testing.md` | **Modified.** §4: the `bank` fixture is real (`Bank(new_uow=new_uow, clock=fixed_clock)`), "illustrative" label removed; the `account` fixture example unpacks `Account.open`. **§7 (test doubles):** after the existing "**DO** fake only things that are slow, external or non-deterministic" line, add: "**DO** use a small hand-written fake to force a failure the real code can't produce on demand (a storage error halfway through an operation). Inject it the way production code is wired: `Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage))` in [`tests/test_bank.py`](../../tests/test_bank.py). Fail each write in turn, so the test catches a non-atomic implementation whichever write it does first." §10: drop "illustrative" from the `create_client` example. |
| `docs/python-guide/08-async.md` | **Modified.** §9: show the real sync fixture, `@pytest.fixture` / `def bank(new_uow: UnitOfWorkFactory) -> Bank:  # sync: building a Bank awaits nothing` / `return Bank(new_uow=new_uow, clock=fixed_clock)`, followed by the comment "A fixture may be `async def` (auto mode runs it) when its setup awaits, e.g. pre-creating clients." The label becomes "Illustrative until CR 06 (`withdraw`)" for the rest of the section. |
| `docs/python-guide/09-fastapi.md` | **Modified.** §5: `storage = InMemoryStorage()` and `app.state.bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))` (default clock). §7: the same two lines in the `api` fixture. |

`CLAUDE.md` needs no change.

## Implementation steps

Each step: write the named tests, watch them fail, implement, run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` after steps 1, 4, 7 and 9. Read the test-writing notes below
first.

1. **Skeleton, `create_client`, `get_client`.** Add the `bank` fixture to `conftest.py`. Tests:
   `test_create_client_returns_active_client_with_given_name`,
   `test_bank_stores_clients_through_injected_unit_of_work_factory`,
   `test_get_client_returns_created_client`, `test_get_unknown_client_raises_client_not_found`,
   `test_create_client_with_invalid_name_raises_and_stores_nothing`,
   `test_create_client_allows_duplicate_names`. Implement `Bank.__init__`, both methods and
   `_require_uuid`. Re-export `Bank`; extend `test_public_names_are_importable_from_package`.
2. **`list_clients`.** `test_list_clients_returns_all_clients_in_creation_order`,
   `test_list_clients_without_clients_returns_empty_list`,
   `test_changing_a_returned_client_changes_nothing_stored`.
3. **`open_account`, `get_account`.**
   `test_open_account_returns_open_account_with_initial_balance`,
   `test_open_account_with_positive_balance_records_opening_deposit`,
   `test_open_account_with_zero_balance_records_no_transaction`,
   `test_open_account_for_unknown_client_raises_client_not_found`,
   `test_open_account_with_invalid_initial_balance_raises_and_stores_nothing`,
   `test_get_account_returns_opened_account`,
   `test_get_unknown_account_raises_account_not_found`.
4. **One unit of work for account and opening deposit.**
   `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work` (with
   `CrashingLedgerUnitOfWork`) and
   `test_open_account_stores_no_opening_deposit_when_account_write_fails` (with
   `CrashingAccountsUnitOfWork`). If step 3 already used one block (it should), both pass on
   their first run. Prove they bite with two throwaway mutations, each reverted afterwards:
   - **A:** block 1 `accounts.add`, block 2 `transactions.append`. Expect the first test to fail.
   - **B:** block 1 `transactions.append`, block 2 `accounts.add`. Expect the second test to fail.

   Report both results so the scribe can record them.
5. **`list_accounts`, several accounts.**
   `test_client_can_open_several_accounts_in_same_and_other_currencies`,
   `test_list_accounts_returns_only_that_clients_accounts`,
   `test_list_accounts_of_client_without_accounts_returns_empty_list`,
   `test_list_accounts_of_unknown_client_raises_client_not_found`.
6. **`rename_client`.** `test_rename_client_changes_name`,
   `test_rename_client_keeps_old_name_in_existing_transactions`,
   `test_rename_unknown_client_raises_client_not_found`,
   `test_rename_client_with_invalid_name_raises_and_keeps_old_name`.
7. **ID type guards.** `test_lookup_with_string_id_raises_type_error` (parametrized),
   `test_rename_client_with_string_id_raises_type_error`,
   `test_open_account_with_string_client_id_raises_type_error`. Earlier steps already added the
   `_require_uuid` calls, so these may pass at once; check that each fails when its guard line is
   commented out.
8. **`__repr__`.** `test_bank_repr_shows_unit_of_work_factory_and_clock`.
9. **CR 04 follow-ups.** `test_add_same_client_twice_in_one_block_raises_value_error` in
   `tests/in_memory/test_in_memory_client_repository.py`; unpack `Account.open` in the `account`
   fixture (refactor: test count unchanged).
10. **Docs.** `architecture.md`, then guide pages 06, 07, 08 and 09 as in Changes by file;
    snippets must match the real signatures. Final run: `pytest --cov=banking`, `ruff check .`,
    `ruff format --check .`, `mypy`, and once `mypy --no-incremental` (a stale cache can hide
    Protocol drift, CR 04).

**Test details** (all async unless noted; every test that goes through `Bank` uses the `bank`
fixture, so timestamps are `FIXED_TIME`):

- `test_bank_stores_clients_through_injected_unit_of_work_factory`: `bank.create_client("Ann
  Smith")`, then read it back **with the `new_uow` fixture** (not through `bank`). This proves
  `Bank` wrote to the injected storage and keeps no store of its own.
- `test_create_client_returns_active_client_with_given_name`: `"  Ann Smith "` gives
  `name == "Ann Smith"` (stripped by `Client`), `status is ClientStatus.ACTIVE`.
- `test_create_client_with_invalid_name_raises_and_stores_nothing`: `"   "` raises
  `InvalidClientNameError`, `match=re.escape("Invalid client name: must not be empty")`; then
  `await bank.list_clients() == []`.
- `test_create_client_allows_duplicate_names`: two `"Ann Smith"` clients; different `id`s; both
  listed.
- `test_get_client_returns_created_client`: compare `id`, `name`, `status` (a copy, not `is`).
- `test_get_unknown_client_raises_client_not_found`: `unknown_id = uuid4()`,
  `match=re.escape(f"Client {unknown_id} not found")`.
- `test_list_clients_returns_all_clients_in_creation_order`: three clients; compare the list of
  `id`s.
- `test_changing_a_returned_client_changes_nothing_stored`: rename the object `create_client`
  returned (`client.rename("Ann Jones")`, the domain method, not `bank.rename_client`);
  `get_client` still gives `"Ann Smith"` (Q8).
- `test_open_account_returns_open_account_with_initial_balance`: `client_id`, `currency`,
  `balance == usd("100.00")`, `status is AccountStatus.OPEN`.
- `test_open_account_with_positive_balance_records_opening_deposit`: read the ledger through
  `new_uow`; exactly one entry, with `type is TransactionType.DEPOSIT`, `amount == usd("100.00")`,
  `balance_after == usd("100.00")`, `account_id`, `client_id`, `client_name == "Ann Smith"`,
  `performed_by == SYSTEM_USER_ID`, and `timestamp == FIXED_TIME` (the injected clock reached the
  transaction: AC 1).
- `test_open_account_with_zero_balance_records_no_transaction`: `usd("0.00")`; ledger `== []`;
  `get_account(...).balance == usd("0.00")`.
- `test_open_account_with_invalid_initial_balance_raises_and_stores_nothing`: parametrized,
  `ids=["negative", "other-currency"]`, over `(currency, initial_balance, error, message)`:
  `(Currency.USD, usd("-0.01"), InvalidAmountError, "Invalid amount -0.01 USD: opening balance
  must not be negative")` and `(Currency.EUR, usd("100.00"), CurrencyMismatchError, "Currency
  mismatch: cannot combine EUR with USD")`, both full messages wrapped in `re.escape(...)`. Then
  `await bank.list_accounts(client.id) == []`.
- `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work`: arrange a client
  with `bank`; build `crashing_bank = Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage),
  clock=fixed_clock)` over the **same** `storage` fixture; `with pytest.raises(SimulatedCrashError):
  await crashing_bank.open_account(client.id, Currency.USD, usd("100.00"))`; then
  `await bank.list_accounts(client.id) == []`. If a `Bank` committed the account in an earlier
  block than the ledger write, the account would be listed (catches mutation A).
- `test_open_account_stores_no_opening_deposit_when_account_write_fails`: arrange a client with
  `bank`; build `crashing_bank = Bank(new_uow=lambda: CrashingAccountsUnitOfWork(storage),
  clock=fixed_clock)`; the same `pytest.raises(SimulatedCrashError)` around `open_account`; then
  `assert repr(storage) == "InMemoryStorage(clients=1, accounts=0, transactions=0)"`. If a
  `Bank` committed the opening `DEPOSIT` in an earlier block than the account write, an orphan
  ledger entry would remain (catches mutation B). The ledger can't be queried by account ID here,
  because `Bank` creates the ID and the call fails before returning it; so the test observes the
  committed store through its public `repr` (counts only, defined and tested in CR 04). See the
  exception in the test-writing notes.
- `test_client_can_open_several_accounts_in_same_and_other_currencies`: two USD accounts and one
  EUR account (`Money(Decimal("0.00"), Currency.EUR)`; one use doesn't justify an `eur()` helper);
  `[a.id for a in await bank.list_accounts(client.id)]` equals the three IDs in opening order.
- `test_list_accounts_returns_only_that_clients_accounts`: two clients, one account each.
- `test_rename_client_keeps_old_name_in_existing_transactions`: open with `usd("100.00")`, rename
  to `"Ann Jones"`; the ledger entry (via `new_uow`) still has `client_name == "Ann Smith"`, while
  `get_client` gives `"Ann Jones"`.
- `test_rename_client_with_invalid_name_raises_and_keeps_old_name`: `""` raises
  `InvalidClientNameError`; `get_client` still gives `"Ann Smith"`.
- `test_lookup_with_string_id_raises_type_error`: parametrized over `(method, parameter)` =
  `("get_client", "client_id")`, `("get_account", "account_id")`, `("list_accounts",
  "client_id")`. Arrange a real client and pass `str(client.id)`, the realistic mistake (an ID
  straight from JSON). Act: `await getattr(bank, method)(str(client.id))` under
  `pytest.raises(TypeError, match=re.escape(f"{parameter} must be a UUID, not str"))`.
  `getattr` returns `Any`, so no `type: ignore` is needed (and one would fail
  `warn_unused_ignores`).
- `test_rename_client_with_string_id_raises_type_error` /
  `test_open_account_with_string_client_id_raises_type_error`: direct calls with
  `# type: ignore[arg-type]  # runtime guard`.
- `test_bank_repr_shows_unit_of_work_factory_and_clock` (sync): build
  `Bank(new_uow=new_uow, clock=fixed_clock)`; `repr(bank) == f"Bank(new_uow={new_uow!r},
  clock={fixed_clock!r})"`. Function reprs contain memory addresses, so compare with the same
  objects' reprs, never a literal.
- `test_add_same_client_twice_in_one_block_raises_value_error`: open the block outside; first
  `add` inside it; `pytest.raises(ValueError, match=re.escape(f"Client {client.id} already
  exists"))` around the second `add` only.

**Test-writing notes for the developer (lessons from CR 01 to 04 reviews):**

- **One statement inside `pytest.raises` (ruff `PT012`).** Every error test here is a single
  `await bank.method(...)` call, so no local coroutine is needed. Arrange before the `with`;
  check "nothing stored" after it.
- **`match=` is a regex:** always `re.escape(...)`, with the full message where it is ours.
- **mypy strict checks `tests/`.** Use a narrow ignore with its reason only where a wrong type
  is passed on purpose: `# type: ignore[arg-type]  # runtime guard`. If mypy reports a different
  code, use that one. Annotate fixtures and parametrize arguments (`error: type[BankingError]`,
  `message: str`).
- **Compare entities by fields, not `==` or `is`** (CR 04 Q11): `assert loaded.id == client.id`.
  Lists: compare `[c.id for c in clients]`. An empty list can be compared with `== []`.
- **Assert through public APIs:** `Bank` methods, or `new_uow` for the ledger (Q14). Never read
  `storage.clients[...]`. `storage` is passed to the two crashing units of work, and **one
  exception** applies: `test_open_account_stores_no_opening_deposit_when_account_write_fails`
  asserts on `repr(storage)`, because for an atomicity proof the committed store *is* the thing
  being observed, and no account ID exists to query the ledger by.
- **No logic in tests:** the fake classes are arrangement. No loops or `if`s in test bodies;
  comprehensions that only extract IDs for an assertion are fine (CR 04 tests do the same).
- Use literals from the request in assertions (`"100.00"`, `"Ann Smith"`).

## Test plan

| Acceptance criterion | Test(s) in `tests/test_bank.py` unless noted |
| --- | --- |
| `Bank` receives its repositories, unit of work and clock through `__init__` (as a UoW factory plus clock, Q1) | `test_bank_stores_clients_through_injected_unit_of_work_factory` (storage), `test_open_account_with_positive_balance_records_opening_deposit` (`timestamp == FIXED_TIME`: the clock), `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work` (a different factory changes behaviour); `bank` fixture in `tests/conftest.py`; mypy checks the keyword-only signature |
| `create_client(name)` returns the new client | `test_create_client_returns_active_client_with_given_name`, `test_create_client_allows_duplicate_names`, `test_create_client_with_invalid_name_raises_and_stores_nothing` |
| `get_client` returns it, or raises `ClientNotFoundError` | `test_get_client_returns_created_client`, `test_get_unknown_client_raises_client_not_found` |
| `list_clients` returns all registered clients | `test_list_clients_returns_all_clients_in_creation_order`, `test_list_clients_without_clients_returns_empty_list` |
| `rename_client` changes the name; existing transactions keep the old `client_name` | `test_rename_client_changes_name`, `test_rename_client_keeps_old_name_in_existing_transactions`, `test_rename_unknown_client_raises_client_not_found`, `test_rename_client_with_invalid_name_raises_and_keeps_old_name` |
| `open_account` creates an account; balance > 0 stores the opening `DEPOSIT` in the same unit of work | `test_open_account_returns_open_account_with_initial_balance`, `test_open_account_with_positive_balance_records_opening_deposit`, `test_open_account_with_zero_balance_records_no_transaction`, `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work`, `test_open_account_stores_no_opening_deposit_when_account_write_fails`, `test_open_account_for_unknown_client_raises_client_not_found`, `test_open_account_with_invalid_initial_balance_raises_and_stores_nothing` |
| A client can open several accounts, including several in the same currency | `test_client_can_open_several_accounts_in_same_and_other_currencies` |
| `get_account` and `list_accounts` | `test_get_account_returns_opened_account`, `test_get_unknown_account_raises_account_not_found`, `test_list_accounts_returns_only_that_clients_accounts`, `test_list_accounts_of_client_without_accounts_returns_empty_list`, `test_list_accounts_of_unknown_client_raises_client_not_found` |
| (Q6) ID type guards | `test_lookup_with_string_id_raises_type_error`, `test_rename_client_with_string_id_raises_type_error`, `test_open_account_with_string_client_id_raises_type_error` |
| (Q8) Returned objects are snapshots | `test_changing_a_returned_client_changes_nothing_stored` |
| `__repr__` (CLAUDE.md) | `test_bank_repr_shows_unit_of_work_factory_and_clock` |
| Public name | `test_public_names_are_importable_from_package` (`tests/test_package.py`) |
| CR 04 follow-up 4 | `test_add_same_client_twice_in_one_block_raises_value_error` (`tests/in_memory/test_in_memory_client_repository.py`) |

## Standards that apply

- [06 §4 Not everything needs to be a class](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  the UoW factory is a `lambda`, not a factory class; no singleton `Bank`: the composition root
  creates one and passes it on.
- [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  `Bank` depends on the `UnitOfWork` Protocol only; the test fakes satisfy `TransactionRepository`
  and `AccountRepository` structurally, checked at Protocol-typed returns.
- [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): domain errors
  propagate unchanged; `TypeError` for programming errors.
- [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Final` attributes,
  `@override`, keyword-only arguments for same-shaped parameters.
- [06 §13 Documentation](../../../python-guide/06-pythonic-practices.md#13-documentation): a full
  `Raises:` list on every public method.
- [08 §2](../../../python-guide/08-async.md#2-syntax-async-def-and-await) and
  [08 §8](../../../python-guide/08-async.md#8-designing-with-async-where-it-goes): sync domain, async
  service; no `asyncio.run()` anywhere in the package; the `bank` fixture is sync because it
  awaits nothing.
- [08 §7](../../../python-guide/08-async.md#7-async-context-managers-and-iterators): one
  `async with` block per operation.
- [07 §4 Fixtures](../../../python-guide/07-testing.md#4-fixtures),
  [07 §5 pytest.raises](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises),
  [07 §7 Test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles),
  [07 §8 What to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not),
  [07 §10 Async tests](../../../python-guide/07-testing.md#10-async-tests).

## Reasoning: why this approach

**A thin service: storage in, domain rules in the middle, storage out.** Every rule already lives
in a domain class: `Client` validates names, `Account.open` validates the currency and opening
balance and builds the opening `DEPOSIT`. `Bank` adds only what the domain classes can't know:
where objects are stored, whether an ID exists, and that two writes belong together. Keeping it
that thin lets CR 09's routes stay thin too (one `await bank.x(...)` each), and keeps the rules
testable without async or storage.

**Dependency injection without a framework (Q1, the learning goal).** In Java you'd annotate
`Bank`'s constructor and let Spring build the object graph. Here the "container" is a few lines in
the composition root, a test fixture now and CR 09's `lifespan` later:

```python
storage = InMemoryStorage()
bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))   # clock defaults to utc_now
```

`Bank` never imports `banking.in_memory`; it knows only the `UnitOfWorkFactory` type. Swapping
storage (this CR's crashing fakes, or a future database adapter (not planned)) changes that one
line. The arguments are keyword-only because both are zero-argument callables, and at a
positional call site a reader can't tell them apart.

**Why a factory and not a shared unit of work.** Settled in CR 04: a unit of work holds one
operation's staged changes, so concurrent operations each need their own. Each `Bank` method is
therefore a single `async with self._new_uow() as uow:` block, which makes the transaction
boundary visible in the code. In Spring it would be a `@Transactional` annotation; here it is the
indented block.

**Reads open a unit of work too (Q7).** It looks like ceremony for `get_client`, but it is the
only way to reach a repository (CR 04 made the properties raise outside a block), and it matches
how a database session would work in a future database adapter (not planned). `return` inside
the block is fine: the commit of a block that staged nothing is a no-op, and `__aexit__ -> None`
lets mypy see that the block can't swallow an exception.

**Returning snapshots (Q8).** Repositories hand out deep copies, so whatever `Bank` returns is
detached, like a detached JPA entity. For `create_client` and `open_account` the returned object
is the one `Bank` built, and the repository stored a *copy* of it, so returning the original is
safe and saves a read. A test proves that changing what you got back changes nothing, so nobody
writes `client.rename(...)` and expects it to persist.

**Guard IDs at the service boundary, leave the rest to the domain (Q6).** Type hints are not
enforced at runtime, and `Bank` is the package's main entry point, where untyped input arrives
(a REPL, a script, a route that forgot to parse a UUID). An ID is the one argument `Bank` uses
itself rather than passing to a domain class, and a wrong type there fails *misleadingly*:
`get_client("3f2b...")` would say "not found" for a client that exists. Names, currencies and
amounts go straight into `Client` / `Account.open`, which already raise clear `TypeError`s;
repeating those checks in `Bank` would add code and a second place to keep in sync.

**Check order (Q11).** The ID guards run before any storage access, so a wrong ID type fails
fast and the same way whether or not the ID exists. The other type checks (`currency`,
`initial_balance`) are not repeated in `Bank`; they run inside `Account.open`, **after** the
client lookup. So `open_account(unknown_id, "USD", ...)` raises `ClientNotFoundError`, not
`TypeError`. That is a deliberate trade-off: loading the client must come before `Account.open`
because `Account.open` needs the `Client` object for the name snapshot, and checking the
currency and money before the lookup would mean duplicating `Account.open`'s guards in `Bank`.
The docstring states the order precisely.

**`performed_by` stays hard-coded until CR 11 (Q3).** The request gives
`open_account(client_id, currency, initial_balance)` without it, and the other admin methods
(`create_client`, `rename_client`) need a `performed_by` too once CR 13 audits them. Adding it to
one method now and the rest later would be inconsistent; adding it everywhere now goes beyond the
request. When CR 11 adds it as a **required** keyword argument to all admin methods, mypy lists
every call site that must pass the logged-in user. A `SYSTEM_USER_ID` default would hide exactly
the calls CR 11 needs to find.

**`list_accounts` checks the client (Q5).** CR 04 deliberately kept references out of the
repositories ("`Bank` checks"), so this is where an unknown client becomes an error. It costs
one extra read in the same block.

**Two fakes to prove atomicity (Q15).** "Stored in the same unit of work" is only observable when
something fails between the two writes. A single injected failure only proves atomicity for the
writes that come *before* the failure point: with only a failing ledger, a buggy `Bank` that
appends the `DEPOSIT` in one block and adds the account in a second block passes, because the
first block fails and the second never runs, yet it would leave an orphan ledger entry if the
account write failed instead. That breaks the invariant "balance == sum of the account's ledger
entries". So there are **two fakes, one failing each write**, and the tests fail whichever write
a non-atomic `Bank` does first. (Plan review 1, S1, prototyped both mutations to confirm this.)
Each fake is a small subclass that overrides one public property. It stands in for "the storage
failed", rather than being a mock that records calls. A spy that counts unit-of-work creations
would also pass, but it tests *how* `Bank` is written rather than *what* a caller can observe
(07 §8). Each fake's property is typed with its repository Protocol, so if the Protocol changes,
mypy flags the fake.

**Why `repr(storage)` in the second atomicity test.** That test has no account ID to read the
ledger by, so it observes the committed store directly. `repr(storage)` is the storage's public,
already-tested summary and checks all three counts in one assertion, including that the client
from the arrange step is still there. `len(storage.transactions) == 0` would also work, but it
reaches into the store's attributes, which the rest of the suite avoids.

**Proportionality.** No locks (CR 06), no ledger reads through `Bank` (CR 08), no status checks
(CR 14), no `performed_by` parameter (CR 11), no `__slots__` on `Bank` (a service with two
attributes, created once; CR 06 adds a lock registry). Each later CR adds methods of the same
shape rather than reworking this one.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| `Bank(clients, accounts, transactions, uow, clock)`: the literal reading of AC 1 | Matches the request's wording | Writes could bypass the UoW; one shared UoW can't serve concurrent operations | Rejected in CR 04 (Q1); UoW factory |
| A shared UoW instance (`async with self._uow:`) | Shortest call site | Concurrent operations mix staged changes; `InMemoryUnitOfWork` raises on re-entry | Factory, one UoW per call |
| Reads without a UoW (repositories held directly) | Less code in `get_*` | Not possible with CR 04's design; no session per read in a future database adapter (not planned) | Every method opens a block (Q7) |
| `performed_by: UUID = SYSTEM_USER_ID` on `open_account` now | Ready for CR 11 | The default survives CR 11 silently; inconsistent with the other admin methods | Hard-coded until CR 11 adds a required argument (Q3) |
| Required `performed_by` on `open_account` now (like CR 06's `deposit`) | Consistent with money operations | Not in the request's signature; `create_client` / `rename_client` would still lack it | Q3 |
| `initial_balance: Decimal` (currency taken from `currency`) | No currency mismatch possible | Breaks the "money is always `Money`" rule; `Account.open` takes `Money` | `Money` (Q2) |
| Optional `initial_balance` defaulting to zero | Shorter calls | A `Money` default needs a currency, so `None` plus logic in `Bank` | Required (Q2) |
| `rename_client` returns `None` | Literal reading of "changes the name" | CR 09's PATCH would need a second call | Returns the `Client` (Q4) |
| `list_accounts` returns `[]` for an unknown client | Mirrors the repository | Hides a wrong ID; inconsistent with `get_client` | `ClientNotFoundError` (Q5) |
| No ID guards (repositories say "not found") | Less code | Misleading "not found" for an existing client given as a `str` | `_require_uuid` (Q6) |
| Re-validate names, currencies and money in `Bank` | All checks in one place, every `TypeError` before storage | Duplicates domain guards; two places to change | Domain classes own them (Q6, Q11) |
| Re-read the account after `add` to return a stored copy | Returns exactly what is stored | An extra read for an identical object | Return the built object (Q8) |
| `unittest.mock.AsyncMock` for the ledger in the atomicity test | No class to write | Tests calls, not behaviour; 07 §7 prefers fakes over mocks | Hand-written fakes (Q15) |
| Spy factory that counts UoW creations | Very short | Tests implementation, not observable behaviour | Failing-write fakes (Q15) |
| One fake only (failing ledger), as in revision 1 | One class fewer | Misses a `Bank` that writes the ledger first in a separate block (review 1, S1) | A fake per write (Q15) |
| A single configurable fake (`fail_on="accounts"`) | One class instead of two | An `if` inside the fake; two small single-purpose fakes read more plainly | Two fakes |
| `len(storage.transactions) == 0` in the second atomicity test | Most direct | Reads the store's attributes | `repr(storage)`, its public summary |
| Module-level functions (`async def create_client(new_uow, name)`) instead of a class | No class (06 §4) | Every call passes the factory and clock; CR 06 needs per-`Bank` lock state | A class that holds its dependencies |
| `@dataclass` for `Bank` | Generated `__init__` / `__repr__` | Generated `__eq__` makes no sense for a service; CR 06 adds a private lock registry | Plain class |
| `__repr__` showing client / account counts | More informative | `__repr__` can't `await` | Shows its dependencies (Q13) |

## Risks

- **A concurrent rename and close (CR 14) lose an update.** `rename_client` is a
  read-modify-write on the whole `Client`: if a close commits between its read and its commit,
  the rename writes back `status=ACTIVE`. Harmless now (nothing closes a client), but CR 14 must
  serialise client writes, e.g. with a per-client lock in the same registry as CR 06's account
  locks. Recorded below.
- **Callers expecting changes to persist** on returned objects. Mitigated by the class docstring
  and `test_changing_a_returned_client_changes_nothing_stored`.
- **The hard-coded `SYSTEM_USER_ID` could be forgotten in CR 11.** It appears once in `bank.py`;
  CR 11's plan should grep for `SYSTEM_USER_ID` across `src/`.
- **The fakes subclass `InMemoryUnitOfWork`,** so they depend only on that class's public
  `transactions` / `accounts` properties. The app stays in-memory (CR 16 was dropped on
  2026-12-13), so there is no second backend to run them against. If a future database adapter
  (not planned) ever arrives, these tests can stay in-memory-only, which is fine: they test
  `Bank`, not the backend.
- **The `repr(storage)` assertion is tied to `InMemoryStorage.__repr__`'s format.** If CR 04's
  repr changes, this one test changes with it; the failure would be obvious and local.
- **Error precedence surprises** (`ClientNotFoundError` before `InvalidAmountError` or a
  currency `TypeError`, Q11). Documented in the `open_account` docstring and architecture.md.

### Notes for later CRs (not acted on here)

- **CR 06:** add a lock registry (`dict[UUID, asyncio.Lock]`, created on first use) and
  `_lock_for(account_id)`. The lock encloses the whole `async with self._new_uow()` block,
  including its exit (CR 04 Q15). Guard `account_id` with `_require_uuid`. **Decide one
  `performed_by` style for the whole `Bank` API:** the CR 06 request writes
  `deposit(account_id, money, performed_by)` positionally, while Q3 plans keyword-only for CR 11's
  admin methods. Suggested default: keyword-only everywhere, matching
  `Account.deposit(..., *, performed_by=...)` and avoiding two `UUID`s that swap silently, the
  same argument as Q1's `new_uow` / `clock`. Update guide 08 §9 to match.
- **CR 07:** reuse this CR's fake technique for "force a failure during the second write", and
  **fail each write in turn** (one fake or case per write, not just the second `update`), so the
  test catches a non-atomic transfer whichever write it does first. Move `SimulatedCrashError`
  and the fakes to `tests/helpers.py` if two test files need them.
- **CR 08:** `balances_report()` should read all clients and their accounts inside **one** unit
  of work (not by calling `list_clients` / `list_accounts`, which open one block each), so the
  report is a consistent snapshot.
- **CR 09:** routes must declare IDs as `UUID` path parameters (FastAPI parses them from the type
  hint), otherwise `Bank` raises `TypeError` (Q6) and the response is a 500. `PATCH /clients/{id}`
  returns what `rename_client` returns (Q4). The composition root is the two lines under
  "Reasoning".
- **CR 11:** add a required keyword-only `performed_by: UUID` to `create_client`, `rename_client`
  and `open_account`; remove the hard-coded `SYSTEM_USER_ID` (Q3). "Creating a client also creates
  its customer login": either `create_client` grows username and initial-password parameters, or
  a new `Bank` method stages the `Client` and the `User` in one unit of work. Either way it
  extends this CR's one-block shape (and needs the fail-each-write atomicity tests).
- **CR 13:** each admin method already has exactly one unit of work, so the audit entry is one
  more staged write in the same block (test it with a failing-audit fake as well). For
  `CLIENT_RENAMED` ("old and new name"), the old name is `client.name` just before
  `client.rename(...)` in `rename_client`'s block, so no extra read is needed.
- **CR 14:** `open_account` and `rename_client` must reject a closed client (Q10); serialise
  client writes (see Risks).

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying CR 04's UoW-factory decision (Q1), CR 03 follow-up 3 (`SYSTEM_USER_ID`, Q3), and CR 04 follow-ups 3, 4 (first half), 6 and 7. Written after the owner dropped CR 16 (2026-12-13): nothing is planned for a database; database-related reasoning refers to "a future database adapter (not planned)". |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | **S1:** second fake `CrashingAccounts` / `CrashingAccountsUnitOfWork` and test `test_open_account_stores_no_opening_deposit_when_account_write_fails` (asserts on `repr(storage)`, with a stated exception to the "public APIs only" note); step 4 runs the mutation check in both orders; Q15, Reasoning and Alternatives reworded ("a fake per write"); CR 07 note says "fail each write in turn". **S2:** guide 08 §9 shows the real sync `bank` fixture, with async fixtures as a comment. **S3:** guide 07 pointer moved from §5 to §7, with a new DO line on fakes that force a failure. **S4:** full `InvalidAmountError` message in the parametrized test. **N1:** keep `@property` outermost, with the runtime reason; the "swap if mypy objects" fallback removed. **N2:** Q11, the `open_account` docstring and Reasoning say ID guards come first and the currency / balance `TypeError`s come after the lookup. **N3:** Q2's example uses `usd("0.00")`. **N4:** CR 11 (client login in the same unit of work) and CR 13 (old name in `rename_client`) notes. **N5:** CR 06 note to choose one `performed_by` style (suggested: keyword-only). |
