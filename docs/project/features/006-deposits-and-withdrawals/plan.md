# Plan for CR-006: Deposits and withdrawals

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR gives `Bank` (CR 05, `src/banking/bank.py`) its first money operations:

- `await bank.deposit(account_id, money, performed_by=...)` and
  `await bank.withdraw(account_id, money, performed_by=...)` load the account and its owner,
  call the synchronous `Account.deposit` / `Account.withdraw` (CR 03), and stage the changed
  account **and** the returned `Transaction` in **one** unit of work. Both return that
  transaction.
- Every domain error from CR 03 (`InvalidAmountError`, `CurrencyMismatchError`,
  `InsufficientFundsError`, `AccountClosedError`) reaches the caller unchanged, and a failed
  operation stores nothing: the domain raises before anything is staged, and the unit of work
  discards on any exception (CR 04).
- **Concurrency:** each account gets its own `asyncio.Lock`, held around the whole
  read-check-write, **including the commit when the unit of work exits** (CR 04 Q15). Two
  withdrawals on one account run one after the other; operations on different accounts don't
  wait for each other.

Earlier notes that this plan picks up:

- **CR 05 "Notes for later CRs" / follow-up 2:** a lock registry created on first use and
  `_lock_for(account_id)`; the lock encloses the whole unit of work; guard `account_id` with
  `_require_uuid`; **choose one `performed_by` style for the whole `Bank` API** (suggested:
  keyword-only) and update guide 08 §9.
- **CR 04 follow-up 8 / Q15:** the per-account lock must enclose the whole UoW block,
  including its exit.
- **CR 03 risks:** `Bank` must load the owning client for every operation (the transaction
  snapshots its current name), and must pass its clock; tests assert `timestamp == FIXED_TIME`
  to catch a forgotten clock.

**CR 16 is out of scope.** The request's last note says multi-instance safety "comes with a real
database (CR 16)". The owner dropped CR 16 (SQLite) from version 1.0.0 on 2026-12-13, so the app
stays in-memory, single instance, and this plan plans nothing for a database. The single-instance
limit is already recorded in [architecture.md, Concurrency](../../architecture.md#concurrency).
`request.md` is not rewritten.

Out of scope: transfers and taking two locks (CR 07), reading the ledger through `Bank` (CR 08),
HTTP routes (CR 10), `performed_by` from a logged-in user (CR 11), idempotency (CR 12), closing
accounts (CR 14).

## Open questions

The owner has pre-approved plans; each default below is what the plan uses.

> **For the owner: `performed_by` is keyword-only, while the request writes it positionally.**
> The request says `bank.deposit(account_id, money, performed_by)`. This plan uses
> `bank.deposit(account_id, money, performed_by=user_id)` (a bare `*` before it), as CR 05
> recommended for the whole `Bank` API. `account_id` and `performed_by` are both `UUID`s, so a
> positional call that swaps them type-checks and silently writes the wrong user into the ledger.
> It also matches `Account.deposit(money, *, client, performed_by, clock)`. `request.md` is not
> rewritten.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | `performed_by` positional or keyword-only, and required? | **Keyword-only and required**, no `SYSTEM_USER_ID` default (see the note above). CR 11 then only changes what callers pass. A default would let a route forget to pass the logged-in user without mypy noticing (CR 05 Q3 made the same argument). CR 11 adds the same required keyword-only argument to the admin methods, so the whole API has one style. |
| Q2 | What do the methods return? | **The `Transaction`**, as the request says. It is frozen, so returning the object that was appended is safe (no copy needed). |
| Q3 | What shape is the lock registry? | **`collections.defaultdict(asyncio.Lock)` on the `Bank` instance**, read through `_lock_for(account_id)`. A lock is created the first time an account is used and is never removed. There is no `await` between the lookup and the insert, so two tasks can't both create a lock for one account (no Java-style `ConcurrentHashMap` needed). |
| Q4 | Is a lock created for an ID that doesn't exist? | **Yes, and it stays in the registry.** The lock is taken before the account is loaded, so `deposit(uuid4(), ...)` leaves an unused entry behind after raising `AccountNotFoundError`. This is harmless now; once CR 10 exposes the routes, an API caller could grow the dict with random IDs. Recorded for CR 10 (an existence check before taking the lock; accounts are never deleted, so the check stays valid). Removing locks after use is not done: that is a classic source of bugs, because a waiting task may still hold the old lock. |
| Q5 | Guard `performed_by`'s type? | **Yes**, `_require_uuid(performed_by, "performed_by")`. Nothing downstream checks it (`Transaction` validates only its timestamp), so a `str` would silently end up in the ledger. This follows CR 05 Q6: `Bank` guards the IDs that nothing else checks. `money` is still checked by `Account` (`TypeError`). |
| Q6 | Check order? | **ID guards → lock → unit of work → account lookup → client lookup → domain checks** (CR 05 Q11 order). So `deposit(unknown_id, usd("-1.00"), ...)` raises `AccountNotFoundError`, and a non-`Money` `money` raises `TypeError` only for an existing account. The guards run before the lock, so the registry is only ever keyed by `UUID`s. The docstrings say so. |
| Q7 | Should `open_account` / `rename_client` take locks now? | **No** (CR 05 Q9 still holds). `open_account` creates an account no other task can reference yet. `rename_client` changes a client, not an account, and deposits only *read* the client (for the name snapshot). A rename racing a deposit gives the deposit either the old or the new name, both correct at that moment. |
| Q8 | One shared helper or two separate methods? | **One private helper**, `_change_balance(operation, account_id, money, performed_by)`, with `deposit` / `withdraw` passing the **unbound** method `Account.deposit` / `Account.withdraw`. The lock-and-unit-of-work sequence is the part that has to be right, so it exists once and both public methods get the same concurrency guarantees. A small private callback `Protocol` (`_BalanceOperation`) types the parameter, because `Callable[...]` can't describe keyword-only arguments. See Reasoning. |
| Q9 | How can a test show the race, when in-memory storage never pauses? | **With a hand-written fake that yields to the event loop**, `YieldingUnitOfWork` (an `InMemoryUnitOfWork` whose `__aexit__` does `await asyncio.sleep(0)` before committing, the way a database round trip would). The in-memory repositories' `async def` methods never suspend, so ten "concurrent" withdrawals through the plain `bank` fixture run one after the other and pass **even without a lock**. A concurrency test that can't fail proves nothing. See Reasoning and step 5. |
| Q10 | `asyncio.gather` or `TaskGroup` for the 10 withdrawals? | **`asyncio.gather(..., return_exceptions=True)`.** Five withdrawals are *expected* to fail; a `TaskGroup` would cancel the remaining tasks at the first `InsufficientFundsError` and raise an `ExceptionGroup`. `gather` with `return_exceptions=True` collects every result or exception in call order. The other concurrency test (Q12) uses a `TaskGroup`, the guide's default, because there nothing should fail. |
| Q11 | Guard concurrency tests against hanging? | **Yes: `async with asyncio.timeout(1):`** around each concurrent act. A broken lock (never released, or one global lock) would otherwise hang the test suite instead of failing it. The bound is an upper limit, not a wait: a passing test takes milliseconds. |
| Q12 | How to prove "different accounts don't wait for each other"? | **Pause one operation inside its lock and show that another account's operation finishes meanwhile.** A second fake, `GatedUnitOfWork`, sets a `reached` event and waits for a `release` event in `__aexit__` (so it is paused while holding account A's lock). A deposit on account B, **through the same `Bank`**, must complete within `asyncio.timeout(1)` while the withdrawal on A is still pending. With one global lock, it times out. |
| Q13 | How do tests close an account before CR 14 adds `close()`? | **Through the `new_uow` fixture:** load the account, set `status = AccountStatus.CLOSED` (a plain attribute until CR 14), `update`, commit. This is arrangement through the public storage API (CR 05 Q14), the same way guide 07 §6 closes an account in a domain test. |
| Q14 | Where do the new fakes live? | **In `tests/test_bank.py`**, next to CR 05's fakes: one test file per module, and only this file uses them. CR 07 moves them to `tests/helpers.py` if its tests need them in another file (CR 05 note). |
| Q15 | Does `__repr__` change? | **No.** It shows the dependencies (CR 05 Q13). The lock registry is internal, changing state; a lock count in the repr would make the existing repr test time-dependent for no debugging gain. |

