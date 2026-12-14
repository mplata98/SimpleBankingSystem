"""Bank: the async service that callers use to manage clients, accounts and their money."""

import asyncio
from collections import defaultdict
from collections.abc import Iterator, Mapping
from contextlib import AsyncExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Final, Protocol, override
from uuid import UUID

from banking.account import Account, AccountStatus
from banking.audit import (
    AUDIT_LOG_DEFAULT_LIMIT,
    AUDIT_LOG_MAX_LIMIT,
    AuditAction,
    AuditEntry,
    AuditLogPage,
)
from banking.client import Client
from banking.exceptions import (
    AccountNotFoundError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    SameAccountTransferError,
    UserNotFoundError,
)
from banking.idempotency import (
    IDEMPOTENCY_KEY_PATTERN,
    IDEMPOTENCY_KEY_TTL,
    IdempotencyRecord,
    request_fingerprint,
)
from banking.money import Currency, Money
from banking.report import BalancesReport, ClientBalances
from banking.statement import Statement
from banking.transaction import Clock, Transaction, TransactionType, utc_now
from banking.unit_of_work import UnitOfWork, UnitOfWorkFactory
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


# One table instead of two parameters that must agree: _change_balance takes the kind, and the
# kind names both the domain method and the operation in the fingerprint. In Python a dict of
# functions often replaces a Java strategy class.
_BALANCE_OPERATIONS: Final[Mapping[TransactionType, _BalanceOperation]] = {
    TransactionType.DEPOSIT: Account.deposit,
    TransactionType.WITHDRAWAL: Account.withdraw,
}


