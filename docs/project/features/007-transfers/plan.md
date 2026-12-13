# Plan for CR-007: Transfers between accounts

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds money transfers between two accounts of the bank:

- `await bank.transfer(from_account_id, to_account_id, money, performed_by=..., title=None)`
  moves `money` from the sender to the receiver. Both must be open and in the same currency; the
  receiver may belong to any client.
- **Double entry:** the transfer writes two ledger entries, a `TRANSFER_OUT` on the sender and a
  `TRANSFER_IN` on the receiver. They share one `transfer_id` and the optional `title` (at most
  140 characters). `TransactionType.TRANSFER_OUT` / `TRANSFER_IN` and the `transfer_id` / `title`
  fields already exist on `Transaction` (CR 03 reserved them).
- **Atomicity:** both balance changes and both ledger entries are staged in **one** unit of work.
  If anything fails, nothing is stored. A test forces a failure at each of the four writes in
  turn, the second included.
- **Errors:** `CurrencyMismatchError` (different currencies), a new `SameAccountTransferError`
  (sender is the receiver), `AccountClosedError` (either side closed), `InsufficientFundsError`.
- **Deadlock freedom:** the transfer holds both accounts' `asyncio.Lock`s, taken in sorted
  account-ID order. A test runs many A→B and B→A transfers concurrently under
  `asyncio.timeout`.

Earlier notes that this plan picks up:

- **CR 06 "Notes for later CRs" / follow-up 6:** take both locks through `_lock_for`, in
  `sorted()` order, in one parenthesised `async with` (lock, lock, unit of work). Check
  `SameAccountTransferError` **before** taking locks, because the same lock twice would deadlock
  (`asyncio.Lock` is not reentrant). Call `Account` methods inside the locked block, never
  `self.withdraw` / `self.deposit`. Keyword-only `performed_by`. Reuse `YieldingUnitOfWork` for
  the deadlock test (without a yield point the in-memory storage can't deadlock, so the test
  would prove nothing). Guard every ID with `_require_uuid`.
- **CR 05 note / follow-up 3:** reuse the failing-fake technique and **fail each write in
  turn**; move the fakes to `tests/helpers.py` only if a second test file needs them.
- **CR 06 follow-up 4 (lock registry growth for unknown IDs):** a transfer with an unknown ID
  leaves an unused lock behind too. Still CR 10's decision; nothing changes here.

**CR 16 is out of scope:** the owner dropped it, the app stays in-memory and single-instance, and
this plan plans nothing for a database.

Out of scope (from the request): currency exchange, transfers to other banks, reversal. Also not
here: reading statements (CR 08), the `/transfers` route (CR 10), who may transfer from which
account (CR 11), idempotency (CR 12).

## Open questions

The owner pre-approved plans on autopilot; each default below is what the plan uses.

> **For the owner: `performed_by` is keyword-only, while the request writes it positionally.**
> Same decision as CR 06 Q1: `bank.transfer(a, b, money, performed_by=user_id)`. `request.md` is
> not rewritten.

> **For the owner: `Bank.transfer` returns only the `TRANSFER_OUT` (Q3), while CR 10's
> criterion reads "returns both transactions / the transfer ID (201)".** This default satisfies
> the transfer-ID branch (the `TRANSFER_OUT` carries `transfer_id`). Returning both would show the
> sender the receiver's balance and name, so CR 10 should pick the transfer-ID reading (the owner
> may decide otherwise there).

