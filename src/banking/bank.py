"""Bank: the async service that callers use to manage clients, accounts and their money."""

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Final, Protocol, override
from uuid import UUID

from banking.account import Account
from banking.client import Client
from banking.exceptions import AccountNotFoundError, SameAccountTransferError, UserNotFoundError
from banking.money import Currency, Money
from banking.report import BalancesReport, ClientBalances
from banking.statement import Statement
from banking.transaction import Clock, Transaction, utc_now
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import USERNAME_PATTERN, PasswordHash, Role, User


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

    Deposits, withdrawals and transfers on one account run one at a time (each account has an
    asyncio.Lock; a transfer holds both accounts' locks, taken in sorted ID order); operations
    on different accounts run concurrently. The locks live in this object, so use one Bank per
    storage, in one event loop. An account is looked up before its lock is taken, so an unknown
    ID never creates a lock.

    Authorization (CR 11) is split. The account methods take the acting user (``actor``) and
    check that they may operate the account: an admin any account, a customer only their own.
    "Not yours" raises the same AccountNotFoundError as an unknown ID. The admin methods
    (create_client, rename_client, open_account, list_clients, get_client, balances_report)
    check no role: the API guards their endpoints with the admin role.
    """

    def __init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        # Dependency injection without a framework: the composition root (tests, CR 09's
        # lifespan) passes in how to reach storage and what time it is. Keyword-only, because
        # both are callables and easy to swap positionally.
        self._new_uow: Final = new_uow
        self._clock: Final = clock
        # One lock per account, created on first use (defaultdict calls asyncio.Lock() for a
        # missing key). Never shrinks: entries are tiny and accounts are never deleted.
        self._locks: Final[defaultdict[UUID, asyncio.Lock]] = defaultdict(asyncio.Lock)
        # Unique usernames are a read-check-write across the whole user store, so every user
        # creation holds this one lock, around its unit of work including the commit. A lock
        # protects an invariant, not a method: create_client and create_admin both take it.
        self._users_lock: Final = asyncio.Lock()

    async def create_client(
        self, name: str, *, username: str, password_hash: PasswordHash
    ) -> Client:
        """Register a client together with its customer login, in one unit of work.

        Both are stored, or neither: a taken username stores no client. The name is checked
        before the username.

        Raises:
            TypeError: If name or username is not a str, or password_hash is not a str.
            ValueError: If password_hash is empty.
            InvalidClientNameError: If name is empty after stripping or too long.
            InvalidUsernameError: If username breaks the username rules.
            UsernameTakenError: If another user already has this username.
        """
        # Validate first, outside the unit of work: if either is invalid, nothing was started.
        client = Client(name)
        user = User(
            username=username, password_hash=password_hash, role=Role.CUSTOMER, client_id=client.id
        )
        # The lock is listed first, so it is released last: after the unit of work committed.
        async with self._users_lock, self._new_uow() as uow:
            await uow.clients.add(client)  # stores a deep copy
            await uow.users.add(user)  # UsernameTakenError: the client is not stored either
        # Committed when the block exited. Returning our own object is safe: storage has a copy.
        return client

    async def create_admin(self, username: str, password_hash: PasswordHash) -> User:
        """Register an admin login and return it (the API's lifespan creates the first one).

        Raises:
            TypeError: If username or password_hash is not a str.
            ValueError: If password_hash is empty.
            InvalidUsernameError: If username breaks the username rules.
            UsernameTakenError: If another user already has this username.
        """
        user = User(username=username, password_hash=password_hash, role=Role.ADMIN)
        async with self._users_lock, self._new_uow() as uow:  # the same lock: the same invariant
            await uow.users.add(user)
        return user

    async def get_client(self, client_id: UUID) -> Client:
        """Return the client.

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """
        _require_uuid(client_id, "client_id")
        # A read-only block: nothing is staged, so its commit is a no-op. `return` inside the
        # block type-checks because UnitOfWork.__aexit__ returns None (it never swallows errors).
        async with self._new_uow() as uow:
            return await uow.clients.get(client_id)

    async def list_clients(self) -> list[Client]:
        """Return all registered clients, in the order they were created."""
        async with self._new_uow() as uow:
            return await uow.clients.list_all()

    async def rename_client(self, client_id: UUID, new_name: str) -> Client:
        """Change the client's name and return the client.

        Transactions recorded earlier keep the old name (their client_name is a snapshot).

        Raises:
            TypeError: If client_id is not a UUID, or new_name is not a str.
            ClientNotFoundError: If no client has this ID.
            InvalidClientNameError: If new_name is empty after stripping or too long. The old
                name is kept.
        """
        _require_uuid(client_id, "client_id")
        async with self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # a private copy
            client.rename(new_name)  # may raise: nothing is staged yet
            await uow.clients.update(client)
        return client

    async def get_user(self, user_id: UUID) -> User:
        """Return the user (the API loads the token's user with it on every request).

        Raises:
            TypeError: If user_id is not a UUID.
            UserNotFoundError: If no user has this ID.
        """
        _require_uuid(user_id, "user_id")
        async with self._new_uow() as uow:
            return await uow.users.get(user_id)

    async def get_user_by_username(self, username: str) -> User:
        """Return the user with this username (case-insensitive).

        Never raises anything but UserNotFoundError (and TypeError for a non-str): a name that
        breaks the username rules can't belong to anyone, so it is simply not found. Login then
        gives the same 401 for it as for an unknown name.

        Raises:
            TypeError: If username is not a str.
            UserNotFoundError: If no user has this username.
        """
        _require_str(username, "username")
        # The creation rule, checked before lowercasing, so a look-alike such as the Kelvin sign
        # (which .lower() turns into an ASCII "k") can't log in as someone else.
        if not USERNAME_PATTERN.fullmatch(username):
            raise UserNotFoundError()
        async with self._new_uow() as uow:
            return await uow.users.get_by_username(username.lower())

    async def open_account(
        self, client_id: UUID, currency: Currency, initial_balance: Money, *, performed_by: UUID
    ) -> Account:
        """Open an account for the client and return it.

        A positive initial balance is recorded as an opening DEPOSIT, stored in the same unit of
        work as the account; performed_by is the user who opened it (an admin). The client is
        looked up before the currency and initial balance are checked, so an unknown client is
        reported first.

        Raises:
            TypeError: If client_id or performed_by is not a UUID, currency is not a Currency,
                or initial_balance is not Money.
            ValueError: If the clock does not return a UTC datetime.
            ClientNotFoundError: If no client has this ID.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        # One block for both writes: the account and its opening DEPOSIT are stored together or
        # not at all, so the balance always equals the sum of the account's ledger entries.
        async with self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # the owner, for the name snapshot
            account, opening = Account.open(
                client, currency, initial_balance, performed_by=performed_by, clock=self._clock
            )
            await uow.accounts.add(account)
            if opening is not None:  # None for a zero initial balance
                await uow.transactions.append(opening)
        return account

    async def get_account(self, account_id: UUID, *, actor: User) -> Account:
        """Return the account, if actor may operate it.

        Raises:
            TypeError: If account_id is not a UUID, or actor is not a User.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
        """
        _require_uuid(account_id, "account_id")
        _require_user(actor)
        async with self._new_uow() as uow:
            account = await uow.accounts.get(account_id)
        _require_access(actor, account)
        return account

    async def list_accounts(self, client_id: UUID) -> list[Account]:
        """Return the client's accounts, in the order they were opened (empty if none).

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """
        _require_uuid(client_id, "client_id")
        async with self._new_uow() as uow:
            # The repository returns [] for an unknown client; Bank checks the reference, so a
            # wrong ID is an error instead of an empty list.
            await uow.clients.get(client_id)
            return await uow.accounts.list_by_client(client_id)

    async def deposit(self, account_id: UUID, money: Money, *, actor: User) -> Transaction:
        """Add money to the account and return the DEPOSIT transaction.

        The new balance and the transaction are stored together, in one unit of work. actor is
        the user making the deposit: they must be allowed to operate the account, and the
        transaction records their ID as performed_by. The account is looked up before the money
        is checked, so an unknown account is reported first.

        Raises:
            TypeError: If account_id is not a UUID, actor is not a User, or money is not Money.
            ValueError: If the clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative, or the new balance would exceed
                MAX_AMOUNT.
        """
        return await self._change_balance(Account.deposit, account_id, money, actor)

    async def withdraw(self, account_id: UUID, money: Money, *, actor: User) -> Transaction:
        """Take money out of the account and return the WITHDRAWAL transaction.

        The balance may reach exactly zero, never below. Checked and stored like deposit().

        Raises:
            TypeError: If account_id is not a UUID, actor is not a User, or money is not Money.
            ValueError: If the clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative.
            InsufficientFundsError: If money is larger than the balance.
        """
        return await self._change_balance(Account.withdraw, account_id, money, actor)

    async def transfer(
        self,
        from_account_id: UUID,
        to_account_id: UUID,
        money: Money,
        *,
        actor: User,
        title: str | None = None,
    ) -> Transaction:
        """Move money between two accounts in one currency; return the sender's TRANSFER_OUT.

        Double entry: a TRANSFER_OUT on the sender and a TRANSFER_IN on the receiver, sharing one
        transfer_id and the title. Both balances and both entries are stored in one unit of work:
        all four writes happen, or none. The receiver's TRANSFER_IN is not returned (it holds the
        receiver's balance and name); it is in the ledger. actor must be allowed to operate the
        sender; the receiver may be any account. Both entries record actor's ID as
        performed_by. Both accounts' locks are held, taken in sorted ID order, so opposite
        transfers can't deadlock.

        Raises:
            TypeError: If an account ID is not a UUID, actor is not a User, money is not Money,
                or title is neither a str nor None.
            ValueError: If the clock does not return a UTC datetime.
            SameAccountTransferError: If from_account_id equals to_account_id.
            AccountNotFoundError: If either account does not exist, or actor may not operate
                the sender (the sender is checked first).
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
        _require_user(actor)
        if from_account_id == to_account_id:
            # Before the locks: asyncio.Lock is not reentrant, so taking this account's lock
            # twice would wait forever.
            raise SameAccountTransferError(from_account_id)
        # The sender first (exists, and the actor may operate it), then the receiver (exists:
        # any account may receive money).
        await self._require_accessible(actor, from_account_id, receiver_id=to_account_id)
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
                performed_by=actor.id,
                title=title,
                clock=self._clock,
            )
            # Four staged writes, one commit: all or nothing.
            await uow.accounts.update(sender)
            await uow.accounts.update(receiver)
            await uow.transactions.append(outgoing)
            await uow.transactions.append(incoming)
        return outgoing

    async def _change_balance(
        self,
        operation: _BalanceOperation,
        account_id: UUID,
        money: Money,
        actor: User,
    ) -> Transaction:
        """Run one balance operation as a locked read-check-write in one unit of work."""
        _require_uuid(account_id, "account_id")
        _require_user(actor)
        await self._require_accessible(actor, account_id)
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
                account, money, client=client, performed_by=actor.id, clock=self._clock
            )
            await uow.accounts.update(account)
            await uow.transactions.append(transaction)
        return transaction

    async def statement(
        self,
        account_id: UUID,
        *,
        actor: User,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Statement:
        """Return the account's statement for ``[start, end)``; the full history by default.

        ``start`` is included and ``end`` is not, so consecutive periods never overlap. Bounds
        may be in any time zone; the statement holds them in UTC. Everything is read in one
        unit of work. The account is looked up, and the actor's access checked, before the
        bounds are checked, so an unknown or foreign account is reported first.

        Raises:
            TypeError: If account_id is not a UUID, actor is not a User, or a bound is not a
                datetime.
            ValueError: If a bound is naive (no time zone), or start is after end.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
        """
        _require_uuid(account_id, "account_id")
        _require_user(actor)
        # A read: no lock. A commit runs with no await in between, so no half operation shows.
        async with self._new_uow() as uow:
            account = await uow.accounts.get(account_id)
            _require_access(actor, account)  # before the bounds: never a 422 for a foreign ID
            # The period first: this call checks both bounds and names the right one in errors.
            transactions = await uow.transactions.list_by_account(account_id, start=start, end=end)
            # [beginning, start) and [start, end) tile the ledger: nothing counted twice or missed.
            earlier = (
                await uow.transactions.list_by_account(account_id, end=start)
                if start is not None
                else []
            )
        # The balance at `start` is the sum of everything before it (balance == sum of ledger).
        opening = sum(
            (t.signed_amount for t in earlier), start=Money(Decimal("0"), account.currency)
        )
        return Statement(
            account=account,
            start=_as_utc(start),
            end=_as_utc(end),
            opening_balance=opening,
            transactions=tuple(transactions),
        )

    async def balances_report(self) -> BalancesReport:
        """Return every client with their accounts and balances, and the totals per currency.

        All clients and accounts are read in one unit of work, so the report is one consistent
        snapshot (no transfer is half in it).
        """
        async with self._new_uow() as uow:
            clients = await uow.clients.list_all()
            # A list comprehension, not tuple(<generator>): a generator expression that awaits
            # is an *async* generator, and tuple() can't consume one.
            entries = [
                ClientBalances(
                    client=client,
                    accounts=tuple(await uow.accounts.list_by_client(client.id)),
                )
                for client in clients
            ]
        return BalancesReport(clients=tuple(entries))

    async def _require_accessible(
        self, actor: User, account_id: UUID, *, receiver_id: UUID | None = None
    ) -> None:
        """Raise AccountNotFoundError unless actor may operate account_id; then if receiver_id
        (a transfer's receiver, which any account may be) is unknown. Call before any lock.

        Locks are created on first use and never removed, so locking an ID that doesn't exist,
        or isn't the caller's, would leave an entry behind for good, and HTTP callers can send
        any UUID. Accounts are never deleted and their client_id never changes, so what is
        checked here still holds once the lock is held.
        """
        # Its own short unit of work, not one held across the lock wait: with a database at
        # snapshot isolation, the snapshot starts at the first read, so reads made after waiting
        # for the lock would be stale (a lost update). The locked section opens a fresh unit.
        async with self._new_uow() as uow:  # read-only: nothing staged, the commit is a no-op
            _require_access(actor, await uow.accounts.get(account_id))
            if receiver_id is not None:
                await uow.accounts.get(receiver_id)

    def _lock_for(self, account_id: UUID) -> asyncio.Lock:
        """Return the account's lock, creating it on first use.

        Safe without a lock of its own: there is no await between the lookup and the insert,
        so no other task can run in between.
        """
        return self._locks[account_id]

    # No __str__: Bank has no user-facing text, so str() falls back to __repr__. The repr shows
    # the dependencies, not counts: counting would need an await, and __repr__ can't await.
    @override
    def __repr__(self) -> str:
        return f"Bank(new_uow={self._new_uow!r}, clock={self._clock!r})"


def _require_uuid(value: UUID, name: str) -> None:
    """Raise TypeError if ``value`` is not a UUID (guards untyped callers: JSON, REPL)."""
    if not isinstance(value, UUID):
        raise TypeError(f"{name} must be a UUID, not {type(value).__name__}")


def _require_user(actor: User) -> None:
    """Raise TypeError if ``actor`` is not a User (a user ID is the likely mistake)."""
    if not isinstance(actor, User):
        raise TypeError(f"actor must be a User, not {type(actor).__name__}")


def _require_access(actor: User, account: Account) -> None:
    """Raise AccountNotFoundError unless actor may operate the account.

    The one place where "not yours" becomes "not found": the same exception and message as an
    unknown ID, so a caller can't tell another client's account from one that doesn't exist.
    """
    if not actor.can_operate(account):
        raise AccountNotFoundError(account.id)


def _require_str(value: str, name: str) -> None:
    """Raise TypeError if ``value`` is not a str (guards untyped callers)."""
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str, not {type(value).__name__}")


def _as_utc(bound: datetime | None) -> datetime | None:
    """Return the bound converted to UTC; None stays None.

    Only for bounds the ledger has already validated: astimezone() on a naive datetime would
    silently assume the machine's local zone.
    """
    return None if bound is None else bound.astimezone(UTC)