@dataclass(frozen=True, slots=True)
class _KeyedRequest:
    """Who sent which key for which request (the fingerprint).

    One value instead of a key and a fingerprint that are optional separately: the helpers take
    ``_KeyedRequest | None``, and mypy narrows a single ``is None``.
    """

    user_id: UUID
    key: str
    fingerprint: str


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
    (create_client, rename_client, open_account, close_account, close_client,
    anonymise_client, list_clients, get_client, balances_report, audit_log) check no role: the
    API guards their endpoints with the admin role.

    Audit log (CR 13): create_client, rename_client, open_account, close_account,
    close_client and anonymise_client take performed_by, the admin's user ID, and stage their
    AuditEntry(s) in the action's own unit of work, so the action and its entries are stored
    together or not at all. Money operations are not audited: the ledger records them with
    performed_by. audit_log() reads the log, newest first.

    Closing (CR 14): close_account closes an empty account; close_client pays out and closes
    every account of a client, closes the client and disables its login, all in one unit of
    work. Nothing financial is deleted: closed clients and accounts stay readable. A hard close
    (CR 15), anonymise_client, then erases a closed client's name, deletes its login and
    redacts its name snapshots in the ledger; every ledger entry stays. Client writes
    (rename_client, open_account, close_client, anonymise_client) hold a per-client lock, and
    every write to a client or to its customer login holds that client's lock (storage commits
    are upserts, so a stale write committed later would undo a delete). The lock order is
    always a client's lock first, then account locks in sorted ID order; a client lock is never
    taken while holding an account lock.

    Idempotency (CR 12): deposit, withdraw and transfer take an optional idempotency_key. A
    keyed operation claims (actor, key) before taking the account locks, and releases it after
    the commit; a second request with a claimed key raises IdempotencyKeyInUseError at once.
    The record is staged in the operation's unit of work, so it is stored with the money or not
    at all, and only successes are remembered. Unkeyed calls skip all of this.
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
        # (user ID, key) of every keyed operation in progress (CR 12). A claim is checked and
        # added with no await in between, so two tasks can't both take it: a set is a complete
        # try-lock here. Entries are removed when the operation ends, so the set never holds
        # more than the requests running right now.
        self._keys_in_flight: Final[set[tuple[UUID, str]]] = set()
        # One lock per client (CR 14) for the writes that change a client, its login or the set
        # of its accounts: rename_client, open_account, close_client and anonymise_client
        # (CR 15). Always taken *before* any account lock and never while holding one, so it
        # can't close a cycle with a transfer. A registry of its own: client and account IDs
        # never share a lock by accident.
        self._client_locks: Final[defaultdict[UUID, asyncio.Lock]] = defaultdict(asyncio.Lock)

    async def create_client(
        self, name: str, *, username: str, password_hash: PasswordHash, performed_by: UUID
    ) -> Client:
        """Register a client together with its customer login, in one unit of work.

        Both are stored, or neither: a taken username stores no client. performed_by is the
        admin who registers the client; a CLIENT_CREATED audit entry records it, in the same
        unit of work. performed_by is checked first, then the name, then the username.

        Raises:
            TypeError: If performed_by is not a UUID, name or username is not a str, or
                password_hash is not a str.
            ValueError: If password_hash is empty, or the clock does not return a UTC
                datetime (nothing is stored).
            InvalidClientNameError: If name is empty after stripping or too long.
            InvalidUsernameError: If username breaks the username rules.
            UsernameTakenError: If another user already has this username.
        """
        _require_uuid(performed_by, "performed_by")
        # Validate first, outside the unit of work: if either is invalid, nothing was started.
        client = Client(name)
        user = User(
            username=username, password_hash=password_hash, role=Role.CUSTOMER, client_id=client.id
        )
        # The lock is listed first, so it is released last: after the unit of work committed.
        async with self._users_lock, self._new_uow() as uow:
            await uow.clients.add(client)  # stores a deep copy
            await uow.users.add(user)  # UsernameTakenError: the client is not stored either
            await self._audit(
                uow,
                AuditAction.CLIENT_CREATED,
                target_id=client.id,
                performed_by=performed_by,
                details={"user_id": str(user.id)},  # the login's ID, never its username
            )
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

    async def rename_client(self, client_id: UUID, new_name: str, *, performed_by: UUID) -> Client:
        """Change the client's name and return the client.

        Transactions recorded earlier keep the old name (their client_name is a snapshot).
        performed_by is the admin who renames the client; a CLIENT_RENAMED audit entry records
        it, in the same unit of work.

        Raises:
            TypeError: If client_id or performed_by is not a UUID, or new_name is not a str.
            ValueError: If the clock does not return a UTC datetime (the old name is kept).
            ClientNotFoundError: If no client has this ID.
            ClientClosedError: If the client is closed (checked before the name).
            InvalidClientNameError: If new_name is empty after stripping or too long. The old
                name is kept.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_client_exists(client_id)  # before the lock: no lock for unknown IDs
        # The client's lock encloses the commit: without it, a rename racing close_client would
        # write back the whole client it read, status ACTIVE included.
        async with self._client_lock_for(client_id), self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # a private copy
            client.rename(new_name)  # may raise: nothing is staged yet, so nothing is logged
            await uow.clients.update(client)
            # No names in details: the log is strictly append-only, so a hard close (CR 15)
            # could never erase them from it.
            await self._audit(
                uow,
                AuditAction.CLIENT_RENAMED,
                target_id=client.id,
                performed_by=performed_by,
                details={},
            )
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
        work as the account; performed_by is the user who opened it (an admin). An
        ACCOUNT_OPENED audit entry is stored in that unit of work too. The client is
        looked up before the currency and initial balance are checked, so an unknown client is
        reported first.

        Raises:
            TypeError: If client_id or performed_by is not a UUID, currency is not a Currency,
                or initial_balance is not Money.
            ValueError: If the clock does not return a UTC datetime.
            ClientNotFoundError: If no client has this ID.
            ClientClosedError: If the client is closed.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_client_exists(client_id)  # before the lock: no lock for unknown IDs
        # One block for both writes: the account and its opening DEPOSIT are stored together or
        # not at all, so the balance always equals the sum of the account's ledger entries. The
        # client's lock encloses the commit: close_client holds it too, so no account can be
        # opened for a client that is being closed.
        async with self._client_lock_for(client_id), self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # the owner, for the name snapshot
            account, opening = Account.open(
                client, currency, initial_balance, performed_by=performed_by, clock=self._clock
            )
            await uow.accounts.add(account)
            if opening is not None:  # None for a zero initial balance
                await uow.transactions.append(opening)
            # No amount: the opening DEPOSIT is a money operation, already in the ledger.
            await self._audit(
                uow,
                AuditAction.ACCOUNT_OPENED,
                target_id=account.id,
                performed_by=performed_by,
                details={"client_id": str(client.id), "currency": account.currency.value},
            )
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

    async def deposit(
        self, account_id: UUID, money: Money, *, actor: User, idempotency_key: str | None = None
    ) -> Transaction:
        """Add money to the account and return the DEPOSIT transaction.

        The new balance and the transaction are stored together, in one unit of work. actor is
        the user making the deposit: they must be allowed to operate the account, and the
        transaction records their ID as performed_by. The account is looked up before the
        money's rules are checked, so an unknown account is reported first.

        With an idempotency_key (CR 12) the call is safe to retry: the same key with the same
        request, from the same actor within 24 hours, returns the original transaction and
        moves no money. Only successes are remembered, in the same unit of work as the money.
        A keyed call checks the key's form and money's type before the account lookup.

        Raises:
            TypeError: If account_id is not a UUID, actor is not a User, money is not Money,
                or idempotency_key is neither a str nor None.
            ValueError: If idempotency_key is not 1 to 255 visible ASCII characters, or the
                clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
            IdempotencyKeyInUseError: If a request with this actor's key is still running.
            IdempotencyKeyReusedError: If this actor's key was used for a different request.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative, or the new balance would exceed
                MAX_AMOUNT.
        """
        return await self._change_balance(
            TransactionType.DEPOSIT, account_id, money, actor, idempotency_key
        )

    async def withdraw(
        self, account_id: UUID, money: Money, *, actor: User, idempotency_key: str | None = None
    ) -> Transaction:
        """Take money out of the account and return the WITHDRAWAL transaction.

        The balance may reach exactly zero, never below. Checked, stored and made idempotent
        like deposit().

        Raises:
            TypeError: If account_id is not a UUID, actor is not a User, money is not Money,
                or idempotency_key is neither a str nor None.
            ValueError: If idempotency_key is not 1 to 255 visible ASCII characters, or the
                clock does not return a UTC datetime.
            AccountNotFoundError: If no account has this ID, or actor may not operate it.
            IdempotencyKeyInUseError: If a request with this actor's key is still running.
            IdempotencyKeyReusedError: If this actor's key was used for a different request.
            AccountClosedError: If the account is closed.
            CurrencyMismatchError: If money is not in the account's currency.
            InvalidAmountError: If money is zero or negative.
            InsufficientFundsError: If money is larger than the balance.
        """
        return await self._change_balance(
            TransactionType.WITHDRAWAL, account_id, money, actor, idempotency_key
        )

    async def transfer(
        self,
        from_account_id: UUID,
        to_account_id: UUID,
        money: Money,
        *,
        actor: User,
        title: str | None = None,
        idempotency_key: str | None = None,
    ) -> Transaction:
        """Move money between two accounts in one currency; return the sender's TRANSFER_OUT.

        Double entry: a TRANSFER_OUT on the sender and a TRANSFER_IN on the receiver, sharing one
        transfer_id and the title. Both balances and both entries are stored in one unit of work:
        all four writes happen, or none. The receiver's TRANSFER_IN is not returned (it holds the
        receiver's balance and name); it is in the ledger. actor must be allowed to operate the
        sender; the receiver may be any account. Both entries record actor's ID as
        performed_by. Both accounts' locks are held, taken in sorted ID order, so opposite
        transfers can't deadlock. The accounts are looked up before the money's and title's
        rules are checked.

        With an idempotency_key the call is safe to retry, as for deposit(); a replay returns
        the original TRANSFER_OUT. The title is compared as stored (stripped). A keyed call
        checks the key's form, money's type and the title's type after the same-account check
        and before the account lookups.

        Raises:
            TypeError: If an account ID is not a UUID, actor is not a User, money is not Money,
                title is neither a str nor None, or idempotency_key is neither a str nor None.
            ValueError: If idempotency_key is not 1 to 255 visible ASCII characters, or the
                clock does not return a UTC datetime.
            SameAccountTransferError: If from_account_id equals to_account_id.
            AccountNotFoundError: If either account does not exist, or actor may not operate
                the sender (the sender is checked first).
            IdempotencyKeyInUseError: If a request with this actor's key is still running.
            IdempotencyKeyReusedError: If this actor's key was used for a different request.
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
        request: _KeyedRequest | None = None
        if idempotency_key is not None:  # unkeyed calls keep CR 07's check order exactly
            _require_idempotency_key(idempotency_key)
            _require_money(money)
            _require_title(title)  # before json.dumps sees it: a clear message, not json's
            request = _KeyedRequest(
                user_id=actor.id,
                key=idempotency_key,
                fingerprint=request_fingerprint(
                    TransactionType.TRANSFER_OUT,
                    str(from_account_id),
                    str(to_account_id),
                    *_money_parts(money),
                    None if title is None else title.strip(),  # as the domain stores it
                ),
            )
        # The sender first (exists, and the actor may operate it), then the receiver (exists:
        # any account may receive money).
        await self._require_accessible(actor, from_account_id, receiver_id=to_account_id)
        # Every transfer takes the two locks in the same global order (the smaller UUID first),
        # so A->B and B->A can never each hold one lock and wait for the other: no deadlock.
        first, second = sorted((from_account_id, to_account_id))
        # The claim encloses the locks, and both locks enclose the whole unit of work,
        # including its commit (listed first, so released last), exactly as in _change_balance.
        with self._claim(request):
            async with (
                self._lock_for(first),
                self._lock_for(second),
                self._new_uow() as uow,
            ):
                replay = await self._replay(uow, request)
                if replay is not None:
                    return replay  # the original TRANSFER_OUT; nothing staged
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
                # Four staged writes and the record, one commit: all or nothing.
                await uow.accounts.update(sender)
                await uow.accounts.update(receiver)
                await uow.transactions.append(outgoing)
                await uow.transactions.append(incoming)
                # The sender's entry: a replay must never show the receiver's balance or name.
                await self._remember(uow, request, outgoing)
        return outgoing

    async def _change_balance(
        self,
        kind: TransactionType,
        account_id: UUID,
        money: Money,
        actor: User,
        idempotency_key: str | None,
    ) -> Transaction:
        """Run one balance operation as a locked read-check-write in one unit of work."""
        _require_uuid(account_id, "account_id")
        _require_user(actor)
        request: _KeyedRequest | None = None
        if idempotency_key is not None:  # unkeyed calls keep CR 05's check order exactly
            _require_idempotency_key(idempotency_key)
            _require_money(money)  # the fingerprint reads money before Account does
            request = _KeyedRequest(
                user_id=actor.id,
                key=idempotency_key,
                fingerprint=request_fingerprint(kind, str(account_id), *_money_parts(money)),
            )
        await self._require_accessible(actor, account_id)
        # Claim first, so it is released last: only after the commit (and the lock) are done.
        # Released any earlier, a retry could miss the record and move the money again.
        with self._claim(request):
            # The lock encloses the whole unit of work, including its commit: context managers
            # are entered left to right and exited right to left, so the unit of work commits
            # first and only then is the lock released. Released any earlier, the next waiter
            # could read the balance before this change is committed, and one of the two
            # updates would be lost.
            async with (
                self._lock_for(account_id),
                self._new_uow() as uow,
            ):
                replay = await self._replay(uow, request)
                if replay is not None:
                    return replay  # nothing staged: the commit is a no-op
                account = await uow.accounts.get(account_id)  # a private copy
                # The owner, loaded each time: the transaction records the client's current name.
                client = await uow.clients.get(account.client_id)
                # Sync domain call: validates, may raise; nothing is staged yet.
                transaction = _BALANCE_OPERATIONS[kind](
                    account, money, client=client, performed_by=actor.id, clock=self._clock
                )
                await uow.accounts.update(account)
                await uow.transactions.append(transaction)
                await self._remember(uow, request, transaction)  # same unit: atomic with money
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

    async def audit_log(
        self, *, limit: int = AUDIT_LOG_DEFAULT_LIMIT, offset: int = 0
    ) -> AuditLogPage:
        """Return one page of the audit log, newest first, with the total number of entries.

        Equal timestamps list the later-stored entry first.

        Raises:
            TypeError: If limit or offset is not an int (a bool is rejected too).
            ValueError: If limit is not between 1 and AUDIT_LOG_MAX_LIMIT, or offset is negative.
        """
        _require_page(limit, offset)
        async with self._new_uow() as uow:  # one block: the page and the total agree
            entries = await uow.audit_log.list_newest_first(limit=limit, offset=offset)
            total = await uow.audit_log.count()
        return AuditLogPage(entries=tuple(entries), total=total, limit=limit, offset=offset)

    async def close_account(self, account_id: UUID, *, performed_by: UUID) -> Account:
        """Close an empty account and return it; its history stays readable.

        Only a zero balance can be closed: an account with money is closed by closing its
        client (close_client pays it out). The account's lock is held, so no deposit can land
        between the balance check and the commit. performed_by is the admin; an ACCOUNT_CLOSED
        audit entry records it, in the same unit of work.

        Raises:
            TypeError: If account_id or performed_by is not a UUID.
            ValueError: If the clock does not return a UTC datetime (nothing is stored).
            AccountNotFoundError: If no account has this ID.
            AccountClosedError: If the account is already closed.
            AccountNotEmptyError: If the balance is not zero.
        """
        _require_uuid(account_id, "account_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_account_exists(account_id)  # before the lock: no lock for unknown IDs
        # A read-check-write on the balance, like a withdrawal: the lock encloses the commit.
        async with (
            self._lock_for(account_id),
            self._new_uow() as uow,
        ):
            account = await uow.accounts.get(account_id)
            account.close()  # may raise: nothing is staged yet, so nothing is logged
            await uow.accounts.update(account)
            await self._audit(
                uow,
                AuditAction.ACCOUNT_CLOSED,
                target_id=account.id,
                performed_by=performed_by,
                details={"client_id": str(account.client_id)},
            )
        return account

    async def close_client(self, client_id: UUID, *, performed_by: UUID) -> Client:
        """Close the client: pay out and close every account, disable its login; return it.

        Each open account with money gets a CLOSING_PAYOUT ("paid out externally") that takes
        it to zero; then every open account is closed, the client becomes CLOSED and its login
        inactive. Accounts closed earlier are left as they are. Everything, including one
        ACCOUNT_CLOSED audit entry per account closed and one CLIENT_CLOSED entry, is stored in
        one unit of work: all of it, or nothing. History stays readable.

        Holds the client's lock (no account can be opened meanwhile) and every account's lock,
        in sorted ID order, so no deposit or transfer can slip in between a payout and the
        commit. performed_by is the admin, recorded on the payouts and the audit entries.

        Raises:
            TypeError: If client_id or performed_by is not a UUID.
            ValueError: If the clock does not return a UTC datetime (nothing is stored).
            ClientNotFoundError: If no client has this ID.
            ClientClosedError: If the client is already closed.
            RuntimeError: If the client has no login: a broken invariant, not bad input.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_client_exists(client_id)  # before any lock: no lock for unknown IDs
        # A variable number of locks, so no fixed `async with (a, b, uow)`: AsyncExitStack
        # enters them one at a time and exits them in reverse order, exactly like nested
        # `async with` blocks, also when an error or a cancellation interrupts it halfway.
        # Entered: client lock, account locks (sorted), unit of work; so the unit of work
        # commits first and every lock is released after the commit.
        async with AsyncExitStack() as stack:
            # A bare await: Lock.__aenter__ returns None, and assigning it fails mypy --strict.
            await stack.enter_async_context(self._client_lock_for(client_id))
            # Read under the client lock, never before it: open_account takes that lock too, so
            # no account can be opened for this client from here on, and this list is final.
            account_ids = await self._account_ids_of(client_id)
            # The global order every multi-lock operation uses (Bank.transfer too): sorted IDs.
            for account_id in sorted(account_ids):
                await stack.enter_async_context(self._lock_for(account_id))
            uow = await stack.enter_async_context(self._new_uow())  # UnitOfWork: keep it
            client = await uow.clients.get(client_id)
            # Before the login lookup, on purpose: a client closed or anonymised (CR 15, no
            # login) must give ClientClosedError, not the RuntimeError below.
            client.close()  # ClientClosedError: nothing is staged yet
            user = await uow.users.get_by_client(client_id)
            if user is None:
                # create_client stores a client and its login in one unit of work, so this is a
                # bug, not a request error: a 500, never the 401 that UserNotFoundError maps to.
                raise RuntimeError(f"Client {client_id} has no login")
            user.deactivate()
            closed: list[Account] = []
            for account_id in account_ids:  # opening order; only accounts whose lock we hold
                account = await uow.accounts.get(account_id)
                if account.status is AccountStatus.CLOSED:
                    continue  # closed earlier by close_account: empty, and already logged
                if account.balance.amount > 0:
                    payout = account.pay_out(
                        client=client, performed_by=performed_by, clock=self._clock
                    )
                    await uow.transactions.append(payout)
                account.close()
                await uow.accounts.update(account)
                closed.append(account)
            await uow.clients.update(client)
            await uow.users.update(user)
            for account in closed:  # one entry per account: details stay str -> str (CR 13)
                await self._audit(
                    uow,
                    AuditAction.ACCOUNT_CLOSED,
                    target_id=account.id,
                    performed_by=performed_by,
                    details={"client_id": str(client_id)},
                )
            await self._audit(
                uow,
                AuditAction.CLIENT_CLOSED,
                target_id=client_id,
                performed_by=performed_by,
                details={"user_id": str(user.id)},  # the disabled login's ID, never its username
            )
        return client

    async def anonymise_client(self, client_id: UUID, *, performed_by: UUID) -> Client:
        """Hard close: erase a closed client's personal data, for good; return the client.

        The name becomes ANONYMISED_CLIENT_NAME and the status ANONYMISED, the login is
        deleted (its username becomes free), and the client's name snapshots in the ledger
        are redacted. Every ledger entry stays, with its IDs, amounts and balances. All of
        it, and a CLIENT_ANONYMISED audit entry, is stored in one unit of work.

        Holds the client's lock only: every write to a client or its login holds that lock,
        and a closed client's balances and ledger entries can no longer change, so no account
        lock is needed.

        Raises:
            TypeError: If client_id or performed_by is not a UUID.
            ValueError: If the clock does not return a UTC datetime (nothing is stored).
            ClientNotFoundError: If no client has this ID.
            ClientAnonymisedError: If the client is already anonymised.
            ClientNotClosedError: If the client is not closed.
            RuntimeError: If the closed client has no login: a broken invariant.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_client_exists(client_id)  # before the lock: no lock for unknown IDs
        async with self._client_lock_for(client_id), self._new_uow() as uow:
            client = await uow.clients.get(client_id)
            client.anonymise()  # may raise: nothing is staged yet, so nothing is logged
            user = await uow.users.get_by_client(client_id)
            if user is None:
                # create_client stores a client with its login, and only this method deletes
                # one, in the same unit that sets ANONYMISED: a bug, never a 401.
                raise RuntimeError(f"Client {client_id} has no login")
            await uow.users.delete(user.id)
            # client.name rather than the constant: one source, so the client and its ledger
            # can't disagree.
            await uow.transactions.redact_client_name(client_id, placeholder=client.name)
            await uow.clients.update(client)
            await self._audit(
                uow,
                AuditAction.CLIENT_ANONYMISED,
                target_id=client_id,
                performed_by=performed_by,
                details={"user_id": str(user.id)},  # the deleted login's ID, never its username
            )
        return client

    async def _require_account_exists(self, account_id: UUID) -> None:
        """Raise AccountNotFoundError for an unknown ID. Call before taking the account's lock.

        Locks are never removed, and a defaultdict creates an entry on any [] read, so a lock
        for an unknown ID would stay for good.
        """
        async with self._new_uow() as uow:  # read-only: nothing staged, the commit is a no-op
            await uow.accounts.get(account_id)

    async def _require_client_exists(self, client_id: UUID) -> None:
        """Raise ClientNotFoundError for an unknown ID. Call before taking the client's lock."""
        async with self._new_uow() as uow:  # read-only, like _require_account_exists
            await uow.clients.get(client_id)

    async def _account_ids_of(self, client_id: UUID) -> list[UUID]:
        """The client's account IDs in opening order, read in a short unit of work of its own.

        Safe to use after the unit of work ends, once the client's lock is held: no account
        can be opened for the client meanwhile, accounts are never deleted, and an account's
        client_id never changes.
        """
        async with self._new_uow() as uow:
            return [account.id for account in await uow.accounts.list_by_client(client_id)]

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

    # contextlib's @contextmanager, not @asynccontextmanager: claiming never waits, and an async
    # one would suggest that it might. The generator runs up to `yield` on entering the `with`,
    # and the rest (here the `finally`) on leaving it.
    @contextmanager
    def _claim(self, request: _KeyedRequest | None) -> Iterator[None]:
        """Hold the request's (user, key) for the block; IdempotencyKeyInUseError if taken.

        No key: nothing to claim.
        """
        if request is None:
            yield
            return
        claim = (request.user_id, request.key)
        if claim in self._keys_in_flight:  # no await between this check and the add below
            raise IdempotencyKeyInUseError()
        self._keys_in_flight.add(claim)
        try:
            yield
        finally:  # also on an error or a cancellation: the key is free for the next retry
            self._keys_in_flight.remove(claim)

    async def _replay(self, uow: UnitOfWork, request: _KeyedRequest | None) -> Transaction | None:
        """The transaction an earlier request with this key made, or None if it must run now.

        Raises:
            IdempotencyKeyReusedError: If the key's live record is for a different request.
        """
        if request is None:
            return None
        record = await uow.idempotency.get(request.user_id, request.key)
        if record is None or record.is_expired(self._clock()):
            return None  # never used, or forgotten: an expired record is overwritten below
        if record.fingerprint != request.fingerprint:
            raise IdempotencyKeyReusedError()
        return await uow.transactions.get(record.transaction_id)  # the ledger: one source of truth

    async def _remember(
        self, uow: UnitOfWork, request: _KeyedRequest | None, transaction: Transaction
    ) -> None:
        """Stage the record in the operation's unit of work: stored with the money or not at all."""
        if request is None:
            return
        record = IdempotencyRecord(
            user_id=request.user_id,
            key=request.key,
            fingerprint=request.fingerprint,
            transaction_id=transaction.id,
            expires_at=transaction.timestamp + IDEMPOTENCY_KEY_TTL,
        )
        await uow.idempotency.save(record)

    async def _audit(
        self,
        uow: UnitOfWork,
        action: AuditAction,
        *,
        target_id: UUID,
        performed_by: UUID,
        details: Mapping[str, str],
    ) -> None:
        """Stage the action's entry in the action's own unit of work: logged with it, or not at all.

        Called last in the block, after the action's own writes, like _remember.
        """
        entry = AuditEntry(
            timestamp=self._clock(),
            performed_by=performed_by,
            action=action,
            target_id=target_id,
            details=details,
        )
        await uow.audit_log.append(entry)

    def _lock_for(self, account_id: UUID) -> asyncio.Lock:
        """Return the account's lock, creating it on first use.

        Safe without a lock of its own: there is no await between the lookup and the insert,
        so no other task can run in between.
        """
        return self._locks[account_id]

    def _client_lock_for(self, client_id: UUID) -> asyncio.Lock:
        """Return the client's lock, creating it on first use (no await: no race)."""
        return self._client_locks[client_id]

    # No __str__: Bank has no user-facing text, so str() falls back to __repr__. The repr shows
    # the dependencies, not counts: counting would need an await, and __repr__ can't await.
    @override
    def __repr__(self) -> str:
        return f"Bank(new_uow={self._new_uow!r}, clock={self._clock!r})"


def _require_uuid(value: UUID, name: str) -> None:
    """Raise TypeError if ``value`` is not a UUID (guards untyped callers: JSON, REPL)."""
    if not isinstance(value, UUID):
        raise TypeError(f"{name} must be a UUID, not {type(value).__name__}")


def _require_page(limit: int, offset: int) -> None:
    """Raise unless limit is 1 to AUDIT_LOG_MAX_LIMIT and offset is 0 or more, both ints.

    Python callers bypass the API's query model, so Bank checks the same rules.
    """
    for name, value in (("limit", limit), ("offset", offset)):
        # bool is a subclass of int: without the first check, True would be a limit of 1.
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an int, not {type(value).__name__}")
    if not 1 <= limit <= AUDIT_LOG_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {AUDIT_LOG_MAX_LIMIT}, got {limit}")
    if offset < 0:
        raise ValueError(f"offset must not be negative, got {offset}")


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


def _require_money(money: Money) -> None:
    """Raise TypeError if money is not Money (keyed calls: the fingerprint reads it early).

    The same message as Account's check, which unkeyed calls reach after the lookup.
    """
    if not isinstance(money, Money):
        raise TypeError(f"Account operations take Money, not {type(money).__name__}")


def _require_title(title: str | None) -> None:
    """Raise TypeError if title is neither a str nor None, with the domain's own message.

    Only the type (keyed transfers fingerprint the title early): the length and emptiness rules
    stay in Account, after the lookup. The message copies account._validated_title's.
    """
    if title is not None and not isinstance(title, str):
        raise TypeError(f"Transfer title must be a str or None, not {type(title).__name__}")


def _require_idempotency_key(key: str) -> None:
    """Raise TypeError for a non-str, ValueError for a key that breaks the pattern.

    The message never contains the key: it is client input.
    """
    _require_str(key, "idempotency_key")
    if not IDEMPOTENCY_KEY_PATTERN.fullmatch(key):
        raise ValueError("idempotency_key must be 1 to 255 visible ASCII characters (no spaces)")


def _money_parts(money: Money) -> tuple[str, str]:
    """The amount as a value ("10.50" for both 10.5 and 10.50) and the currency code.

    Exact: Money never has more than two decimal places, so :.2f only adds zeros.
    """
    return f"{money.amount:.2f}", money.currency.value


def _as_utc(bound: datetime | None) -> datetime | None:
    """Return the bound converted to UTC; None stays None.

    Only for bounds the ledger has already validated: astimezone() on a naive datetime would
    silently assume the machine's local zone.
    """
    return None if bound is None else bound.astimezone(UTC)