| # | Question | Default used |
| --- | --- | --- |
| Q1 | `performed_by` positional or keyword-only? `title`? | **Both keyword-only**; `performed_by` required, `title: str \| None = None`. Same style as `deposit` / `withdraw` (CR 06 Q1). |
| Q2 | `from_account_id` / `to_account_id` positional? Both are `UUID`s, so a swap type-checks (and moves money the wrong way, worse than a wrong `performed_by`). | **Positional, in "from, to" order**, as the request writes it. This is the standard Python convention for a source and a destination (`shutil.copy(src, dst)`, `os.rename(src, dst)`), and the names say the direction. `performed_by` is different: it is a third ID with no natural position. CR 10's request schema names both fields, so HTTP callers can't swap them. If the owner prefers "explicit is better than implicit", the alternative is keyword-only IDs ([PEP 3102](https://peps.python.org/pep-3102/)); see Alternatives. |
| Q3 | What does `Bank.transfer` return? | **The sender's `TRANSFER_OUT` transaction.** It has the `transfer_id`, which links to the other entry. The `TRANSFER_IN` holds the *receiver's* balance and name, which a customer sending money to someone else must not see (CR 11). Returning only the sender's entry keeps that data from leaking by default. Tests read the `TRANSFER_IN` from the ledger. CR 10's criterion reads "returns both transactions / the transfer ID (201)"; this default satisfies the transfer-ID branch. Returning both would show the sender the receiver's balance and name, so CR 10 should pick the transfer-ID reading (the owner may decide otherwise there). |
| Q4 | Where do the transfer rules live? | **In the sync domain:** a new method `Account.transfer_to(receiver, money, *, client, receiver_client, performed_by, title=None, clock=utc_now)` returns `(outgoing, incoming)`. `Bank` adds locks and the unit of work, as for deposits. See Reasoning. |
| Q5 | Where is "same account" checked? | **In both places, for different reasons.** `Bank.transfer` checks `from_account_id == to_account_id` before taking any lock, because taking the same lock twice would hang. `Account.transfer_to` checks `receiver.id == self.id` because it is public: called with one account twice, it would add and subtract on one balance and leave it wrong. Same exception, same message. The Bank's check is added in step 9, when the locks make it necessary (see step 7 / 9). |
| Q6 | Title rules? | **Strip surrounding whitespace, then: empty raises, longer than `MAX_TITLE_LENGTH` (140) raises `InvalidTransferTitleError`; anything other than `str` / `None` raises `TypeError`.** These are the `Client` name rules (CR 02), so the project has one rule for free text. A blank title raises instead of silently becoming `None`: explicit beats implicit; CR 10's schema can map `""` to `None` if the owner wants. The error message never contains the title, because it is free text that may hold personal data (same as `InvalidClientNameError`). A new exception, because the request allows "new exception(s)" and CR 10 needs a `422` code for it (`invalid_transfer_title`). |
| Q7 | Which currencies are compared? | **The money with each account**, using the existing `_check_operation` for both sides. Money in the sender's currency sent to a EUR receiver raises `CurrencyMismatchError(EUR, USD)` ("cannot combine EUR with USD"), from the receiver's check. |
| Q8 | Check order? | **Bank:** ID guards (`from_account_id`, `to_account_id`, `performed_by`) → same account → locks → unit of work → sender lookup → receiver lookup → owner lookups → domain. **Domain (`transfer_to`):** receiver type → same account → title → the sender's usual checks (money type, client, closed, currency, positive) → the receiver's (client, closed, currency) → funds → the receiver's new balance (`InvalidAmountError` above `MAX_AMOUNT`). So an unknown sender is reported before an unknown receiver, and both before invalid money or title: a too-long title on an unknown account gives `AccountNotFoundError`, consistent with CR 06 ("unknown account before invalid money"). CR 10's Pydantic `max_length` will catch the title earlier for HTTP callers anyway. |
| Q9 | One timestamp and one `transfer_id`? | **Yes.** `transfer_to` calls the clock **once** and uses the time for both entries, and creates the `transfer_id` with `uuid4()`. Two clock calls could give two entries of one transfer different times, which reads wrong in statements (CR 08). |
| Q10 | `performed_by` on the `TRANSFER_IN`? | **The same user as on the `TRANSFER_OUT`**: the user who made the transfer. The receiver's owner did nothing. |
| Q11 | How are the two locks taken? | **A fixed two-lock `async with`:** `first, second = sorted((from_account_id, to_account_id))`, then `async with (self._lock_for(first), self._lock_for(second), self._new_uow() as uow):`. The same-account check guarantees two different IDs, so no `contextlib.AsyncExitStack` is needed (CR 14's "lock all of a client's accounts" will need one). `UUID`s are orderable (they compare by their 128-bit integer). |
| Q12 | Where do the new fakes live? | **In `tests/test_bank.py`**, next to the CR 05 / 06 fakes. Only that file uses them (CR 05 / 06 note). |
| Q13 | Exported from `banking`? | **Yes:** `SameAccountTransferError` and `InvalidTransferTitleError` join `__all__`, like every other exception. `MAX_TITLE_LENGTH` is not exported (same as `MAX_NAME_LENGTH`). |
| Q14 | Does `__repr__` of `Bank` change? | **No** (CR 06 Q15). |

## Design

**Layers:** domain (sync: `exceptions.py`, `transaction.py`, `account.py`) and service (async:
`bank.py`). No repository, unit-of-work or API change. **No change to the architecture:** sorted
lock order and the transfer's single unit of work are already in
[architecture.md](../../architecture.md) (Concurrency; Storage: "This makes a transfer ...
atomic"). This CR implements them.

### `src/banking/exceptions.py` (modify)

```python
class InsufficientFundsError(BankingError):
    """A debit (a withdrawal or a transfer) is larger than the account balance."""
    # unchanged otherwise


class SameAccountTransferError(BankingError):
    """A transfer named the same account as sender and receiver."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Cannot transfer from account {account_id} to itself")
        self.account_id = account_id


class InvalidTransferTitleError(BankingError):
    """A transfer title is not acceptable: empty after stripping, or too long."""

    def __init__(self, reason: str) -> None:
        # The title is left out on purpose: it is free text and may hold personal data.
        super().__init__(f"Invalid transfer title: {reason}")
        self.reason = reason
```

### `src/banking/transaction.py` (modify)

```python
MAX_TITLE_LENGTH: Final = 140
"""Maximum length of a transfer title, counted after stripping surrounding whitespace."""
```

The `# CR 07` comments on `TRANSFER_IN` / `TRANSFER_OUT` / `transfer_id` / `title` go
(they are implemented now). `Transaction` itself is unchanged. (`ruff format` wants two blank
lines before the new constant.)

### `src/banking/account.py` (modify)

A new public method, plus a small refactor of the private helpers so a transfer can build both
entries before changing either balance:

```python
def transfer_to(
    self,
    receiver: "Account",
    money: Money,
    *,
    client: Client,
    receiver_client: Client,
    performed_by: UUID,
    title: str | None = None,
    clock: Clock = utc_now,
) -> tuple[Transaction, Transaction]:
    """Move money from this account to ``receiver``; return ``(outgoing, incoming)``.

    Double entry: a TRANSFER_OUT on this account and a TRANSFER_IN on the receiver, with one
    shared transfer_id, timestamp and title. Neither account stores them (the ledger does).
    ``client`` owns this account, ``receiver_client`` owns the receiver; their current names
    are recorded. Either both balances change or neither does.

    Raises:
        TypeError: If receiver is not an Account, money is not Money, a client is not a
            Client, or title is neither a str nor None.
        ValueError: If a client does not own its account, or the clock does not return a UTC
            datetime.
        SameAccountTransferError: If receiver is this account.
        InvalidTransferTitleError: If title is empty after stripping or longer than
            MAX_TITLE_LENGTH (140) characters.
        AccountClosedError: If either account is closed.
        CurrencyMismatchError: If money is not in both accounts' currency.
        InvalidAmountError: If money is zero or negative, or the receiver's balance would
            exceed MAX_AMOUNT.
        InsufficientFundsError: If money is larger than this account's balance.
    """
    if not isinstance(receiver, Account):
        raise TypeError(f"Transfers need an Account receiver, not {type(receiver).__name__}")
    if receiver.id == self.id:
        raise SameAccountTransferError(self.id)
    checked_title = _validated_title(title)
    self._check_operation(money, client)
    receiver._check_operation(money, receiver_client)
    if money > self._balance:
        raise InsufficientFundsError(balance=self._balance, requested=money)
    sender_after = self._balance - money
    receiver_after = receiver._balance + money  # Money raises above MAX_AMOUNT
    timestamp = clock()  # one moment for both entries
    transfer_id = uuid4()
    outgoing = self._entry(
        transaction_type=TransactionType.TRANSFER_OUT,
        money=money,
        balance_after=sender_after,
        client=client,
        performed_by=performed_by,
        timestamp=timestamp,
        transfer_id=transfer_id,
        title=checked_title,
    )
    incoming = receiver._entry(
        transaction_type=TransactionType.TRANSFER_IN,
        money=money,
        balance_after=receiver_after,
        client=receiver_client,
        performed_by=performed_by,
        timestamp=timestamp,
        transfer_id=transfer_id,
        title=checked_title,
    )
    # Every check passed and both entries exist: nothing can fail any more.
    self._balance = sender_after
    receiver._balance = receiver_after
    return outgoing, incoming
```

Private helpers:

```python
def _record(self, transaction_type, money, new_balance, client, performed_by, clock) -> Transaction:
    """Build the transaction, then change the balance (deposit and withdraw)."""
    transaction = self._entry(
        transaction_type=transaction_type,
        money=money,
        balance_after=new_balance,
        client=client,
        performed_by=performed_by,
        timestamp=clock(),
    )
    self._balance = new_balance
    return transaction

def _entry(
    self,
    *,
    transaction_type: TransactionType,
    money: Money,
    balance_after: Money,
    client: Client,
    performed_by: UUID,
    timestamp: datetime,
    transfer_id: UUID | None = None,
    title: str | None = None,
) -> Transaction:
    """Build a ledger entry for this account. Changes nothing.

    Keyword-only: money and balance_after are both Money, so a positional swap would
    type-check and record the balance as the amount.
    """
    return Transaction(
        account_id=self.id,
        client_id=client.id,
        client_name=client.name,
        type=transaction_type,
        amount=money,
        timestamp=timestamp,
        balance_after=balance_after,
        performed_by=performed_by,
        transfer_id=transfer_id,
        title=title,
    )


def _validated_title(title: str | None) -> str | None:  # module level, next to _require_client
    """Return the title stripped of surrounding whitespace (None stays None), or raise.

    Raises:
        TypeError: If title is neither a str nor None.
        InvalidTransferTitleError: If title is empty after stripping or longer than
            MAX_TITLE_LENGTH (140) characters.
    """
    if title is None:
        return None
    if not isinstance(title, str):
        raise TypeError(f"Transfer title must be a str or None, not {type(title).__name__}")
    stripped = title.strip()
    if not stripped:
        raise InvalidTransferTitleError("must not be empty; pass None for no title")
    if len(stripped) > MAX_TITLE_LENGTH:
        raise InvalidTransferTitleError(f"must be at most {MAX_TITLE_LENGTH} characters")
    return stripped
```

`_record` keeps its current signature and type hints (only its body changes; it calls `_entry`
by keyword). `_entry` is keyword-only after `self` (plan review 1, S2): in Java you would reach
for a builder; in Python, keyword-only parameters give the same safety for free, because every
call names each value and a swap stands out in review. The `_record` docstring's "the only writer
of `_balance`" becomes "the writers of `_balance` are `_record` and `transfer_to`", and the class
docstring's "changes only through deposit/withdraw" gains "/transfer_to"; same for the `balance`
property docstring. New imports: `datetime`, `SameAccountTransferError`,
`InvalidTransferTitleError`, `MAX_TITLE_LENGTH`. The receiver is annotated `"Account"` (a
string), because the class name doesn't exist yet while its body runs, the same as `"Money"` in
`money.py`.

### `src/banking/bank.py` (modify)

The final shape (after step 9):

```python
async def transfer(
    self,
    from_account_id: UUID,
    to_account_id: UUID,
    money: Money,
    *,
    performed_by: UUID,
    title: str | None = None,
) -> Transaction:
    """Move money between two accounts in one currency; return the sender's TRANSFER_OUT.

    Double entry: a TRANSFER_OUT on the sender and a TRANSFER_IN on the receiver, sharing one
    transfer_id and the title. Both balances and both entries are stored in one unit of work:
    all four writes happen, or none. The receiver's TRANSFER_IN is not returned (it holds the
    receiver's balance and name); it is in the ledger. performed_by is the user who made the
    transfer (SYSTEM_USER_ID until CR 11). Both accounts' locks are held, taken in sorted
    ID order, so opposite transfers can't deadlock.

    Raises:
        TypeError: If an account ID or performed_by is not a UUID, money is not Money, or
            title is neither a str nor None.
        ValueError: If the clock does not return a UTC datetime.
        SameAccountTransferError: If from_account_id equals to_account_id.
        AccountNotFoundError: If either account does not exist (the sender is looked up first).
        InvalidTransferTitleError: If title is empty after stripping or longer than 140
            characters.
        AccountClosedError: If either account is closed.
        CurrencyMismatchError: If money is not in both accounts' currency.
        InvalidAmountError: If money is zero or negative, or the receiver's balance would
            exceed MAX_AMOUNT.
        InsufficientFundsError: If money is larger than the sender's balance.
    """
    _require_uuid(from_account_id, "from_account_id")
    _require_uuid(to_account_id, "to_account_id")
    _require_uuid(performed_by, "performed_by")
    if from_account_id == to_account_id:
        # Before the locks: asyncio.Lock is not reentrant, so taking this account's lock
        # twice would wait forever.
        raise SameAccountTransferError(from_account_id)
    # Every transfer takes the two locks in the same global order (the smaller UUID first),
    # so A->B and B->A can never each hold one lock and wait for the other: no deadlock.
    first, second = sorted((from_account_id, to_account_id))
    # Both locks enclose the whole unit of work, including its commit (listed first, so
    # released last), exactly as in _change_balance.
    async with (
        self._lock_for(first),
        self._lock_for(second),
        self._new_uow() as uow,
    ):
        sender = await uow.accounts.get(from_account_id)
        receiver = await uow.accounts.get(to_account_id)
        # The owners, loaded each time: each entry records its own client's current name.
        sender_client = await uow.clients.get(sender.client_id)
        receiver_client = await uow.clients.get(receiver.client_id)
        # Sync domain call: every check runs before anything is staged.
        outgoing, incoming = sender.transfer_to(
            receiver,
            money,
            client=sender_client,
            receiver_client=receiver_client,
            performed_by=performed_by,
            title=title,
            clock=self._clock,
        )
        # Four staged writes, one commit: all or nothing.
        await uow.accounts.update(sender)
        await uow.accounts.update(receiver)
        await uow.transactions.append(outgoing)
        await uow.transactions.append(incoming)
    return outgoing
```

New import: `from banking.exceptions import SameAccountTransferError`. The class docstring's
second paragraph becomes: "Deposits, withdrawals and transfers on one account run one at a time
(each account has an asyncio.Lock; a transfer holds both accounts' locks, taken in sorted ID
order); operations on different accounts run concurrently. ..." The module docstring is fine as
it is.

### `src/banking/__init__.py` (modify)

Import and add `InvalidTransferTitleError` and `SameAccountTransferError` to `__all__`
(alphabetical).

### Tests: fixtures and fakes

In `tests/test_account.py` (domain), two local fixtures:

```python
@pytest.fixture
def other_client() -> Client:
    return Client("Ben Jones")


@pytest.fixture
def other_account(other_client: Client) -> Account:
    """An open USD account of ``other_client`` holding 100.00 USD (not stored)."""
    account, _ = Account.open(
        other_client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    return account
```

In `tests/test_bank.py` (service), one fixture and a write-counting fake:

```python
@pytest.fixture
async def other_account(bank: Bank) -> Account:
    """Ben Jones's USD account, opened through ``bank`` with 100.00 USD."""
    client = await bank.create_client("Ben Jones")
    return await bank.open_account(client.id, Currency.USD, usd("100.00"))


class WriteCounter:
    """Counts storage writes across units of work and fails the ``fail_at``-th one."""

    def __init__(self, fail_at: int) -> None:
        self._fail_at: Final = fail_at
        self._count = 0

    def tick(self) -> None:
        self._count += 1
        if self._count == self._fail_at:
            raise SimulatedCrashError


class CountingAccounts:
    """An AccountRepository that counts add() and update() with a WriteCounter."""

    def __init__(self, inner: AccountRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def add(self, account: Account) -> None:
        self._writes.tick()
        await self._inner.add(account)

    async def get(self, account_id: UUID) -> Account:
        return await self._inner.get(account_id)

    async def update(self, account: Account) -> None:
        self._writes.tick()
        await self._inner.update(account)

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return await self._inner.list_by_client(client_id)


class CountingLedger:
    """A TransactionRepository that counts append() with a WriteCounter."""

    def __init__(self, inner: TransactionRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def append(self, transaction: Transaction) -> None:
        self._writes.tick()
        await self._inner.append(transaction)

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return await self._inner.list_by_account(account_id, start=start, end=end)


class CountingUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account and ledger writes go through a shared WriteCounter."""

    def __init__(self, storage: InMemoryStorage, *, writes: WriteCounter) -> None:
        super().__init__(storage)
        self._writes: Final = writes

    @property
    @override
    def accounts(self) -> AccountRepository:  # Protocol type: mypy checks the fake
        return CountingAccounts(super().accounts, self._writes)

    @property
    @override
    def transactions(self) -> TransactionRepository:
        return CountingLedger(super().transactions, self._writes)
```

**The counter is created by the test and shared by every unit of work the factory makes**
(`writes = WriteCounter(fail_at)`, `Bank(new_uow=lambda: CountingUnitOfWork(storage,
writes=writes), ...)`). Then "the third write fails" means the third write of the whole
operation, so against a split `Bank` (two units of work of two writes each) the test fails for
the right reason: the sender's half is already committed (balance 90.00, a second ledger entry).
A counter per unit of work also fails there, but only by accident: write 3 is never reached, the
transfer succeeds, and `pytest.raises` reports `DID NOT RAISE`, which points at the fake, not at
the missing atomicity (plan review 1, S5). A test that fails for the right reason gives a
diagnosis, not just a red light. CR 05 / 06's fakes (`CrashingLedgerUnitOfWork`,
`CrashingAccountUpdatesUnitOfWork`) fail *every* write of one kind, so they can only fail the
first update or the first append; they stay as they are for their own tests.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | **Modified.** `SameAccountTransferError`, `InvalidTransferTitleError`; `InsufficientFundsError` docstring "a withdrawal or a transfer". |
| `src/banking/transaction.py` | **Modified.** `MAX_TITLE_LENGTH`; `# CR 07` comments removed. |
| `src/banking/account.py` | **Modified.** `transfer_to`; `_record` split into `_record` + keyword-only `_entry`; module-level `_validated_title`; docstrings (class, `balance`, `_record`). |
| `src/banking/bank.py` | **Modified.** `transfer`; class docstring. |
| `src/banking/__init__.py` | **Modified.** Export the two new exceptions. |
| `tests/test_exceptions.py` | **Modified.** Two hierarchy ids; two message tests. |
| `tests/test_package.py` | **Modified.** The two new names in the `__all__` set. |
| `tests/test_account.py` | **Modified.** `other_client` / `other_account` fixtures; the domain tests in the Test plan. |
| `tests/test_bank.py` | **Modified.** `other_account` fixture; `WriteCounter`, `CountingAccounts`, `CountingLedger`, `CountingUnitOfWork`; the service tests in the Test plan. New imports: `SameAccountTransferError`, `InvalidTransferTitleError`. |
| `docs/project/architecture.md` | **Modified.** Status line (CR 07 implemented). **Domain model, Account:** `transfer_to` and its check order (Q8), build both entries first, assign both last (`_entry` builds, `_record` / `transfer_to` assign). **Transfer bullet:** "Details (implemented in `account.py` and `bank.py`, CR 07)": one timestamp and one `transfer_id` (Q9), `performed_by` on both entries (Q10), title rules (Q6), `Bank.transfer` returns only the `TRANSFER_OUT` (Q3, with the CR 10 note). **Concurrency details:** the transfer's same-account check runs before the locks (not reentrant); `sorted()` pair in one `async with` (lock, lock, unit of work); why sorted order prevents deadlock (no circular wait); replace "CR 07's transfer calls the `Account` methods directly" with present tense. **Exceptions tree:** add `InvalidTransferTitleError`. **Errors table:** add `invalid_transfer_title` to the 422 example codes. |
| `docs/python-guide/08-async.md` | **Modified.** §5: new paragraph block "**Two locks: always in the same order**" after the not-reentrant DON'T: a DON'T snippet (`async with (self._lock_for(from_id), self._lock_for(to_id), ...)`) with the A→B / B→A trace that deadlocks (see "Why sorted locks work, step by step" in the Test plan), and the DO snippet from `Bank.transfer` (`first, second = sorted(...)`). Explain the circular-wait condition, that any total order works as long as every caller uses the same one, and the Java parallel (Java Concurrency in Practice orders by `System.identityHashCode`; a `UUID` is already orderable here; Java's locks are reentrant, so the same-account case would not hang there, but it would still be a logic bug). Check "same account" before locking. §9: a short paragraph and the shortened `test_concurrent_opposite_transfers_do_not_deadlock`: `asyncio.timeout(1)` turns a deadlock into a failing test; the deadlock only appears with a yield point (`racing_bank`), because a free `asyncio.Lock` is taken without suspending. Copy snippets from the formatted code. |
| `docs/python-guide/07-testing.md` | **Modified.** §7: after "Fail each write in turn", a short paragraph and a pointer to `CountingUnitOfWork` / `WriteCounter` in `tests/test_bank.py`: a counter shared across units of work, parametrized over `fail_at`, makes "write N fails" mean write N of the whole operation, so a non-atomic implementation (even one split over two units of work) fails because half the transfer was stored, not through a confusing `DID NOT RAISE`. |
| `docs/python-guide/06-pythonic-practices.md` | **Modified.** §7: the `InsufficientFundsError` snippet docstring and the "(later) transfers" bullet now say transfers raise it. §2 (properties / privacy): one short paragraph: `receiver._balance` inside `Account.transfer_to` is fine, because a leading underscore means "internal to this class (or module)", not "this instance", and Python enforces nothing ([PEP 8, naming](https://peps.python.org/pep-0008/#descriptive-naming-styles)); Java's `private` is also class-scoped. |

`CLAUDE.md`, `09-fastapi.md`, `tests/conftest.py` and `tests/helpers.py` need no change.

## Implementation steps

Each step: write the named tests, watch them fail, implement, run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` after steps 3, 6, 8 and 10.

1. **Exceptions.** `test_same_account_transfer_error_message_names_account_id`,
   `test_invalid_transfer_title_error_message_names_reason`, the two new ids in
   `test_banking_errors_derive_from_banking_error`, and the `__all__` set in
   `test_public_names_are_importable_from_package`. Add the classes and exports.
2. **Refactor `_record` into `_record` + `_entry`** (no behaviour change, no new test): the
   existing `tests/test_account.py` and `tests/test_bank.py` stay green. Add `MAX_TITLE_LENGTH`.
3. **`transfer_to`, happy path.** `test_transfer_to_moves_money_and_returns_both_entries`,
   `test_transfer_entries_share_transfer_id_timestamp_and_title`,
   `test_balance_equals_sum_of_transactions_after_transfers`. Implement `transfer_to` with
   `title` passed straight through (validation comes in step 5).
4. **Domain errors.** `test_transfer_to_same_account_raises_same_account_transfer`,
   `test_transfer_to_non_account_raises_type_error`,
   `test_transfer_to_account_in_other_currency_raises_currency_mismatch`,
   `test_transfer_with_closed_account_raises_account_closed` (sender, receiver),
   `test_transfer_more_than_balance_raises_insufficient_funds`,
   `test_rejected_transfer_leaves_both_balances_unchanged`,
   `test_transfer_to_full_account_raises_and_leaves_both_balances_unchanged`. Most pass at once
   through `_check_operation`; the same-account and type tests need their lines. **Mutation I:**
   move `self._balance = sender_after` up to the line right after `sender_after = ...` (before
   `receiver_after` is computed and the entries are built); expect exactly the full-receiver test
   and the `naive-clock` case to fail. Revert.
5. **Title.** `test_transfer_without_title_records_none`, `test_transfer_strips_title`,
   `test_transfer_accepts_title_of_maximum_length`,
   `test_transfer_with_invalid_title_raises_invalid_transfer_title`,
   `test_transfer_with_non_str_title_raises_type_error`. Add `_validated_title`.
6. **`Bank.transfer`, no lock yet.** Add the `other_account` fixture.
   `test_transfer_moves_money_and_returns_outgoing_entry`,
   `test_transfer_records_double_entry_in_both_ledgers`. Implement with a plain
   `async with self._new_uow() as uow:` (the locks arrive in step 9 when a test asks for them).
7. **Bank errors and guards.** `test_transfer_with_invalid_input_raises_and_stores_nothing`,
   `test_transfer_with_closed_account_raises_and_stores_nothing`,
   `test_transfer_with_unknown_account_raises_account_not_found`,
   `test_transfer_to_same_account_raises_and_stores_nothing`,
   `test_transfer_with_string_id_raises_type_error`. Add the three `_require_uuid` calls. Check
   each `_require_uuid` guard test fails with its line commented out. (The same-account test
   already passes here, through `Account.transfer_to`'s own check: without locks, `Bank` can load
   the account twice. The Bank's check is added in step 9, when it becomes necessary.)
8. **One unit of work.** Add `WriteCounter` and the three `Counting...` fakes.
   `test_transfer_stores_nothing_when_any_write_fails` (four cases). It should pass at once;
   **mutation A:** stage the sender's update and `TRANSFER_OUT` in one unit of work and the
   receiver's in a second; expect the `third-write` and `fourth-write` cases to fail (the sender's
   half was committed). Revert.
9. **The locks (the learning goal: see the deadlock, then fix it).** Write
   `test_concurrent_opposite_transfers_do_not_deadlock` and
   `test_concurrent_transfers_and_deposits_lose_no_update` (both use `racing_bank`).
   - Without locks, both fail (lost updates: wrong balances).
   - Add the locks **in request order**, `async with (self._lock_for(from_account_id),
     self._lock_for(to_account_id), self._new_uow() as uow):`. The lost-update test passes; the
     deadlock test **fails with `TimeoutError`** after 1 s. Record the result: this is the
     deadlock the CR is about. (Plan review 1 reproduced it in 5 of 5 runs on Python 3.14; run
     the request-order variant once on 3.12 too, if available, so the guide's "deterministic"
     claim is checked on the oldest supported version.)
   - Replace with `first, second = sorted(...)`. Both concurrency tests pass, but
     `test_transfer_to_same_account_raises_and_stores_nothing` now **fails with `TimeoutError`**:
     `sorted((a, a))` takes one lock twice (not reentrant). Add the same-account check before the
     locks; it passes. This red-green step replaces revision 1's "mutation H".
   - **Mutation C:** list the unit of work before the two locks; expect all three concurrency
     cases to fail.
   - **Mutation F / G:** drop the receiver's / the sender's lock (lock only `from_account_id` /
     only `to_account_id`); expect the `receiver` / `sender` case of the lost-update test to fail,
     **and the deadlock test as well** (opposite transfers holding only one of the two locks race
     on the other account, and the balances drift from 100 / 100).

   Revert each mutation and report all results so the scribe can record them.
10. **Docs.** `architecture.md`, then guide pages 08, 07 and 06 as in Changes by file; snippets
    must match the formatted code. Final run: `pytest --cov=banking`, `ruff check .`,
    `ruff format --check .`, `mypy`, and once `mypy --no-incremental`.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `await bank.transfer(from_account_id, to_account_id, money, performed_by, title=None)` | `test_transfer_moves_money_and_returns_outgoing_entry`, `test_transfer_with_string_id_raises_type_error` in `tests/test_bank.py` |
| Two transactions, `TRANSFER_OUT` on the sender and `TRANSFER_IN` on the receiver, one `transfer_id`, optional `title` (max 140) | `test_transfer_records_double_entry_in_both_ledgers` (`tests/test_bank.py`); `test_transfer_to_moves_money_and_returns_both_entries`, `test_transfer_entries_share_transfer_id_timestamp_and_title`, `test_transfer_without_title_records_none`, `test_transfer_strips_title`, `test_transfer_accepts_title_of_maximum_length`, `test_transfer_with_invalid_title_raises_invalid_transfer_title`, `test_transfer_with_non_str_title_raises_type_error`, `test_balance_equals_sum_of_transactions_after_transfers` (`tests/test_account.py`) |
| One unit of work; on any failure no balance changes and no transaction is stored (forced failure during the second write) | `test_transfer_stores_nothing_when_any_write_fails` (`first-write` to `fourth-write`, with mutation A) in `tests/test_bank.py`; `test_rejected_transfer_leaves_both_balances_unchanged`, `test_transfer_to_full_account_raises_and_leaves_both_balances_unchanged` (with mutation I) in `tests/test_account.py` |
| `CurrencyMismatchError`, `SameAccountTransferError`, `AccountClosedError` (either side), `InsufficientFundsError` | `test_transfer_with_invalid_input_raises_and_stores_nothing`, `test_transfer_to_same_account_raises_and_stores_nothing`, `test_transfer_with_closed_account_raises_and_stores_nothing`, `test_transfer_with_unknown_account_raises_account_not_found` (`tests/test_bank.py`); `test_transfer_to_account_in_other_currency_raises_currency_mismatch`, `test_transfer_to_same_account_raises_same_account_transfer`, `test_transfer_with_closed_account_raises_account_closed`, `test_transfer_more_than_balance_raises_insufficient_funds`, `test_transfer_to_non_account_raises_type_error` (`tests/test_account.py`); the two message tests in `tests/test_exceptions.py` |
| Both locks in sorted ID order; A→B and B→A concurrently many times without deadlock (timeout) | `test_concurrent_opposite_transfers_do_not_deadlock` (fails in request order, step 9; also fails under mutations C, F, G), `test_concurrent_transfers_and_deposits_lose_no_update` (`sender`, `receiver`; mutations C, F, G) in `tests/test_bank.py` |

**Test details.** Sync tests in `tests/test_account.py` use `account` / `client` (conftest) as
the sender and `other_account` / `other_client` as the receiver; async tests in
`tests/test_bank.py` use `opened_account` (Ann Smith) and `other_account` (Ben Jones), both
100.00 USD.

*Domain (`tests/test_account.py`):*

- `test_transfer_to_moves_money_and_returns_both_entries`: `user_id = uuid4()`;
  `outgoing, incoming = account.transfer_to(other_account, usd("30.00"), client=client,
  receiver_client=other_client, performed_by=user_id, clock=fixed_clock)`. Balances `70.00` /
  `130.00`. `outgoing`: `type is TRANSFER_OUT`, `amount == usd("30.00")`, `balance_after ==
  usd("70.00")`, `account_id == account.id`, `client_name == "Ann Smith"`, `performed_by ==
  user_id`. `incoming`: `TRANSFER_IN`, `balance_after == usd("130.00")`, `account_id ==
  other_account.id`, `client_id == other_client.id`, `client_name == "Ben Jones"`,
  `performed_by == user_id` (Q10).
- `test_transfer_entries_share_transfer_id_timestamp_and_title`: with `title="Rent"`:
  `outgoing.transfer_id is not None`, `outgoing.transfer_id == incoming.transfer_id`, both
  `timestamp == FIXED_TIME`, both `title == "Rent"`.
- `test_transfer_without_title_records_none`: both `title is None`.
- `test_transfer_strips_title`: `"  Rent  "` → both `"Rent"`.
- `test_transfer_accepts_title_of_maximum_length`: `"x" * MAX_TITLE_LENGTH` is kept (the
  boundary).
- `test_transfer_with_invalid_title_raises_invalid_transfer_title`: parametrized `(title,
  message)` with ids `empty` (`""`), `whitespace` (`"   "`), `too-long`
  (`"x" * (MAX_TITLE_LENGTH + 1)`); messages `"Invalid transfer title: must not be empty; pass
  None for no title"` and `"Invalid transfer title: must be at most 140 characters"`, via
  `re.escape`. A parametrize value can use `MAX_TITLE_LENGTH`: it is a constant, not a fixture.
- `test_transfer_with_non_str_title_raises_type_error`: `title=42`, `match=re.escape("Transfer
  title must be a str or None, not int")`. mypy rejects an `int` for `str | None`, so call
  through `transfer: Callable[..., tuple[Transaction, Transaction]] = account.transfer_to`
  (the `Callable[..., ...]` trick of the `OPERATIONS` tests, so no `type: ignore`).
- `test_transfer_to_same_account_raises_same_account_transfer`: `account.transfer_to(account,
  ..., receiver_client=client)`; `match=re.escape(f"Cannot transfer from account {account.id} to
  itself")`; balance still `100.00`.
- `test_transfer_to_non_account_raises_type_error`: receiver `account.id` (a `UUID`, the likely
  mistake), through the `Callable[..., ...]` view; `match=re.escape("Transfers need an Account
  receiver, not UUID")`.
- `test_transfer_to_account_in_other_currency_raises_currency_mismatch`: receiver opened in the
  test as an EUR account of `other_client` with a zero balance; `match=re.escape("Currency
  mismatch: cannot combine EUR with USD")`.
- `test_transfer_with_closed_account_raises_account_closed`: parametrized over `side` in
  `["sender", "receiver"]`; `closed = {"sender": account, "receiver": other_account}[side]`
  (a lookup, not a branch), `closed.status = AccountStatus.CLOSED`;
  `match=re.escape(f"Account {closed.id} is closed")`; afterwards both balances are still
  `100.00`.
- `test_transfer_more_than_balance_raises_insufficient_funds`: `usd("100.01")`; full message
  `"Insufficient funds: requested 100.01 USD, balance is 100.00 USD"`.
- `test_rejected_transfer_leaves_both_balances_unchanged`: parametrized `(money, clock, error,
  message)` with ids `insufficient-funds` (`usd("100.01")`, `fixed_clock`,
  `InsufficientFundsError`) and `naive-clock` (`usd("10.00")`, `lambda: datetime(2026, 1, 15)`,
  `ValueError`, matching the `"Transaction timestamp must be timezone-aware UTC"` prefix). The
  naive clock fails only when the entries are built, after every check, so a transfer that
  assigned a balance early shows it. Afterwards `account.balance == usd("100.00")` and
  `other_account.balance == usd("100.00")`.
- `test_transfer_to_full_account_raises_and_leaves_both_balances_unchanged`: a receiver opened in
  the test for `other_client` with `Money(MAX_AMOUNT, Currency.USD)`; transfer `usd("1.00")`;
  `pytest.raises(InvalidAmountError, match=re.escape("Invalid amount 1000000000000000.99: exceeds
  the maximum of 999999999999999.99"))` (the full message, checked by plan review 1: it pins the
  computed sum, so the error provably came from `receiver._balance + money`); both balances
  unchanged. This check can only run once the sender's side has passed, so it is where a
  half-done transfer would show.
- `test_balance_equals_sum_of_transactions_after_transfers`: a fixed sequence (no loop) of two
  transfers each way; for each account, `balance == sum((t.signed_amount for t in entries),
  start=usd("0.00"))`, where `entries` is a list of that account's own transactions built in
  Arrange (the opening deposit included). This is the double-entry invariant: money only moves,
  so the two balances still add up to 200.00 (assert that too).

*Service (`tests/test_bank.py`):*

- `test_transfer_moves_money_and_returns_outgoing_entry`: `user_id = uuid4()`; transfer
  `usd("30.00")`; returned `type is TRANSFER_OUT`, `account_id == opened_account.id`,
  `balance_after == usd("70.00")`, `performed_by == user_id`, `timestamp == FIXED_TIME`; stored
  balances `70.00` / `130.00` via `bank.get_account`.
- `test_transfer_records_double_entry_in_both_ledgers`: transfer with `title="Rent"`; through
  `new_uow`, the sender's ledger has 2 entries and `ledger[-1] == outgoing` (value equality);
  the receiver's has 2, its last is `TRANSFER_IN` with `transfer_id == outgoing.transfer_id`,
  `title == "Rent"`, `client_name == "Ben Jones"`, `balance_after == usd("130.00")`.
- `test_transfer_with_invalid_input_raises_and_stores_nothing`: parametrized `(receiver_currency,
  money, title, error, message)`; the receiver is opened in the test for a new client in
  `receiver_currency` with a zero balance (`Money(Decimal("0.00"), receiver_currency)`), so no
  case needs a branch:

  | id | receiver | money | title | error | message |
  | --- | --- | --- | --- | --- | --- |
  | `receiver-other-currency` | EUR | `usd("10.00")` | `None` | `CurrencyMismatchError` | `Currency mismatch: cannot combine EUR with USD` |
  | `money-other-currency` | USD | `Money(Decimal("10.00"), Currency.EUR)` | `None` | `CurrencyMismatchError` | `Currency mismatch: cannot combine USD with EUR` |
  | `zero-amount` | USD | `usd("0.00")` | `None` | `InvalidAmountError` | `Invalid amount 0.00 USD: must be positive` |
  | `more-than-balance` | USD | `usd("100.01")` | `None` | `InsufficientFundsError` | `Insufficient funds: requested 100.01 USD, balance is 100.00 USD` |
  | `title-too-long` | USD | `usd("10.00")` | `"x" * 141` | `InvalidTransferTitleError` | `Invalid transfer title: must be at most 140 characters` |

  After the `with`: the sender's balance is `100.00`, the receiver's is zero, and each ledger has
  only its opening entries (1 for the sender, 0 for the zero-balance receiver).
- `test_transfer_to_same_account_raises_and_stores_nothing`: `async with asyncio.timeout(1):`
  around the `pytest.raises(SameAccountTransferError, match=...)` block, with a comment: a hang
  guard, because the same lock taken twice would wait forever (the red step in step 9). Then the
  ledger has one entry and the balance is `100.00`.
- `test_transfer_with_closed_account_raises_and_stores_nothing`: `side` in `sender` /
  `receiver`; close it through `new_uow` (CR 06 Q13); both balances and both ledgers unchanged.
- `test_transfer_with_unknown_account_raises_account_not_found`: `side` in `sender` /
  `receiver`; the other side is a real account; `match=re.escape(f"Account {unknown_id} not
  found")`. Build the two IDs with a lookup: `source, target = {"sender": (unknown_id,
  other_account.id), "receiver": (opened_account.id, unknown_id)}[side]`.
- `test_transfer_with_string_id_raises_type_error`: parametrized `name` in `from_account_id`,
  `to_account_id`, `performed_by`. Arrange `valid = {"from_account_id": opened_account.id,
  "to_account_id": other_account.id, "performed_by": SYSTEM_USER_ID}` and `arguments = valid |
  {name: str(valid[name])}`; `transfer: Callable[..., Awaitable[Transaction]] = bank.transfer`;
  `await transfer(money=usd("10.00"), **arguments)` with `match=re.escape(f"{name} must be a
  UUID, not str")`.
- `test_transfer_stores_nothing_when_any_write_fails`: `fail_at` in 1 to 4, ids `first-write` to
  `fourth-write`. `writes = WriteCounter(fail_at)`; `crashing_bank = Bank(new_uow=lambda:
  CountingUnitOfWork(storage, writes=writes), clock=fixed_clock)`;
  `pytest.raises(SimulatedCrashError)` around one transfer of `usd("10.00")`; then both balances
  `100.00` (via `bank`) and both ledgers one entry each (via `new_uow`). The accounts are opened
  through `bank` (plain storage) by the fixtures, before `crashing_bank` exists, so their `add`
  writes are not counted.
- `test_concurrent_opposite_transfers_do_not_deadlock` (AC 5). It **must** use `racing_bank`:
  plan review 1 confirmed that through the plain `bank`, request-order locks pass, because
  nothing suspends and so nothing can deadlock.

  ```python
  pairs = ((opened_account.id, other_account.id), (other_account.id, opened_account.id))

  # A hang guard: a deadlock fails the test instead of freezing the suite.
  async with asyncio.timeout(1):
      await asyncio.gather(
          *(
              racing_bank.transfer(source, target, usd("1.00"), performed_by=SYSTEM_USER_ID)
              for _ in range(50)
              for source, target in pairs
          )
      )

  assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
  assert (await bank.get_account(other_account.id)).balance == usd("100.00")
  ```

  plus, through `new_uow`, `Counter(t.type for t in sender_ledger) == {DEPOSIT: 1, TRANSFER_OUT:
  50, TRANSFER_IN: 50}`. `gather` (no `return_exceptions`): no transfer may fail. The balance
  assertions also make this test catch a missing lock on either side (mutations F and G).
- `test_concurrent_transfers_and_deposits_lose_no_update`: parametrized `(deposit_into,
  sender_balance, receiver_balance)`: `("sender", "100.00", "200.00")` and `("receiver",
  "0.00", "300.00")`. Ten `transfer(opened_account.id, other_account.id, usd("10.00"), ...)`
  and ten `deposit(<deposit_into account>, usd("10.00"), ...)` in one `asyncio.gather` under
  `asyncio.timeout(1)`, through `racing_bank`; the deposit target is a dict lookup as above.
  Then both stored balances equal the parametrized values. A transfer that doesn't hold one of
  the two locks races the deposits on that account and loses updates (mutations F and G).

**Why `racing_bank` in both concurrency tests.** The in-memory repositories never suspend, and a
free `asyncio.Lock` is taken without suspending either. Through the plain `bank`, every transfer
runs start to finish in one go, so even locks in request order (or no locks) can't deadlock or
race, and both tests would pass for the wrong reason (CR 06 Q9; confirmed by plan review 1).

**Why sorted locks work, step by step** (for guide 08 §5). With request order: T1 (A→B) holds A
and B and pauses at its commit (`YieldingUnitOfWork`). T2 (B→A) queues on B; T3 (A→B) queues on
A. T1 releases B, then A, and wakes the first waiter of each. T2 takes B and asks for A, but A is
already promised to T3. T3 takes A and asks for B. That is a cycle: deadlock. It is
deterministic because in Python 3.12+ `Lock.acquire` refuses a free lock while a woken waiter is
still queued, and `release` wakes the first waiter (CPython's
[`asyncio/locks.py`](https://github.com/python/cpython/blob/3.12/Lib/asyncio/locks.py)). With
sorted order, T2 and T3 queue on the *same* first lock, so no cycle can form. Java's fair
`ReentrantLock(true)` behaves similarly.

**Test-writing notes (lessons from CR 01 to 06):** one statement inside `pytest.raises`
(`PT012`), so the `asyncio.timeout` block goes **outside** it (plan review 1 confirmed `SIM117`
does not fire on this mix); `match=` always with `re.escape(...)` and the full message; annotate
fixtures and parametrize arguments for mypy strict; compare entities by `id` and fields,
transactions by `==`; assert through `Bank` or `new_uow`; no `if` / `for` statements in test
bodies (generator expressions and dict lookups that build inputs are fine); the fakes are
arrangement, keep them minimal.

## Standards that apply

- [08 §5 shared state and locks](../../../python-guide/08-async.md#5-shared-state-and-locks):
  the locks enclose the commit; not reentrant; lock ordering (added by this CR).
- [08 §3 running things concurrently](../../../python-guide/08-async.md#3-running-things-concurrently)
  and [08 §4 timeouts](../../../python-guide/08-async.md#4-timeouts-and-cancellation):
  `gather`, `asyncio.timeout` as a hang guard.
- [08 §7 async context managers](../../../python-guide/08-async.md#7-async-context-managers-and-iterators):
  three managers in one `async with`, exited in reverse order.
- [08 §9 testing async code](../../../python-guide/08-async.md#9-testing-async-code): a race (or
  deadlock) test needs a yield point.
- [06 §2 properties](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  the balance changes only through methods; class-private, not instance-private.
- [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate)
  and [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): keyword-only
  same-typed arguments (`_entry`, like `Transaction`'s `kw_only=True`),
  `tuple[Transaction, Transaction]`, a string forward reference.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): specific
  domain errors, no personal data in messages.
- [07 §5 pytest.raises](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises),
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste),
  [07 §7 test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles) (fail each
  write in turn), [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests).

## Reasoning: why this approach

**The rules go into the sync domain, as for deposits.** A transfer has more rules than any
operation so far: two accounts, both open, one currency, enough funds, a title, a receiver that
must not overflow. Putting them in `Account.transfer_to` keeps the architecture's split: the
domain decides *whether* a transfer is valid and *what* it records, plain and synchronous, and
testable without an event loop; `Bank` decides *where* things are stored, *that* they are stored
together, and *who waits for whom*. `Bank.transfer` has no `if` beyond the same-account check, and
no `try`: any domain error leaves the `async with`, the unit of work discards, the locks are
released, and the caller gets the original error. In Java you might write a `TransferService`
with all the checks in it; that would put business rules in the service and leave `Account` an
anemic data holder.

**A method on `Account`, not a standalone function.** The transfer has to change two balances,
and `_balance` is private to `Account`. Inside `Account`'s own methods, `receiver._balance` is
fine: in Python the leading underscore means "internal to this class (or module)", not "this
instance", the same as Java's class-scoped `private`. A module-level `transfer(sender, receiver,
...)` function would have to reach into `_balance` from outside the class, or `Account` would
need a public setter, which the coding standard forbids.

**Build both entries first, change both balances last.** Deposits already follow "build first,
assign last" (CR 03). For a transfer the rule covers two objects: every check for *both* accounts
runs, both new balances are computed (the receiver's may exceed `MAX_AMOUNT`), the clock is
called and both entries are built, and only then are the two balances assigned, in two lines that
can't fail. That is why `_record` is split: `_entry` builds without assigning. `_entry` is
keyword-only because two of its parameters are `Money` (amount and balance after); a positional
swap would type-check and corrupt the ledger. A transfer written as "withdraw from the sender,
then deposit into the receiver" would leave the sender debited when the receiver turns out to be
full. In `Bank` that copy would be discarded with the unit of work anyway, but the domain object
would be wrong, and the domain must be correct on its own (mutation I proves the tests catch it).

**Atomicity is the unit of work's job, and the test proves it at every write.** The four staged
writes (two `update`s, two `append`s) are applied in one `InMemoryStorage.apply` with no `await`
inside, so either all four reach storage or none. This is the "A" of ACID, the CR's main learning
goal. The test makes the storage fail at write 1, 2, 3 and 4 of the whole operation in turn, with
one counter shared across units of work, so a non-atomic `Bank` fails for the right reason (half
the transfer stored), whatever order it writes in and however it splits the work. A single "fail
the second write" fake would miss a `Bank` that writes the receiver first. Interview angle from
the request: within one system (one database) you use a transaction, as here; across systems
there is no shared transaction, so you use two-phase commit or a saga, where each step has a
compensating step (a reversing transfer) that runs if a later step fails.

**Why sorted lock order prevents deadlock.** A deadlock needs a cycle: task 1 holds A and waits
for B, while task 2 holds B and waits for A. If every task takes its locks in the same global
order (here: the smaller `UUID` first), a task waiting for the "larger" lock already holds the
"smaller" one, so nobody can hold the larger one while waiting for the smaller: no cycle can
form. Any total order works, as long as every caller uses it; `UUID`s are orderable, so `sorted()`
is the whole implementation. Java Concurrency in Practice teaches the same trick, ordering by
`System.identityHashCode`. Both locks are listed before the unit of work in one `async with`, so
they are released only after the commit, exactly as in `_change_balance`.

**Same account: checked before the locks, added when the locks make it necessary.**
`asyncio.Lock` is not reentrant, so `sorted((a, a))` would take the same lock twice and wait for
itself forever. Checking `from_account_id == to_account_id` first is the simplest fix and reports
the error without a storage round trip. Before the locks exist, the domain's own check already
raises the same error, so a Bank-level line added then could not be driven by a failing test
(plan review 1, S1). Step 9 adds it at the moment the sorted locks turn the same-account test red
with `TimeoutError`: the CR 06 lesson "not reentrant" appears as a failing test exactly when it
starts to matter. Deduplicating the IDs (`sorted({a, b})`) would also avoid the hang, but then
`Bank` would load the same account twice as two separate copies, and the variable number of locks
would need an `AsyncExitStack` (see Alternatives). The domain keeps its check because
`transfer_to` is public.

**Return only the sender's entry (Q3).** Deposits and withdrawals return "the caller's"
transaction; for a transfer that is the `TRANSFER_OUT`. Its `transfer_id` identifies the
transfer, so nothing is lost, and it satisfies CR 10's "the transfer ID" reading. The
`TRANSFER_IN` carries the receiver's balance and name, which a customer sending money to someone
else must not see once CR 10 / 11 expose transfers. Returning the pair would make every route
responsible for not leaking it; returning one entry makes the safe behaviour the default. The
conflict with CR 10's "both transactions" wording is flagged for the owner above.

**Positional from/to, keyword-only performed_by (Q1, Q2).** "From, then to" is how people say it
and how Python's standard library orders a source and a destination, so a positional pair reads
naturally and matches the request. `performed_by` has no natural position among three `UUID`s, so
it stays keyword-only, as in CR 06. Plan review 1 judged the positional pair a reasonable
exception, while noting that a swap here moves money the wrong way.

**The deadlock test needs a yield point too (CR 06 Q9).** Without `YieldingUnitOfWork`, every
transfer runs from its first lock to its commit without pausing, and locks in request order would
pass the test. Step 9 makes the developer see the request-order version fail with `TimeoutError`
before sorting, so the test is known to bite, and the reader of the notes sees a real deadlock.

**Proportionality.** Two exceptions, one domain method with two small private helpers, one service
method, four small test fakes. No new module, no `__repr__` change, no lock cleanup, no
`AsyncExitStack`.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| All transfer checks in `Bank.transfer` | One place to read | Business rules in the service; can't be tested without an event loop; `Account` would need a way to set `_balance` | Domain method (Q4) |
| Module-level `transfer(sender, receiver, ...)` function | Symmetric, no "sender is self" | Reaches into `_balance` from outside the class, or needs a public setter | Method on `Account` |
| `Bank.transfer` calls `self.withdraw` then `self.deposit` | Reuses existing code | Two units of work (not atomic); `self.withdraw` takes a lock the transfer already holds, which hangs (not reentrant); types would be `WITHDRAWAL` / `DEPOSIT` | Rejected (CR 06 note) |
| Domain transfer as `sender.withdraw(...)` + `receiver.deposit(...)` with a type parameter | Less new code | Sender debited before the receiver's checks run; two clock calls | Build both, assign both |
| `_entry` with positional parameters (revision 1) | Shorter calls | Two `Money` parameters swap silently; eight bare names in a column after formatting | Keyword-only `_entry` (plan review 1, S2) |
| Return `(outgoing, incoming)` from `Bank.transfer` | Caller gets everything; matches CR 10's "both transactions" literally | Leaks the receiver's balance and name to the sender unless every route remembers to drop it | `TRANSFER_OUT` only (Q3) |
| A `NamedTuple` `TransferEntries(outgoing, incoming)` from `transfer_to` | Named fields | One more public class for a pair used in one place, unpacked immediately | Plain `tuple`, documented order |
| Keyword-only `from_account_id` / `to_account_id` ([PEP 3102](https://peps.python.org/pep-3102/)) | No positional swap ("explicit is better than implicit") | Heavier calls; departs from the request and the src/dst convention | Positional (Q2); the owner may choose this instead |
| `sorted({from_id, to_id})` and `AsyncExitStack` for one or two locks | No special case for the same account | Variable lock count, harder to read; the same account loaded as two copies; the error only after the lookups | Check before locking, fixed two-lock `async with` (Q11) |
| Bank's same-account check added in step 7 (revision 1) | All guards in one step | Its test passes with the line removed (the domain raises the same error), so the line isn't test-driven | Added in step 9, when the sorted locks make the test red (plan review 1, S1) |
| Order locks by something other than the ID (e.g. creation time) | None here | Needs a lookup before locking | `UUID` order |
| A single global "transfer lock" | No ordering needed | Every transfer waits for every other one; deposits still need per-account locks, so the transfer must take those too | Sorted per-account locks |
| `asyncio.wait_for` instead of `asyncio.timeout` in the tests | Older API | Wraps a single awaitable; `asyncio.timeout` (3.11+) wraps a block and is the guide's choice | `asyncio.timeout` |
| A per-unit-of-work write counter | Simpler fake | Fails a split `Bank` only through `DID NOT RAISE`, not by showing the half-stored transfer | Counter shared by the factory |
| Mock the repositories and assert call order | Short | Tests how, not what; 07 §7 prefers fakes | Behavioural atomicity test |
| Validate the title in `Transaction.__post_init__` | Every entry checked | A frozen dataclass can't store the stripped value without `object.__setattr__`; `Transaction` checks only the injected clock today | `_validated_title` in `account.py`, like `_validated_name` in `client.py` |
| Blank title becomes `None` | Forgiving for forms | Silent normalisation; differs from the client name rule | Raise (Q6) |

## Risks

- **The request-order deadlock depends on `asyncio.Lock`'s first-waiter hand-off.** Plan review 1
  reproduced it deterministically (5 of 5 runs) on Python 3.14; the fairness check has been in
  `Lock.acquire` since 3.12, so 3.12 / 3.13 should behave the same (step 9 asks for one run on
  3.12 if available). Only the sorted version is committed, and it passes on any version. If a
  request-order run ever does *not* time out, report it rather than weakening the test: the
  fallback is a deterministic variant that holds the receiver's lock with `GatedUnitOfWork` (a
  gated deposit on B), starts a B→A transfer, then an A→B transfer, and releases the gate.
- **mypy and `"Account"` / `receiver._balance`.** Confirmed by plan review 1's prototype: the
  forward reference, `receiver._entry(...)` and `receiver._balance` type-check under strict mode,
  and the enabled ruff rules have no `SLF` check.
- **Lock registry growth** from unknown IDs: unchanged from CR 06 (now two IDs per call); CR 10.
- **Two `Bank`s over one storage don't share locks**, as in CR 06; the tests' extra banks
  (`racing_bank`, `crashing_bank`) are never used concurrently with `bank`.
- **Privacy of `TRANSFER_IN`.** It holds the receiver's name and balance; Q3 keeps it out of the
  return value, and CR 08 / 10 / 11 must only show an account's entries to its owner or an admin.

### Notes for later CRs (not acted on here)

- **CR 08 (statements):** a transfer's two entries have the same timestamp; statements of one
  account show only that account's entry. Show the `title` and, for transfers, perhaps the
  `transfer_id`. Totals in / out count `TRANSFER_IN` as in and `TRANSFER_OUT` as out
  (`signed_amount` already does).
- **CR 10 (API):** `POST /transfers` with a body naming `from_account_id`, `to_account_id`,
  `amount` and `title` (Pydantic `max_length=MAX_TITLE_LENGTH`, or let the domain error map to
  `422 invalid_transfer_title`); map `SameAccountTransferError` to `422 same_account_transfer`.
  CR 10's criterion reads "returns both transactions / the transfer ID (201)"; `Bank.transfer`
  returns the `TRANSFER_OUT`, which carries `transfer_id`, so it satisfies the transfer-ID branch.
  Returning both would show the sender the receiver's balance and name, so CR 10 should pick the
  transfer-ID reading (the owner may decide otherwise there). CR 06 Q4 (lock registry growth) now
  covers two IDs.
- **CR 11:** pass the logged-in user as `performed_by`; a customer may transfer *from* own
  accounts only and *to* any open account. An unknown or foreign sender is a 404; an unknown
  receiver is a 404 that reveals nothing about any owner. **Decide explicitly** what errors may
  reveal about another customer's receiving account: with this CR, a closed receiver gives
  `AccountClosedError` (409) and a receiver in another currency gives "cannot combine EUR with
  USD", which reveal that the account exists, that it is closed, and its currency. Real banks
  usually accept this ("account closed" / "currency not supported"); CR 11's plan should say so.
- **CR 12:** the idempotency question from CR 06 applies to transfers too.
- **CR 14:** closing a client locks all its accounts: use `contextlib.AsyncExitStack` with the
  IDs in sorted order, the same order as transfers, so the two can't deadlock.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying CR 06's notes for CR 07 (sorted locks via `_lock_for` in one `async with`, same-account check before locking, no `self.withdraw` / `self.deposit` inside the lock, keyword-only `performed_by`, `YieldingUnitOfWork` for the deadlock test, ID guards) and CR 05's "fail each write in turn". CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must fix) | **S1:** the Bank's same-account check moves from step 7 to step 9, where sorting the locks turns `test_transfer_to_same_account_raises_and_stores_nothing` red with `TimeoutError`; this replaces mutation H; Q5, Reasoning and a new Alternatives row explain why. **S2:** `_entry` is keyword-only after `self`; `transfer_to` and `_record` call it by keyword; Reasoning, Standards and an Alternatives row say why (two `Money` parameters). **S3:** CR 10's "returns both transactions / the transfer ID (201)" criterion quoted in a note for the owner, in Q3, Reasoning and the CR 10 note. **S4:** mutation I reworded (move `self._balance = sender_after` up), so exactly the full-receiver test and the `naive-clock` case fail. **S5:** the shared-`WriteCounter` rationale corrected (a per-unit-of-work counter also fails, but only through `DID NOT RAISE`), in Design, Reasoning, Alternatives and the planned 07 §7 text. **Prototype facts recorded:** mutations F and G also fail the deadlock test; the deadlock test must use `racing_bank` (plain `bank` passes even in request order); the request-order deadlock reproduced 5 of 5 on 3.14. **Nice to know:** full message in the full-receiver test (N1); the step-by-step lock trace for guide 08 §5 (N2); run the request-order variant once on 3.12 (N4); PEP 3102 alternative for Q2 (N5); CR 11 note on what receiver errors reveal (N6); PEP 8 link for the underscore paragraph (N7); Q8 note that a bad title on an unknown account reports not-found (N8). Design otherwise unchanged. |