## Design

**Layer:** service (async), `src/banking/bank.py` only. No domain, repository, unit-of-work or API
change. **No change to the architecture:** the per-account `asyncio.Lock` is the design in
[architecture.md, Concurrency](../../architecture.md#concurrency) and the Key design decisions
table; this CR implements it. Module dependencies stay acyclic (`bank` adds imports of
`asyncio`, `collections`, `typing.Protocol` and `banking.transaction.Transaction`).

### `src/banking/bank.py` (modify)

```python
"""Bank: the async service that callers use to manage clients, accounts and their money."""

import asyncio
from collections import defaultdict
from typing import Final, Protocol, override
from uuid import UUID

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money
from banking.transaction import SYSTEM_USER_ID, Clock, Transaction, utc_now
from banking.unit_of_work import UnitOfWorkFactory


class _BalanceOperation(Protocol):
    """Account.deposit or Account.withdraw, called unbound: ``operation(account, money, ...)``.

    A callback protocol: Callable[...] can't describe keyword-only parameters, a __call__ can.
    """

    def __call__(
        self,
        account: Account,
        money: Money,
        /,
        *,
        client: Client,
        performed_by: UUID,
        clock: Clock,
    ) -> Transaction: ...


class Bank:
    """The bank's operations on clients, accounts and their money.

    Every method runs in its own unit of work: all of its changes are stored together, or none
    are. Returned clients and accounts are snapshots: changing one changes nothing stored; call a
    Bank method instead.

    Deposits and withdrawals on one account run one at a time (each account has an
    asyncio.Lock); operations on different accounts run concurrently. The locks live in this
    object, so use one Bank per storage, in one event loop.
    """

    def __init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        self._new_uow: Final = new_uow
        self._clock: Final = clock
        # One lock per account, created on first use (defaultdict calls asyncio.Lock() for a
        # missing key). Never shrinks: entries are tiny and accounts are never deleted.
        self._locks: Final[defaultdict[UUID, asyncio.Lock]] = defaultdict(asyncio.Lock)

    # ... CR 05 methods unchanged ...

    async def deposit(self, account_id: UUID, money: Money, *, performed_by: UUID) -> Transaction:
        """Add money to the account and return the DEPOSIT transaction.

        The new balance and the transaction are stored together, in one unit of work.
        performed_by is the user who made the deposit (SYSTEM_USER_ID until CR 11).
        The account is looked up before the money is checked, so an unknown account is
        reported first.

        Raises:
            TypeError: If account_id or performed_by is not a UUID, or money is not Money.
            ValueError: If the clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative, or the new balance would exceed
                MAX_AMOUNT.
        """
        return await self._change_balance(Account.deposit, account_id, money, performed_by)

    async def withdraw(self, account_id: UUID, money: Money, *, performed_by: UUID) -> Transaction:
        """Take money out of the account and return the WITHDRAWAL transaction.

        The balance may reach exactly zero, never below. Stored like deposit().

        Raises:
            TypeError: If account_id or performed_by is not a UUID, or money is not Money.
            ValueError: If the clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative.
            InsufficientFundsError: If money is larger than the balance.
        """
        return await self._change_balance(Account.withdraw, account_id, money, performed_by)

    async def _change_balance(
        self,
        operation: _BalanceOperation,
        account_id: UUID,
        money: Money,
        performed_by: UUID,
    ) -> Transaction:
        """Run one balance operation as a locked read-check-write in one unit of work."""
        _require_uuid(account_id, "account_id")
        _require_uuid(performed_by, "performed_by")
        # The lock encloses the whole unit of work, including its commit: context managers are
        # entered left to right and exited right to left, so the unit of work commits first and
        # only then is the lock released. Released any earlier, the next waiter could read the
        # balance before this change is committed, and one of the two updates would be lost.
        async with (
            self._lock_for(account_id),
            self._new_uow() as uow,
        ):
            account = await uow.accounts.get(account_id)  # a private copy
            # The owner, loaded each time: the transaction records the client's current name.
            client = await uow.clients.get(account.client_id)
            # Sync domain call: validates, may raise; nothing is staged yet.
            transaction = operation(
                account, money, client=client, performed_by=performed_by, clock=self._clock
            )
            await uow.accounts.update(account)
            await uow.transactions.append(transaction)
        return transaction

    def _lock_for(self, account_id: UUID) -> asyncio.Lock:
        """Return the account's lock, creating it on first use.

        Safe without a lock of its own: there is no await between the lookup and the insert,
        so no other task can run in between.
        """
        return self._locks[account_id]
```

`open_account`, `rename_client` and the read methods are unchanged (Q7). `__repr__` is unchanged
(Q15). `_require_uuid` is reused.

**One `async with`, two managers.** The parenthesised form (Python 3.10+) is the same as nesting
`async with self._lock_for(account_id):` around `async with self._new_uow() as uow:`: the first
manager listed is the outer one, entered first and exited last. ruff's `SIM117` rule (enabled in
this repo) asks for the combined form. The **order of the two managers is the
lock-encloses-commit rule**, which is why the comment says so. Java's try-with-resources closes
its resources in reverse order the same way.

**Why `Account.deposit` fits `_BalanceOperation`.** Looked up on the class, `Account.deposit` is a
plain function whose first parameter is `self`: `Account.deposit(account, money, client=...)` is
the same call as `account.deposit(money, client=...)` (guide 07 §6 already uses this in
parametrized tests). mypy checks the match where `Account.deposit` is passed as a
`_BalanceOperation`: the positional-only `account, money` (the `/`) accept any parameter names,
the keyword-only names must match, and `clock`'s default in `Account.deposit` is allowed
(confirmed by plan review 1's prototype).

### Tests: fixtures and fakes (in `tests/test_bank.py`)

```python
@pytest.fixture
async def opened_account(bank: Bank) -> Account:
    """Ann Smith's USD account, opened through ``bank`` with 100.00 USD."""
    client = await bank.create_client("Ann Smith")
    return await bank.open_account(client.id, Currency.USD, usd("100.00"))


class YieldingUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork that gives other tasks a turn before committing.

    The in-memory repositories never suspend, so without this every Bank operation runs to the
    end in one go and no race can happen. A database round trip would pause here.
    """

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # No try/finally on purpose: in a `finally`, exc_type would still be None, so a
        # cancelled operation would commit. Cancelled here, the staged changes are dropped.
        await asyncio.sleep(0)  # a yield point, not a delay: lets every other ready task run
        await super().__aexit__(exc_type, exc, traceback)


@pytest.fixture
def racing_bank(storage: InMemoryStorage) -> Bank:
    """A Bank over the test's ``storage`` whose units of work pause before committing."""
    return Bank(new_uow=lambda: YieldingUnitOfWork(storage), clock=fixed_clock)


class GatedUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork that pauses before committing until the test releases it."""

    def __init__(
        self, storage: InMemoryStorage, *, reached: asyncio.Event, release: asyncio.Event
    ) -> None:
        super().__init__(storage)
        self._reached: Final = reached
        self._release: Final = release

    @override
    async def __aexit__(self, exc_type: ..., exc: ..., traceback: ...) -> None:  # same types as above
        self._reached.set()        # tell the test: paused, holding the account's lock
        await self._release.wait()
        await super().__aexit__(exc_type, exc, traceback)


class CrashingAccountUpdates:
    """An AccountRepository that reads normally but whose update() always fails."""

    def __init__(self, inner: AccountRepository) -> None:
        self._inner: Final = inner

    async def add(self, account: Account) -> None:
        await self._inner.add(account)

    async def get(self, account_id: UUID) -> Account:
        return await self._inner.get(account_id)

    async def update(self, account: Account) -> None:
        raise SimulatedCrashError

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return await self._inner.list_by_client(client_id)


class CrashingAccountUpdatesUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account updates fail (reads still work)."""

    @property
    @override
    def accounts(self) -> AccountRepository:  # Protocol type: mypy checks the fake
        return CrashingAccountUpdates(super().accounts)
```

CR 05's `CrashingAccounts` can't be reused for the second atomicity test: its `get` raises too,
so the operation would fail before anything is staged. `CrashingLedgerUnitOfWork` **is** reused
as it is. `super().accounts` calls the parent's property getter, so the wrapper reads the real
staged-plus-committed view.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/bank.py` | **Modified.** `_BalanceOperation` Protocol; `Bank._locks`; `deposit`, `withdraw`, `_change_balance` (one parenthesised `async with` of the lock and the unit of work), `_lock_for`; module and class docstrings. |
| `tests/test_bank.py` | **Modified.** `opened_account` (async fixture), `racing_bank` fixture, fakes `YieldingUnitOfWork`, `GatedUnitOfWork`, `CrashingAccountUpdates`, `CrashingAccountUpdatesUnitOfWork`; the tests in the Test plan. New imports: `asyncio`, `Awaitable` / `Callable` from `collections.abc`, `Counter`, `TracebackType`, `Final`, the four domain errors. `units = iter([...])` is left to inference, so `Iterator` is not imported (an unused import would fail ruff `F401`). |
| `docs/project/architecture.md` | **Modified.** Status line (CR 06 implemented). **CR 05 details:** replace "No locks yet" with "`open_account` and `rename_client` take no lock (why: Q7)"; extend the **"ID type guards"** bullet: `performed_by` is guarded too (nothing downstream checks it, Q5), and the guards run before the lock, so the registry is only ever keyed by `UUID`s. **Concurrency section:** "operations on different accounts run **concurrently**" (not "in parallel": one event loop interleaves them, guide 08 §1), and a "Details (implemented in `bank.py`, CR 06)" list: registry (`defaultdict`, created on first use, never shrinks, Q3 / Q4); one `async with` of the lock then the unit of work, so the commit happens before the release; check order (Q6); `performed_by` keyword-only and required (Q1); the owner loaded per operation; locks live in the `Bank`, so one `Bank` per storage and per event loop; `asyncio.Lock` is not reentrant, so a `Bank` method must never call another lock-taking method while holding a lock (CR 07); tests inject a yielding unit of work because in-memory storage never suspends (Q9). **Storage section:** "CR 06's per-account lock prevents that lost update" (present tense). |
| `docs/python-guide/08-async.md` | **Modified.** §2: `await bank.deposit(account_id, money, performed_by=user_id)` in both the DON'T and DO lines; drop "arrives in CR 06". §5: the DON'T / DO `withdraw` examples use the keyword-only signature and drop "illustrative"; the DO example shows the real combined form, `async with (self._lock_for(account_id), self._new_uow() as uow):`, says the real code is `Bank._change_balance` in [`bank.py`](../../src/banking/bank.py), and adds one sentence: "one `async with` with two managers is the same as nesting them; the first one listed is the outer one, so it is released last (Java's try-with-resources also closes in reverse order)". Add after the DO bullets: (a) the lock registry, `defaultdict(asyncio.Lock)` with no `await` between lookup and insert (Java: `ConcurrentHashMap.computeIfAbsent`, unnecessary here because only one task runs at a time); (b) **DON'T** re-acquire a lock you hold: `asyncio.Lock` is not reentrant (unlike Java's `ReentrantLock`; the §1 table row stays, with "not reentrant" added). §9: replace the "Illustrative until CR 06" tests with the real `test_concurrent_withdrawals_on_one_account_cannot_overdraw` (shortened), the `YieldingUnitOfWork` fake, and a paragraph "**A race test needs a place to race**": in-memory storage never suspends, so the plain test passes without a lock; `await asyncio.sleep(0)` is a yield point, not a delay (it doesn't break the "no real delays" DON'T); check that the test fails when the lock is removed. Add one sentence on what the lost update looks like: without the lock, all ten 20.00 withdrawals from 100.00 succeed, the balance ends at 80.00 and the ledger has 11 entries, so the ledger no longer adds up to the balance. Explain `gather(return_exceptions=True)` versus `TaskGroup` (Q10) and `asyncio.timeout` as a hang guard (Q11). Replace the "A fixture may be `async def`" comment with a pointer to the real `opened_account` fixture. Copy snippets from the formatted code, not from this plan. |
| `docs/python-guide/07-testing.md` | **Modified.** §10: extend "**DO** test concurrency explicitly" with "and make sure the race can happen: inject a yield point (`YieldingUnitOfWork` in [`tests/test_bank.py`](../../tests/test_bank.py)) and check that the test fails without the lock"; mention the async `opened_account` fixture (a fixture may be `async def` when its setup awaits). |
| `docs/python-guide/06-pythonic-practices.md` | **Modified.** §5: one short paragraph on **callback protocols**: a `Protocol` with `__call__` types a function parameter when `Callable[...]` is too weak (keyword-only arguments), with `_BalanceOperation` in `bank.py` as the example and the unbound-method call `Account.deposit(account, money, ...)`. |

`CLAUDE.md`, `09-fastapi.md` and `tests/conftest.py` need no change. No new public names, so
`banking/__init__.py` and `tests/test_package.py` are unchanged.

## Implementation steps

Each step: write the named tests, watch them fail, implement, run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` after steps 2, 4, 6 and 8. Read the test-writing notes in the
Test plan first.

1. **`deposit`, no lock yet.** Add the `opened_account` fixture. Tests:
   `test_deposit_returns_transaction_and_increases_balance`,
   `test_deposit_records_clients_current_name`. Implement `_BalanceOperation`, `deposit` and
   `_change_balance` with a plain `async with self._new_uow() as uow:` (no lock: it arrives in
   step 5, when a failing test asks for it, and turns the block into the two-manager form).
2. **`withdraw`.** `test_withdraw_returns_transaction_and_decreases_balance`,
   `test_withdraw_entire_balance_leaves_zero`, `test_operation_appends_returned_transaction_to_ledger`
   (parametrized over both). Implement `withdraw`.
3. **Errors and guards.** `test_operation_with_invalid_money_raises_and_stores_nothing`,
   `test_operation_on_closed_account_raises_and_stores_nothing`,
   `test_operation_on_unknown_account_raises_account_not_found`,
   `test_operation_with_string_account_id_raises_type_error`,
   `test_operation_with_string_performed_by_raises_type_error`. The first three should pass at
   once (the domain already raises); the guard tests need the two `_require_uuid` calls. Check
   each guard test fails with its guard line commented out.
4. **One unit of work.** Add `CrashingAccountUpdates` / `CrashingAccountUpdatesUnitOfWork`.
   `test_operation_stores_nothing_when_ledger_write_fails` (reuses `CrashingLedgerUnitOfWork`),
   `test_operation_stores_no_ledger_entry_when_account_write_fails`. They should pass at once;
   prove they bite with two throwaway mutations, each reverted:
   - **A:** `update` in one unit of work, `append` in a second. Expect the ledger-crash test to fail.
   - **B:** `append` in one unit of work, `update` in a second. Expect the account-crash test to fail.
5. **The lock (the learning goal: see the race, then fix it).** Add `YieldingUnitOfWork` and
   `racing_bank`. Write `test_concurrent_withdrawals_on_one_account_cannot_overdraw` and
   `test_concurrent_deposits_on_one_account_lose_no_update`.
   - First, run the withdrawal test once with `bank` instead of `racing_bank` (a throwaway edit):
     it **passes without a lock**, because nothing yields. Revert.
   - With `racing_bank`, both tests **fail** without a lock: all ten withdrawals succeed, the
     balance is 80.00 and the ledger has 11 entries (200.00 paid out of 100.00); the deposits end
     at 110.00 instead of 200.00.
   - Add `_locks` and `_lock_for`, and turn the block into
     `async with (self._lock_for(account_id), self._new_uow() as uow):`; both pass.
   - **Mutation C:** swap the two context managers (`self._new_uow() as uow` first, the lock
     second), so the commit happens after the release. Expect both tests to fail. Revert.

   Report all four results so the scribe can record them.
6. **Different accounts run concurrently.** Add `GatedUnitOfWork`.
   `test_operation_on_another_account_does_not_wait_for_a_locked_account`. It should pass with
   per-account locks. **Mutation D:** make `_lock_for` return one shared lock (e.g. always
   `self._locks[SYSTEM_USER_ID]`); expect a `TimeoutError` failure. Revert and report.
7. **Docstrings.** Module and class docstrings of `bank.py` as in Design.
8. **Docs.** `architecture.md`, then guide pages 08, 07 and 06 as in Changes by file; snippets
   must match the real (formatted) code. Final run: `pytest --cov=banking`, `ruff check .`,
   `ruff format --check .`, `mypy`, and once `mypy --no-incremental`.

## Test plan

| Acceptance criterion | Test(s) in `tests/test_bank.py` |
| --- | --- |
| `deposit` / `withdraw` update the balance and append the returned `Transaction` to the ledger in one unit of work; both return the transaction | `test_deposit_returns_transaction_and_increases_balance`, `test_withdraw_returns_transaction_and_decreases_balance`, `test_withdraw_entire_balance_leaves_zero`, `test_operation_appends_returned_transaction_to_ledger`, `test_deposit_records_clients_current_name`, `test_operation_stores_nothing_when_ledger_write_fails`, `test_operation_stores_no_ledger_entry_when_account_write_fails` |
| All CR 03 domain errors propagate unchanged; on error nothing is stored | `test_operation_with_invalid_money_raises_and_stores_nothing` (invalid amount, above maximum, currency mismatch, insufficient funds), `test_operation_on_closed_account_raises_and_stores_nothing`, `test_operation_on_unknown_account_raises_account_not_found` |
| Each account has its own `asyncio.Lock`; the whole read-check-write runs inside it | `test_concurrent_withdrawals_on_one_account_cannot_overdraw`, `test_concurrent_deposits_on_one_account_lose_no_update` (with mutation C in step 5: the commit must be inside the lock) |
| 10 concurrent withdrawals, account affords 5: exactly 5 succeed, 5 raise `InsufficientFundsError`, final balance 0 | `test_concurrent_withdrawals_on_one_account_cannot_overdraw` |
| Operations on different accounts don't wait for each other | `test_operation_on_another_account_does_not_wait_for_a_locked_account` (with mutation D in step 6) |
| (Q5) ID type guards | `test_operation_with_string_account_id_raises_type_error`, `test_operation_with_string_performed_by_raises_type_error` |

**Test details** (all async; "both operations" means `@pytest.mark.parametrize("operation",
[Bank.deposit, Bank.withdraw], ids=["deposit", "withdraw"])` with
`operation: Callable[..., Awaitable[Transaction]]`, called as
`await operation(bank, opened_account.id, money, performed_by=SYSTEM_USER_ID)`, the async twin
of guide 07 §6's unbound-method parametrize):

- `test_deposit_returns_transaction_and_increases_balance`: `user_id = uuid4()` in Arrange (a
  value that isn't `SYSTEM_USER_ID`, so the test proves `performed_by` is passed through);
  deposit `usd("50.00")`. The transaction has `type is TransactionType.DEPOSIT`,
  `amount == usd("50.00")`, `balance_after == usd("150.00")`, `account_id`, `client_id`,
  `client_name == "Ann Smith"`, `performed_by == user_id`, `timestamp == FIXED_TIME` (the
  injected clock, CR 03 risk). `(await bank.get_account(opened_account.id)).balance ==
  usd("150.00")`.
- `test_withdraw_returns_transaction_and_decreases_balance`: the same shape, `usd("30.00")`,
  `WITHDRAWAL`, `balance_after == usd("70.00")`, stored balance `usd("70.00")`.
- `test_withdraw_entire_balance_leaves_zero`: `usd("100.00")`; stored balance `usd("0.00")`
  (the boundary: "exactly the balance").
- `test_operation_appends_returned_transaction_to_ledger` (both operations, `usd("10.00")`): read
  the ledger through `new_uow`; `len(ledger) == 2` and `ledger[-1] == transaction`.
  `Transaction` is a frozen dataclass with value equality, so `==` is right here (unlike
  entities).
- `test_deposit_records_clients_current_name`: `bank.rename_client(opened_account.client_id,
  "Ann Jones")`, then deposit; `transaction.client_name == "Ann Jones"` (the client is loaded per
  operation).
- `test_operation_with_invalid_money_raises_and_stores_nothing`: parametrized over
  `(operation, money, error, message)` with ids, every message wrapped in `re.escape(...)`
  (all confirmed by plan review 1's prototype):

  | id | operation | money | error | message |
  | --- | --- | --- | --- | --- |
  | `deposit-zero` | `Bank.deposit` | `usd("0.00")` | `InvalidAmountError` | `Invalid amount 0.00 USD: must be positive` |
  | `withdraw-negative` | `Bank.withdraw` | `usd("-5.00")` | `InvalidAmountError` | `Invalid amount -5.00 USD: must be positive` |
  | `deposit-above-maximum` | `Bank.deposit` | `usd("999999999999999.99")` | `InvalidAmountError` | `Invalid amount 1000000000000099.99: exceeds the maximum of 999999999999999.99` |
  | `deposit-other-currency` | `Bank.deposit` | `Money(Decimal("10.00"), Currency.EUR)` | `CurrencyMismatchError` | `Currency mismatch: cannot combine USD with EUR` |
  | `withdraw-other-currency` | `Bank.withdraw` | the same | `CurrencyMismatchError` | the same |
  | `withdraw-more-than-balance` | `Bank.withdraw` | `usd("100.01")` | `InsufficientFundsError` | `Insufficient funds: requested 100.01 USD, balance is 100.00 USD` |

  After the `with` block: the stored balance is still `usd("100.00")` and the ledger (via
  `new_uow`) has one entry, the opening deposit. Matching the full message is what "propagate
  unchanged" means here: `Bank` neither wraps nor rewords the domain error.
- `test_operation_on_closed_account_raises_and_stores_nothing` (both operations): close the
  account through `new_uow` (Q13); `pytest.raises(AccountClosedError,
  match=re.escape(f"Account {opened_account.id} is closed"))`; then the ledger still has one
  entry and the stored balance is `usd("100.00")`.
- `test_operation_on_unknown_account_raises_account_not_found` (both operations): `unknown_id =
  uuid4()`, `match=re.escape(f"Account {unknown_id} not found")`.
- `test_operation_with_string_account_id_raises_type_error` (both operations):
  `str(opened_account.id)`, `match=re.escape("account_id must be a UUID, not str")`.
- `test_operation_with_string_performed_by_raises_type_error` (both operations):
  `performed_by=str(SYSTEM_USER_ID)`, `match=re.escape("performed_by must be a UUID, not str")`;
  then the ledger has one entry. The `operation` parameter is `Callable[..., ...]`, so no
  `type: ignore` is needed for the wrong types (and one would fail `warn_unused_ignores`).
- `test_operation_stores_nothing_when_ledger_write_fails` (both operations): `crashing_bank =
  Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage), clock=fixed_clock)`;
  `pytest.raises(SimulatedCrashError)` around the operation with `usd("10.00")`; then
  `(await bank.get_account(opened_account.id)).balance == usd("100.00")` (catches mutation A).
- `test_operation_stores_no_ledger_entry_when_account_write_fails` (both operations): the same with
  `CrashingAccountUpdatesUnitOfWork`; then the ledger via `new_uow` has exactly one entry
  (catches mutation B). Unlike CR 05's equivalent, the account ID is known, so no `repr(storage)`
  exception is needed.
- `test_concurrent_withdrawals_on_one_account_cannot_overdraw` (AC 4; uses `racing_bank`):

  ```python
  async with asyncio.timeout(1):
      results = await asyncio.gather(
          *(
              racing_bank.withdraw(opened_account.id, usd("20.00"), performed_by=SYSTEM_USER_ID)
              for _ in range(10)
          ),
          return_exceptions=True,
      )

  assert Counter(type(result) for result in results) == {
      Transaction: 5,
      InsufficientFundsError: 5,
  }
  assert (await bank.get_account(opened_account.id)).balance == usd("0.00")
  ```

  plus the ledger via `new_uow`: `Counter(t.type for t in ledger) == {TransactionType.DEPOSIT: 1,
  TransactionType.WITHDRAWAL: 5}`. `Counter` compares like a dict, so the assertion reads as the
  acceptance criterion; the ledger assertion catches a lost update independently of the balance
  (without the lock it finds 10 withdrawals). The generator builds ten identical calls; it is
  input construction, not test logic (no branching), and beats ten copied lines.
- `test_concurrent_deposits_on_one_account_lose_no_update` (uses `racing_bank`): ten concurrent
  `usd("10.00")` deposits under `asyncio.timeout(1)` with `asyncio.gather` (no
  `return_exceptions`: none may fail); the stored balance is `usd("200.00")` and the ledger has 11
  entries.
- `test_operation_on_another_account_does_not_wait_for_a_locked_account` (AC 5): open a second
  account (`usd("100.00")`) for the same client with `bank`. Build
  `units = iter([GatedUnitOfWork(storage, reached=reached, release=release), InMemoryUnitOfWork(storage)])`
  and `gated_bank = Bank(new_uow=lambda: next(units), clock=fixed_clock)`: the first operation
  gets the gated unit of work, the second a normal one (each `Bank` operation opens exactly one).
  **Both operations go through `gated_bank`**, with a comment saying why: a second `Bank` has its
  own lock registry and would never wait, even with one global lock, so the test would prove
  nothing. Then:

  ```python
  async with asyncio.TaskGroup() as tg:
      paused = tg.create_task(
          gated_bank.withdraw(first.id, usd("10.00"), performed_by=SYSTEM_USER_ID)
      )
      async with asyncio.timeout(1):
          await reached.wait()                 # the withdrawal holds first's lock, paused
          # The same Bank: a second one would have its own locks and never wait anyway.
          await gated_bank.deposit(second.id, usd("10.00"), performed_by=SYSTEM_USER_ID)
      assert not paused.done()                 # it really was still holding the lock
      release.set()

  assert (await bank.get_account(first.id)).balance == usd("90.00")
  assert (await bank.get_account(second.id)).balance == usd("110.00")
  ```

  With one global lock the deposit waits for the paused withdrawal, the timeout fires, and the
  test fails (mutation D). The `reached` event makes the test independent of how many scheduler
  turns the first task needs to reach the pause.

**Test-writing notes for the developer (lessons from CR 01 to 05 reviews):**

- **One statement inside `pytest.raises` (ruff `PT012`).** Arrange before the `with`, check
  "nothing stored" after it.
- **`match=` is a regex:** always `re.escape(...)`, with the full message.
- **mypy strict checks `tests/`.** Annotate fixtures and parametrize arguments
  (`operation: Callable[..., Awaitable[Transaction]]`, `error: type[BankingError]`). An async
  fixture is annotated with what it *returns* (`-> Account`), not a coroutine type.
- **Compare entities by fields, transactions by value:** `Account` / `Client` by `id` and fields;
  a `Transaction` may be compared with `==`.
- **Assert through public APIs:** `Bank` methods, or `new_uow` for the ledger (CR 05 Q14).
- **No `if` / `for` statements in test bodies;** generator expressions that build inputs or extract
  values for one assertion are fine.
- **The fakes are arrangement.** Keep them minimal; `GatedUnitOfWork` and `YieldingUnitOfWork`
  override only `__aexit__`, with the full `__aexit__` signature and `@override`. Don't wrap their
  `await`s in `try` / `finally` (see the comment in `YieldingUnitOfWork`).

## Standards that apply

- [08 §1 mental model](../../../python-guide/08-async.md#1-the-mental-model) and
  [08 §5 shared state and locks](../../../python-guide/08-async.md#5-shared-state-and-locks): a
  task pauses only at an `await` that suspends; the lock encloses the whole read-check-write.
- [08 §3 running things concurrently](../../../python-guide/08-async.md#3-running-things-concurrently):
  `gather(return_exceptions=True)` versus `TaskGroup`.
- [08 §4 timeouts](../../../python-guide/08-async.md#4-timeouts-and-cancellation): `asyncio.timeout`
  as a hang guard.
- [08 §6 never block the loop](../../../python-guide/08-async.md#6-never-block-the-event-loop):
  `asyncio.Lock`, never `threading.Lock`.
- [08 §7 async context managers](../../../python-guide/08-async.md#7-async-context-managers-and-iterators):
  one `async with` with two managers, exited in reverse order.
- [08 §9 testing async code](../../../python-guide/08-async.md#9-testing-async-code): no real
  delays; `sleep(0)` is a yield point.
- [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  a callback protocol; [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions):
  domain errors propagate unchanged; [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing):
  `Final`, `@override`, keyword-only same-typed parameters.
- [07 §5 pytest.raises](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises),
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste),
  [07 §7 test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles),
  [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests).

## Reasoning: why this approach

**The service stays thin; the domain already has every rule.** `Account.deposit` and
`Account.withdraw` (CR 03) validate everything and return the `Transaction`, and they check
*before* changing the balance. So `Bank` adds only what a domain object can't know: where the
account and its owner are stored, that the balance and the ledger entry must be stored together,
and that two operations on one account must not interleave. No error handling is needed in
`Bank`: an exception from the domain leaves the `async with` block, the unit of work discards
(nothing was staged anyway), the lock is released, and the caller gets the original error. That
is what "propagate unchanged" means, and why there is no `try` in the design.

**Why a lock at all, in a single-threaded program.** asyncio runs one task at a time, and a task
only gives up control at an `await` that actually suspends. A withdrawal is a read-check-write:
load the balance, check it covers the amount, store the new balance. If the task pauses anywhere
between the read and the commit (a database round trip would), a second withdrawal reads the
same old balance, also passes the check, and the last commit wins: a **lost update** (guide 08 §5
works through the numbers). The unit of work makes each operation all-or-nothing, but does
nothing about two operations overwriting each other. In Java you'd reach for `synchronized` or a
`ReentrantLock`; here it is `asyncio.Lock`, which suspends the waiting *task* instead of
blocking the thread (a `threading.Lock` would freeze the whole event loop).

**Why the lock encloses the commit (CR 04 Q15).** The commit is the unit of work's `__aexit__`.
With the lock **listed first** in the `async with`, the managers exit in reverse order: commit,
then release. The other way round, the next waiter could read the committed storage before this
change reaches it. Mutation C in step 5 (swapping the two managers) proves the tests catch that.
Using one parenthesised `async with` rather than two nested ones is what ruff's `SIM117` asks for;
silencing it with `# noqa` would work, but would teach readers to switch the linter off where the
idiomatic form says the same thing.

**One lock per account, created on first use (Q3).** One global lock would be correct but would
make every account wait for every other one (the request's last criterion forbids that). A
`defaultdict(asyncio.Lock)` creates a lock the first time an account ID is looked up, so the
`Bank` doesn't need to know which accounts exist, and accounts opened by another `Bank`
over the same storage (the tests' crashing banks) still get a lock. Java developers will expect
`ConcurrentHashMap.computeIfAbsent` here; it isn't needed, because `self._locks[account_id]` has
no `await` in it, so no other task can run between "not there" and "inserted". That one-liner is
the whole point of `_lock_for`: it names the concept and is the seam CR 07 uses to take two locks
in sorted order.

**Why the locks live in `Bank`, and what that implies.** The lock protects *this process's* view
of the storage, and `Bank` is the one object every caller goes through (CR 09 creates exactly one
in the `lifespan`). Two `Bank` objects over the same storage would have separate locks and could
race each other; the class docstring says "one `Bank` per storage". The same limit applies across
processes, which is why the owner chose a single server instance (request notes; multi-instance
safety is out of scope now that CR 16 is dropped).

**`performed_by` keyword-only and required (Q1).** Both IDs are `UUID`s, so
`deposit(user_id, money, account_id)` would type-check. Python's bare `*` forces
`performed_by=...` at every call site, the same choice as `Bank(*, new_uow, clock)` (CR 05) and
`Account.deposit(..., *, performed_by)` (CR 03). In Java you'd introduce a value type
(`UserId`) to get the same safety; in Python a keyword-only argument is the lighter idiom. No
default, so CR 11 can't miss a call site.

**One private helper, typed with a callback protocol (Q8).** `deposit` and `withdraw` differ only
in which `Account` method they call. Writing the lock-and-UoW sequence twice would mean two places
to keep the lock-ordering rule right; one `_change_balance` means the concurrency tests prove it
for both. Passing the unbound method `Account.deposit` is idiomatic Python: a method looked up on
the class is a plain function taking `self` first. The parameter's type can't be
`Callable[[Account, Money], Transaction]`, because the call also passes keyword-only arguments,
which `Callable` can't express; a `Protocol` with `__call__` (a "callback protocol",
[PEP 544](https://peps.python.org/pep-0544/#callback-protocols)) can, and mypy checks both
`Account.deposit` and `Account.withdraw` against it. It is private: it describes a parameter of a
private method, not a public interface, and it has two implementations, so it is not a
one-implementation interface.

**A race test needs a place to race (Q9).** This is the most important testing point in this CR.
The in-memory repositories are `async def` but never suspend (no `await` inside them actually
waits), and `asyncio.Lock.acquire()` on a free lock returns without suspending either. So
`asyncio.gather` of ten withdrawals through the plain storage runs them strictly one after the
other, and the AC test would **pass with no lock at all** (confirmed by plan review 1). The plan
makes that visible (step 5, first bullet) and then injects `YieldingUnitOfWork`, whose
`await asyncio.sleep(0)` before the commit is exactly where a real database would pause.
`sleep(0)` is not a delay: it hands control to every other ready task once and comes back, so
the test stays fast and deterministic. The architecture page's "Honest note" (in-memory storage
never really waits) is why this is needed. The fake deliberately has no `try` / `finally`: in a
`finally`, `exc_type` would still be `None`, so a cancelled operation would commit; as written,
a cancellation drops the staged changes, as a dropped database connection would.

**Proving "don't wait for each other" (Q12).** "Doesn't wait" is shown by holding one account's
lock indefinitely and observing that another account's operation, **through the same `Bank`**,
still completes. The gate holds the first operation inside its lock until the test releases it;
the `reached` event avoids guessing how many scheduler turns the task needs;
`assert not paused.done()` proves the overlap really happened; and `asyncio.timeout(1)` turns the
failure mode (waiting forever) into a test failure. Timing-based tests ("two operations take
less than 2 × the time of one") would be flaky and need real delays.

**`gather` here, `TaskGroup` there (Q10).** The guide prefers `TaskGroup`, and the "different
accounts" test uses it. But a `TaskGroup` treats any failing task as a reason to cancel the
others, and in the AC test five failures are the expected outcome. `asyncio.gather(...,
return_exceptions=True)` is the right tool when failures are results.

**Proportionality.** No locks on client operations (Q7), no lock cleanup (Q4), no new exception,
no new public name, no `__repr__` change, no `__slots__` on `Bank`. The new code in `bank.py` is
two short public methods, one helper, one one-line lock accessor and a ten-line Protocol.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Positional `performed_by`, as the request writes it | Literal match with the request | Two `UUID`s swap silently; inconsistent with `Bank(*, ...)` and `Account.deposit(..., *, performed_by)` | Keyword-only (Q1) |
| `performed_by: UUID = SYSTEM_USER_ID` | Shorter calls before CR 11 | CR 11 routes could forget to pass the user and mypy wouldn't notice | Required (Q1) |
| One global `asyncio.Lock` | Simplest; trivially no deadlock | Every account waits for every other; violates the last AC | Per-account locks |
| Locks created in `open_account` | No lock for unknown IDs | Accounts opened by another `Bank` (or already in storage) would have no lock; a `KeyError` path to handle | Created on first use (Q3) |
| `dict` + `setdefault(account_id, asyncio.Lock())` | No `defaultdict` import | Builds (and throws away) a new `Lock` on every call | `defaultdict` |
| `weakref.WeakValueDictionary` of locks | Unused locks disappear | Subtle (a lock vanishes between two uses; correctness then depends on who holds a reference); the saving is a few bytes per account | Plain registry; growth noted for CR 10 (Q4) |
| Remove a lock when its operation ends | Bounded registry | A waiting task may hold the removed lock while a new caller creates a second one: two tasks in the "same" critical section | Never removed (Q4) |
| Two nested `async with` statements (revision 1) | Each manager on its own line | Fails ruff `SIM117` (plan review 1, M1) | One parenthesised `async with`, lock listed first |
| Nested form with `# noqa: SIM117` | Keeps revision 1's shape | Teaches silencing the linter where the idiomatic form exists | Combined form |
| Unit of work listed first, lock second | Looks equivalent | Commit runs after the release; the next waiter can read stale data | Lock first (mutation C proves it) |
| `deposit` and `withdraw` each with their own copy of the lock + UoW block | No Protocol; each method reads top to bottom | The lock-ordering rule in two places; a fix in one could miss the other | Shared `_change_balance` (Q8) |
| Helper typed `Callable[..., Transaction]` | No Protocol class | mypy no longer checks the arguments passed to `operation` | Callback protocol (Q8) |
| Pass a lambda / closure to the helper | Fully typed with `Callable[[Account, Client], Transaction]` | Long lambdas at both call sites; harder to read than `Account.deposit` | Unbound method (Q8) |
| Concurrency test against the plain in-memory storage | No fake | Passes without a lock: proves nothing | `YieldingUnitOfWork` (Q9) |
| Yield inside the repositories' `get` instead of before the commit | Closer to "a slow read" | Doesn't catch mutation C (commit after release); a wrapper per repository | Yield in `__aexit__` (catches both) |
| Add `await asyncio.sleep(0)` to the production in-memory repositories | Tests need no fake | Changes production code to serve tests; slows every call | Test-only fake |
| `TaskGroup` for the 10 withdrawals | The guide's default | Cancels siblings at the first expected failure; raises an `ExceptionGroup` | `gather(return_exceptions=True)` (Q10) |
| Timing-based "different accounts" test | No gate fake | Needs real delays; flaky | Gate with events (Q12) |
| `pytest-timeout` for hang protection | Covers every test | A new dependency for three tests | `asyncio.timeout` (Q11) |
| Mock `asyncio.Lock` and assert it was acquired | Short | Tests how, not what; 07 §7 prefers fakes | Behavioural concurrency tests |

## Risks

- **mypy and `_BalanceOperation`.** Plan review 1's prototype confirmed that mypy strict accepts
  `Account.deposit` / `Account.withdraw` as a `_BalanceOperation`. If a future mypy version
  disagrees, fall back to two explicit methods with the shared block duplicated, note the
  deviation, and keep the concurrency tests parametrized over both.
- **Two `Bank` objects over one storage don't share locks.** Production creates one (CR 09
  `lifespan`); the tests' extra banks (`crashing_bank`, `racing_bank`, `gated_bank`) are used one
  at a time, never concurrently with `bank`. Documented in the class docstring and architecture.
  The "different accounts" test sends both operations through `gated_bank` for this reason.
- **A `Bank` used from two event loops.** An `asyncio.Lock` is tied to the loop that first waits
  on it, and fails if later contended in another one. pytest-asyncio gives each test a new loop
  *and* a new `Bank` (function-scoped fixtures), and the app has one loop. Covered by "one `Bank`
  per storage, in one event loop" in the docstring.
- **Registry growth from unknown IDs** (Q4): harmless until CR 10 exposes the routes; recorded
  below.
- **Lock not reentrant.** A future `Bank` method that holds an account's lock and then calls
  `deposit` on the same account deadlocks. CR 07 must call `Account` methods directly inside its
  own locked block, never `self.deposit` / `self.withdraw`. Recorded below and in architecture.md.
- **The test fakes assume one unit of work per operation** (`GatedUnitOfWork` via `next(units)`).
  If a later change opens a second unit of work, `next()` raises inside the coroutine, which turns
  into a loud `RuntimeError` (PEP 479), not a silent pass.
- **A cancellation at `YieldingUnitOfWork`'s `await asyncio.sleep(0)` skips the parent's
  `__aexit__`.** That is the intended behaviour (the staged changes are dropped, as with a lost
  connection), and the unit of work is thrown away after one operation. Don't "fix" it with
  `try` / `finally`: there `exc_type` is still `None`, so a cancelled operation would commit
  (plan review 1, N2).

### Notes for later CRs (not acted on here)

- **CR 07 (transfers):** take both accounts' locks through `_lock_for`, in `sorted()` order of the
  two `UUID`s (they are orderable), in one parenthesised `async with` (lock, lock, unit of work)
  or with `contextlib.AsyncExitStack`. Check `SameAccountTransferError` **before** taking locks:
  the same lock twice would deadlock (not reentrant). Call `Account` methods inside the locked
  block, never `self.withdraw` / `self.deposit`. Use a keyword-only `performed_by` (its request
  also writes it positionally). Reuse `YieldingUnitOfWork` for the A→B / B→A deadlock test
  (without a yield point, the in-memory storage can't deadlock either, so the test would prove
  nothing), and the fail-each-write fakes. Move the fakes to `tests/helpers.py` if a second test
  file needs them. Guard every ID it uses itself, `performed_by` included (architecture.md, ID
  type guards).
- **CR 08 (statements):** reads need no lock: each unit of work sees committed data, and a commit
  is applied with no `await` in between, so a reader never sees half an operation.
- **CR 10 (API):** routes pass `performed_by=`; decide on Q4 (for example, look the account up in a
  read-only unit of work before taking its lock, so random IDs don't grow the registry). Map
  `TypeError` from a non-`UUID` path parameter by declaring IDs as `UUID` (CR 05 note).
- **CR 11:** pass the logged-in user as `performed_by`; the signature already requires it.
- **CR 12 (idempotency), an open question for its architect:** two concurrent requests with the
  same key must perform the operation at most once. Either a per-key `asyncio.Lock` in the
  idempotency layer, or pass the key into `Bank` and check it inside the account lock. Choose and
  justify (CR 12 places idempotency in a dependency or middleware with its own store, outside
  `Bank`).
- **CR 14 (closing):** `close_account` is a read-check-write (balance must be zero) and must take
  the account's lock; closing a client takes the locks of all its accounts in sorted ID order.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying CR 05's notes for CR 06 (lock registry, `_lock_for`, lock around the whole UoW block, ID guard, one `performed_by` style), CR 04 Q15 and CR 03's "load the client per operation" and clock risks. The request's CR 16 note is out of scope (CR 16 dropped on 2026-12-13). |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | **M1:** `_change_balance` uses one parenthesised `async with (self._lock_for(account_id), self._new_uow() as uow):` (ruff `SIM117`), with a comment on the reverse exit order and a Design paragraph; step 1 starts with a plain `async with self._new_uow() as uow:`, step 5 turns it into the two-manager form; mutation C is now "swap the two managers"; guide 08 §5 shows the combined form plus the "first listed is outer" sentence; Reasoning says "lock listed first"; two Alternatives rows (nested form, `# noqa`). **S2:** architecture.md row extends the CR 05 "ID type guards" bullet (`performed_by` guarded, before the lock). **Nice to know:** one-line `withdraw` signature (N1); no `try` / `finally` comment in `YieldingUnitOfWork`, with Risks and Reasoning reworded (N2); `Iterator` import dropped, `units` inferred (N3); comment and note that `gated_bank` serves both operations (N4); "concurrently", not "in parallel", in architecture.md (N5); CR 12 note rephrased as an open question (N6); the 11-ledger-entries illustration in step 5 and guide 08 §9 (N7). mypy Risk now cites the prototype's confirmation. Design otherwise unchanged. |
