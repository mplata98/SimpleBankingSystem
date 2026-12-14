# Plan for CR-014: Closing accounts and clients (soft close)

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

An admin can now end a relationship with a client, without deleting anything:

- **Close one account** (`POST /api/v1/accounts/{id}/close`): only when its balance is exactly
  zero. It becomes `CLOSED`, every later deposit, withdrawal or transfer on it is refused
  (`409 account_closed`, which exists since CR 03/CR 10), and its history stays.
- **Close a whole client** (`POST /api/v1/clients/{id}/close`): every open account that still
  holds money gets a `CLOSING_PAYOUT` ledger entry that takes it to zero ("paid out
  externally": money leaves the bank, with no real payment integration). Then every account
  is closed, the client becomes `CLOSED`, and its customer login is disabled
  (`is_active = False`). All of it is **one unit of work**: either everything is stored, or
  nothing is.
- Closed clients and accounts **stay readable by admins**: `GET /clients/{id}`,
  `GET /accounts/{id}`, the statement, the balances report.
- Closing something that is already closed is a **409**.
- Both actions are written to the **audit log** (CR 13), in the action's own unit of work.

The core is already in place: `AccountStatus.CLOSED` and the "a closed account rejects every
operation" check (CR 03), `TransactionType.CLOSING_PAYOUT` (CR 03, a debit since CR 08),
`ClientStatus.CLOSED` (CR 02), `User.is_active` and "an inactive user can't log in or act"
(CR 11), and `AuditAction.ACCOUNT_CLOSED` / `CLIENT_CLOSED` (CR 13). What is missing is the
behaviour that *gets* there: domain methods (`Account.close`, `Account.pay_out`,
`Client.close`, `User.deactivate`), two `Bank` methods, two endpoints, and the locking that
keeps them safe next to concurrent money operations.

Decisions already made by earlier CRs that this plan applies:

- **CR 02 Q5 / CR 03 Q5:** `Client.status` and `Account.status` were plain attributes "until
  CR 14 adds `close()`". They become read-only properties now, and no reader changes.
  `User.is_active` (CR 11, "a plain attribute: CR 14 disables the login") follows (Q11).
- **CR 05 note:** `open_account` and `rename_client` must reject a closed client, and client
  writes must be serialised (a rename racing a close would write back `status=ACTIVE`). This
  plan adds a **per-client lock** (Q5, Q6).
- **CR 06 / CR 10 notes:** `close_account` is a read-check-write (balance must be zero), so it
  takes the account's lock, after an existence check that runs before the lock.
- **CR 07 note:** closing a client locks all its accounts, a variable number of locks:
  `contextlib.AsyncExitStack`, in sorted ID order.
- **CR 09 note:** new exceptions need `DOMAIN_ERROR_CODES` entries (the completeness test);
  the hierarchy stays flat, so the exact-class lookup still works.
- **CR 11 notes:** `UserRepository.update` and a lookup by client; `close_account` needs
  `AdminDep` on the otherwise open `/accounts` router; the 403 table grows; revisit the
  `UserNotFoundError` → 401 mapping (Q10); "any new user write holds `_users_lock`" is
  revisited (Q7).
- **CR 12 note:** the close endpoints take no `Idempotency-Key`; a repeated close is a 409. A
  keyed retry of an operation that succeeded *before* the close still replays (Q16).
- **CR 13 notes:** `close_account` / `close_client` take `performed_by: UUID` and call `_audit`
  last in their block; one `ACCOUNT_CLOSED` entry per account plus one `CLIENT_CLOSED`; no
  payout amounts in `details`; fail each write in turn; extend
  `test_audit_log_holds_no_personal_data`.
- **CR 16 is dropped:** storage is in memory only. Nothing here is planned for a database,
  though the lock shapes follow the "short read-only unit, then the lock, then a fresh unit"
  rule that a database would need.

## Open questions

The owner pre-approved autopilot plans, so each question has a default that this plan uses.
**Flagged** marks a default that changes the agreed design or departs from the CR's wording.
**Owner** marks one the owner should confirm; the default stands until they reply (Q5 to Q7
are with the owner).

| # | Question | Default (used by this plan) |
| --- | --- | --- |
| Q1 | What do the close endpoints return? | **`200 OK` with the closed resource:** `AccountOut` for an account, `ClientOut` for a client (status `CLOSED`). Not `201` (nothing is created) and not `204` (the new status is useful to show). The payouts are not in the client response; they are in each account's statement. |
| Q2 | Which codes for "already closed"? | **Account: the existing `409 account_closed`** (`AccountClosedError`, message `Account <id> is closed`): it already means "this needs an open account". **Client: a new `409 client_closed`** (`ClientClosedError`, `Client <id> is closed`). Balance not zero: the CR's **`409 account_not_empty`** (`AccountNotEmptyError`). |
| Q3 | How is "paid out externally" recorded? | **As the `CLOSING_PAYOUT` entry's `title`: the fixed text `"Paid out externally"`** (`CLOSING_PAYOUT_TITLE` in `transaction.py`), so statements, `str(transaction)` and `TransactionOut` show it with no schema change. This widens `title` from "a transfer's title" to "a transfer's title or a payout's note" (comments in `transaction.py` and `api/schemas/transactions.py`). No destination is recorded (there is no integration). |
| Q4 | How does a closed client's login behave? | **Exactly like any inactive user (CR 11):** logging in gives `401 not_authenticated` with `Incorrect username or password`, the same as a wrong password (the password is still verified first, so timing reveals nothing), and an existing token is rejected on its next request with `Could not validate credentials`, because every request re-reads the user. No separate "your account is closed" message: whoever holds the password would learn the client's state. **The username stays taken:** the login is kept (disabled, not deleted), and usernames are unique across all users, so `ann.smith` can't be registered again until CR 15 deletes the login. That keeps the record unambiguous for audits. |
| Q5 | **Flagged, Owner (beyond the CR's wording, from the CR 05 note).** May a closed client be renamed, or get a new account? | **No: both raise `ClientClosedError` (`409 client_closed`).** A new open account under a closed client would break "every account is closed"; a rename would change a closed record (CR 15's anonymise replaces the name through its own method). The rules live in the domain: `Client.rename` and `Account.open` check the client's status. |
| Q6 | **Flagged, Owner: changes the concurrency design in `architecture.md`.** How are client writes serialised? | **A per-client `asyncio.Lock`** (`Bank._client_locks`, a second registry like `_locks`), taken by `rename_client`, `open_account` and `close_client`, each after an existence check, enclosing the commit. **New global lock order: a client's lock first, then account locks in sorted ID order; never a client lock while holding an account lock.** The architecture says today that "`open_account` and `rename_client` take no lock"; that sentence changes. Why: see Reasoning §3. |
| Q7 | **Flagged, Owner: departs from the CR 11 note** ("any new user write holds `_users_lock`"). Does disabling the login take `_users_lock`? | **No.** That lock protects one invariant, unique usernames, and deactivating changes no username (`username` is `Final`). The one write to an existing user is serialised by the client's lock instead (CR 15's login delete will hold it too). Taking `_users_lock` would add a third lock to the order for no invariant. |
| Q8 | What `details` do the entries carry? | `ACCOUNT_CLOSED`: `{"client_id": "<id>"}`, both from `close_account` and for each account `close_client` closes. `CLIENT_CLOSED`: `{"user_id": "<the disabled login's ID>"}`, mirroring `CLIENT_CREATED`. IDs only (CR 13 Q1), no amounts: the payouts are ledger entries with `performed_by` (CR 13 AC 5). |
| Q9 | What does `close_client` do with accounts that are already closed, or open at zero? | **Already closed: skipped**, with no second `ACCOUNT_CLOSED` entry (they were closed, empty and logged by `close_account`). **Open at zero: closed without a payout** (no zero-amount entries in the ledger). A client without accounts can be closed too. |
| Q10 | The `UserNotFoundError` → `401` mapping (CR 11 follow-up). | **Admin code never raises `UserNotFoundError`:** the new `UserRepository.get_by_client` returns `User \| None` (CR 15 will make "no login" normal for anonymised clients). A client without a login is a broken invariant (`create_client` stores both in one unit of work), so `close_client` raises `RuntimeError` there: a `500 internal_error` with a generic detail, never a misleading 401. The 401 safety-net mapping stays, but gets a **fixed detail** (`Could not validate credentials`) so a 401 can never carry a user ID (CR 11 code review N1). |
| Q11 | `status` / `is_active`: read-only properties? | **Yes, all three.** `Client.status` and `Account.status` change only through `close()`; `User.is_active` only through `deactivate()`, which is one-way (no reopening, CR scope "Out"). **The asymmetry is deliberate:** `deactivate()` is idempotent, while a second `Client.close()` / `Account.close()` raises, because closing twice is a request error with a 409 (AC4), and there is no endpoint or error code for "deactivate a login". The readers stay `client.status`, `account.status`, `user.is_active`. |
| Q12 | May a customer close their own account? | **No: `403 forbidden`.** The CR says "(admin)". |
| Q13 | Check order? | `close_account`: ID guards (`TypeError`), unknown account (`AccountNotFoundError`, before the lock), the lock, then `AccountClosedError`, then `AccountNotEmptyError`. `close_client`: ID guards, unknown client (`ClientNotFoundError`, before any lock), the locks, then `ClientClosedError` (before the login lookup, so a CR 15 anonymised client, which has no login, gets `ClientClosedError`, not `RuntimeError`). Over HTTP the token (401) and role (403) come first, then the path's UUID (422). |
| Q14 | Does closing the last account close the client? | **No.** Closing an account is about that account; the client stays `ACTIVE` and may get new accounts. Only `close_client` closes a client. |
| Q15 | One timestamp for the whole client close? | **No: each entry calls the clock**, as `open_account` already does for its deposit and its audit entry (CR 13 Risks). With the real clock the payouts and entries may differ by microseconds, which is truthful; tests use a fixed clock. |
| Q16 | What does a keyed retry (CR 12) do after the account was closed? | **A retry with the same `Idempotency-Key` of an operation that succeeded before the close replays the original transaction** (no money moves); **any new operation gets `409 account_closed`**. `_replay` runs before the domain checks, as it does today. A retry is not a "further operation" (AC1): it asks "what happened to my request?", and the IETF Idempotency-Key draft and Stripe both return the stored response. Turning it into a 409 would tell a client that a request which really succeeded had failed. Over HTTP only an admin can still retry (the customer's login is disabled). |

## Design

### Layers

No new layer. One concurrency addition (Q6), stated here because it changes `architecture.md`:

```
POST /accounts/{id}/close ─▶ routes/accounts.py (AdminDep on the route) ─▶ Bank.close_account
    exists? (own uow) ─▶ [account lock ─▶ uow: Account.close(); update; _audit] ─▶ commit, unlock

POST /clients/{id}/close ─▶ routes/clients.py (require_admin on the router) ─▶ Bank.close_client
    exists? (own uow) ─▶ [client lock ─▶ account IDs (own uow) ─▶ account locks, sorted
        ─▶ uow: Client.close(); User.deactivate(); per account: pay_out()? + close();
           updates; payouts; _audit × (n + 1)] ─▶ commit, unlock all (reverse order)
```

- **Domain (sync):** `Client.close()`, `Account.close()`, `Account.pay_out()`,
  `User.deactivate()`; read-only `status` / `is_active`; `Client.rename` and `Account.open`
  reject a closed client; two exceptions.
- **Repository (async):** `UserRepository.update` and `get_by_client`.
- **Service (async):** `Bank.close_account`, `Bank.close_client`, the client-lock registry;
  `rename_client` and `open_account` take the client's lock.
- **API:** two routes, two error codes, a fixed detail for the `UserNotFoundError` fallback.

### Domain

**`exceptions.py`** (both direct subclasses of `BankingError`, so the exact-class lookup in
`errors.py` and the `__subclasses__()` completeness test keep working):

```python
class AccountNotEmptyError(BankingError):
    """An account that still holds money was to be closed (409)."""

    def __init__(self, account_id: UUID, balance: "Money") -> None:
        super().__init__(
            f"Account {account_id} still holds {balance}; only an empty account can be closed"
        )
        self.account_id = account_id
        self.balance = balance


class ClientClosedError(BankingError):
    """The client is closed: it can't be closed again, renamed, or get a new account (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is closed")
        self.client_id = client_id
```

Both are re-exported from `banking/__init__.py` and listed in `__all__`.

**`client.py`** (final shape; step 2 first adds `close()` writing the plain attribute, step 11
makes it a property):

```python
class Client:
    __slots__ = ("_name", "_status", "id")

    def __init__(self, name: str) -> None:
        self._name = _validated_name(name)
        self.id: Final[UUID] = uuid4()
        self._status = ClientStatus.ACTIVE

    @property
    def status(self) -> ClientStatus:
        """ACTIVE, or CLOSED after close(). Changes only through close()."""
        return self._status

    def close(self) -> None:
        """Mark the client closed, for good (there is no reopening).

        The client holds no money: Bank pays out and closes its accounts, and disables its
        login, in the same unit of work.

        Raises:
            ClientClosedError: If the client is not active.
        """
        self._require_active()
        self._status = ClientStatus.CLOSED

    def rename(self, new_name: str) -> None:
        """...as today, plus:

        Raises:
            ClientClosedError: If the client is closed (checked before the name).
            ...
        """
        self._require_active()  # a closed client's record is frozen; CR 15 anonymises instead
        self._name = _validated_name(new_name)

    def _require_active(self) -> None:
        """Raise ClientClosedError unless the client is ACTIVE (CR 15 adds ANONYMISED)."""
        if self._status is not ClientStatus.ACTIVE:
            raise ClientClosedError(self.id)
```

`is not ClientStatus.ACTIVE` rather than `is ClientStatus.CLOSED`: when CR 15 adds `ANONYMISED`,
an anonymised client is rejected too with no change here.

**`user.py`:**

```python
    __slots__ = ("_is_active", "client_id", "id", "password_hash", "role", "username")
    ...
        self._is_active = True

    @property
    def is_active(self) -> bool:
        """True until deactivate(): an inactive user can't log in and may operate nothing."""
        return self._is_active

    def deactivate(self) -> None:
        """Disable this login for good (a closed client's). Deactivating twice changes nothing.

        Takes effect at once: the API re-reads the user on every request, so even a token that
        has not expired yet stops working.
        """
        self._is_active = False
```

**`transaction.py`:** one constant; the `title` field comment becomes "a transfer's title, or a
closing payout's note".

```python
CLOSING_PAYOUT_TITLE: Final = "Paid out externally"
"""The title of every CLOSING_PAYOUT: the money left the bank (there is no real integration)."""
```

**`account.py`** (final shape):

```python
class Account:
    __slots__ = ("_balance", "_status", "client_id", "currency", "id")

    @property
    def status(self) -> AccountStatus:
        """OPEN, or CLOSED after close(). Changes only through close()."""
        return self._status

    @classmethod
    def open(cls, client: Client, currency: Currency, initial_balance: Money, *,
             performed_by: UUID, clock: Clock = utc_now) -> tuple[Self, Transaction | None]:
        # ...the existing type checks, then, before the currency and the amount:
        if client.status is not ClientStatus.ACTIVE:
            raise ClientClosedError(client.id)  # types first, then state, then amounts
        ...

    def close(self) -> None:
        """Close the account. Only an empty account can be closed; a closed one stays closed.

        The history stays in the ledger. A closed account rejects every operation.

        Raises:
            AccountClosedError: If the account is already closed.
            AccountNotEmptyError: If the balance is not zero.
        """
        if self._status is AccountStatus.CLOSED:
            raise AccountClosedError(self.id)
        if self._balance.amount != 0:  # Decimal compares by value: 0.00 == 0
            raise AccountNotEmptyError(self.id, self._balance)
        self._status = AccountStatus.CLOSED

    def pay_out(
        self, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction:
        """Pay the whole balance out of the bank; return the CLOSING_PAYOUT. Not stored here.

        Used when a client is closed: the money leaves the bank ("paid out externally"; there is
        no real payment integration) and the balance becomes zero, so the account can then be
        closed. ``client`` and ``clock`` work as in deposit().

        Raises:
            TypeError: If client is not a Client.
            ValueError: If client does not own this account, or the clock does not return a
                UTC datetime.
            AccountClosedError: If the account is closed.
            InvalidAmountError: If the balance is zero: there is nothing to pay out.
        """
        # The balance is the amount, so the usual checks apply unchanged. A zero balance fails
        # require_positive, which is right: a payout of nothing is not a payout.
        self._check_operation(self._balance, client)
        return self._record(
            TransactionType.CLOSING_PAYOUT,
            self._balance,
            Money(Decimal("0"), self.currency),
            client,
            performed_by,
            clock,
            title=CLOSING_PAYOUT_TITLE,
        )
```

`_record` gains a keyword `title: str | None = None` that it passes to `_entry`, and its
docstring now names three callers (deposit, withdraw, pay_out). "Build first, assign last" is
unchanged: the entry is built (clock included) before the balance is set to zero.
`AccountStatus`'s docstring loses "CR 14 adds closing".

### Repository

`repositories.py`, `UserRepository` (the class docstring loses "There is no update() yet"):

```python
    async def update(self, user: User) -> None:
        """Stage the user's new state (replaces the stored one).

        Raises:
            TypeError: If user is not a User.
            UserNotFoundError: If no user has this ID.
        """
        ...

    async def get_by_client(self, client_id: UUID) -> User | None:
        """Return a copy of the client's customer login, or None if the client has none.

        None rather than an error, like IdempotencyRepository.get: from CR 15 an anonymised
        client has no login, which is normal. (And UserNotFoundError means 401 at the API.)
        """
        ...
```

`InMemoryUserRepository`:

```python
    async def update(self, user: User) -> None:
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        if user.id not in self._view:
            raise UserNotFoundError(user.id)
        # No username check: username is Final, so an update can't change it.
        self._view[user.id] = copy.deepcopy(user)

    async def get_by_client(self, client_id: UUID) -> User | None:
        # O(n), like get_by_username: fine in memory (a database would index client_id).
        found = next((user for user in self._view.values() if user.client_id == client_id), None)
        return None if found is None else copy.deepcopy(found)
```

### Service: `Bank`

New imports: `AsyncExitStack` (next to `contextmanager`), `AccountStatus`. New state in
`__init__`:

```python
        # One lock per client (CR 14) for the writes that change a client or the set of its
        # accounts: rename_client, open_account and close_client. Always taken *before* any
        # account lock and never while holding one, so it can't close a cycle with a transfer.
        # A registry of its own: client and account IDs never share a lock by accident.
        self._client_locks: Final[defaultdict[UUID, asyncio.Lock]] = defaultdict(asyncio.Lock)
```

```python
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
```

Private helpers (each a short read-only unit of work, like `_require_accessible`):

```python
    async def _require_account_exists(self, account_id: UUID) -> None:
        """Raise AccountNotFoundError for an unknown ID. Call before taking the account's lock.

        Locks are never removed, and a defaultdict creates an entry on any [] read, so a lock
        for an unknown ID would stay for good.
        """
        async with self._new_uow() as uow:  # read-only: nothing staged, the commit is a no-op
            await uow.accounts.get(account_id)

    async def _require_client_exists(self, client_id: UUID) -> None:
        """Raise ClientNotFoundError for an unknown ID. Call before taking the client's lock."""
        async with self._new_uow() as uow:
            await uow.clients.get(client_id)

    async def _account_ids_of(self, client_id: UUID) -> list[UUID]:
        """The client's account IDs in opening order, read in a short unit of work of its own.

        Safe to use after the unit of work ends, once the client's lock is held: no account
        can be opened for the client meanwhile, accounts are never deleted, and an account's
        client_id never changes.
        """
        async with self._new_uow() as uow:
            return [account.id for account in await uow.accounts.list_by_client(client_id)]

    def _client_lock_for(self, client_id: UUID) -> asyncio.Lock:
        """Return the client's lock, creating it on first use (no await: no race)."""
        return self._client_locks[client_id]
```

`rename_client` and `open_account` keep their signatures and gain the pre-check and the
client's lock around their existing block (one line each, like `create_client`'s
`async with self._users_lock, self._new_uow() as uow:`):

```python
        await self._require_client_exists(client_id)  # before the lock
        # The client's lock encloses the commit: without it, a rename racing close_client
        # writes back the whole client, status ACTIVE included, and open_account could add an
        # open account to a client that close_client is closing.
        async with self._client_lock_for(client_id), self._new_uow() as uow:
            ...  # unchanged body; Client.rename / Account.open now raise ClientClosedError
```

Their `Raises` sections gain `ClientClosedError`. The class docstring gains a "Closing (CR 14)"
paragraph and lists `close_account` / `close_client` among the admin methods that check no
role.

**The actor snapshot (review S7).** `_require_accessible` checks `actor.can_operate(account)`
on the request's `User` before the account lock. From CR 14, one fact it reads *can* change
before the lock is taken: `is_active`. That stays safe because deactivation happens only in
`close_client`, which closes **every account of that login's client in the same commit, under
those accounts' locks**: an in-flight customer operation that passed the check then gets
`AccountClosedError` inside the lock, so no money moves after the close. The architecture's
"can never become false" sentence is rewritten to say exactly this, and that any future
deactivation without closing the accounts (for example disabling an admin) must re-check the
actor under the lock.

**mypy notes.** `AsyncExitStack.enter_async_context` takes any
`AbstractAsyncContextManager[T, ...]` and returns `T`; typeshed declares that class a
`Protocol`, so `asyncio.Lock` (its `__aenter__` returns `None`) and our `UnitOfWork` Protocol
(`__aenter__` returns `Self`) both match structurally, and `uow` is typed `UnitOfWork`
([typeshed `contextlib.pyi`](https://github.com/python/typeshed/blob/main/stdlib/contextlib.pyi)).
Assigning the lock's result (`held = await stack.enter_async_context(lock)`) fails `--strict`
with `func-returns-value` (plan review 1 N3), hence the bare `await` and its comment.

### API

`schemas/problems.py`, `ErrorCode` (a "Closing (CR 14)" group):

```python
    ACCOUNT_NOT_EMPTY = "account_not_empty"
    CLIENT_CLOSED = "client_closed"
```

`errors.py`: `PROBLEM_TYPES` gets `ProblemType(HTTPStatus.CONFLICT, "Account not empty")` and
`ProblemType(HTTPStatus.CONFLICT, "Client closed")`; `DOMAIN_ERROR_CODES` gets
`AccountNotEmptyError` and `ClientClosedError`. The fallback detail (Q10):

```python
from banking.api.security import INVALID_CREDENTIALS

DOMAIN_ERROR_DETAILS: Final[Mapping[type[BankingError], str]] = {
    # UserNotFoundError's message can hold a user ID. get_current_user and authenticate catch
    # it, so no request reaches this today; if one ever does, its 401 reads like any other.
    UserNotFoundError: INVALID_CREDENTIALS,
}
"""A fixed detail for the few exceptions whose message must not reach a client."""

    # in handle_banking_error:
        detail = DOMAIN_ERROR_DETAILS.get(type(exc), str(exc))
        return _known_problem(DOMAIN_ERROR_CODES[type(exc)], detail)
```

`errors.py` importing `api.security` creates no cycle (`security` imports only the domain,
`bank`, `jwt`, `pwdlib`, `pydantic`).

`routes/accounts.py`:

```python
@router.post(
    "/{account_id}/close",
    responses=problem_responses(
        ErrorCode.FORBIDDEN,
        ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.ACCOUNT_CLOSED,
        ErrorCode.ACCOUNT_NOT_EMPTY,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def close_account(account_id: UUID, bank: BankDep, admin: AdminDep) -> AccountOut:
    """Close an empty account (admins only); its history stays readable."""
    # AdminDep on this one route: the /accounts router is open to customers, so the role is
    # checked here. FastAPI resolves it before the path parameter, so a customer gets a 403.
    account = await bank.close_account(account_id, performed_by=admin.id)
    return AccountOut.from_domain(account)
```

The module docstring says "Open to every logged-in user, except closing (admins only)".

`routes/clients.py` (the router's `require_admin` already guards it):

```python
@router.post(
    "/{client_id}/close",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.CLIENT_CLOSED, ErrorCode.VALIDATION_ERROR
    ),
)
async def close_client(client_id: UUID, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Close the client: pay out and close every account, and disable its login."""
    return ClientOut.from_domain(await bank.close_client(client_id, performed_by=admin.id))
```

`rename_client` and `open_account` add `ErrorCode.CLIENT_CLOSED` to their `responses=`. No
schema changes: `ClientOut.status` and `AccountOut.status` already allow `CLOSED`, and
`TransactionOut` already shows `type` and `title`; only `TransactionOut.title`'s comment is
widened (Q3; it has no `Field(description=...)`, so `/docs` needs no change).

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | New `AccountNotEmptyError`, `ClientClosedError` |
| `src/banking/__init__.py` | Re-export both, `__all__` |
| `src/banking/client.py` | `close()`, `_require_active()`, `rename()` rejects a closed client; `status` read-only property (`_status` slot) |
| `src/banking/user.py` | `deactivate()`; `is_active` read-only property (`_is_active` slot) |
| `src/banking/transaction.py` | `CLOSING_PAYOUT_TITLE`; `title` comment; drop the `# CR 14` marker |
| `src/banking/account.py` | `close()`, `pay_out()`; `open()` rejects a closed client; `_record(title=)`; `status` read-only property (`_status` slot) |
| `src/banking/audit.py` | Drop the `# CR 14` markers on the two actions (now emitted) |
| `src/banking/repositories.py` | `UserRepository.update`, `get_by_client`; docstring |
| `src/banking/in_memory/user_repository.py` | Both methods |
| `src/banking/bank.py` | `_client_locks`, `_client_lock_for`, `_require_account_exists`, `_require_client_exists`, `_account_ids_of`, `close_account`, `close_client`; `rename_client` / `open_account` take the client lock; docstrings |
| `src/banking/api/schemas/problems.py` | Two `ErrorCode`s |
| `src/banking/api/schemas/transactions.py` | `title` comment: "a transfer's title, or a closing payout's note" (review S7) |
| `src/banking/api/errors.py` | Two `PROBLEM_TYPES`, two `DOMAIN_ERROR_CODES`, `DOMAIN_ERROR_DETAILS` |
| `src/banking/api/routes/accounts.py` | `POST /{account_id}/close` with `AdminDep`; docstring |
| `src/banking/api/routes/clients.py` | `POST /{client_id}/close`; `client_closed` on rename and open-account |
| `tests/test_exceptions.py` | Messages of the two new exceptions |
| `tests/test_client.py` | Close, close twice, rename closed, status read-only |
| `tests/test_user.py` | Deactivate, idempotent, read-only; `test_can_operate` parametrizes an `arrange` callable (`keep_active` / `User.deactivate`) instead of assigning `is_active` (review S1) |
| `tests/test_account.py` | Close, not empty, close twice, pay_out, open for a closed client, read-only status; lines 224 and 602 use a closed empty account |
| `tests/in_memory/test_in_memory_user_repository.py` | `update`, `get_by_client`; line 110 uses `deactivate()` |
| `tests/test_bank.py` | `close_account`, `close_client`, client-lock, "no lock behind" and race tests; counting fakes for clients, users and the audit log; `CrashingUsers` gains `update` / `get_by_client`; uses of `close_in_storage` (lines 1100, 1669) switch to `close_client_of`; line 1378 uses `deactivate()`; extended no-personal-data test; `test_concurrent_admin_actions_lose_no_audit_entry` renames ten *different* clients (review S2); keyed retry after close (Q16) |
| `tests/helpers.py` | `close_in_storage` replaced by `close_client_of(bank, account)` |
| `tests/api/test_api_accounts.py` | Close-account endpoint tests; `close_in_storage` → `close_client_of` |
| `tests/api/test_api_clients.py` | Close-client endpoint tests; `client_closed` on rename / open |
| `tests/api/test_api_transfers.py` | `close_in_storage` → `close_client_of` (lines 179, 319) |
| `tests/api/test_api_security.py` | `test_authenticate_rejects_wrong_password_unknown_user_and_inactive_user_alike` parametrizes an `arrange` callable instead of `user.is_active = active` (review S1) |
| `tests/api/test_api_auth.py`, `tests/api/test_api_dependencies.py` | `is_active = False` → `deactivate()`; closed client's login and token tests |
| `tests/api/test_api_main.py` | `ADMIN_ROUTES` gains both close routes; the 403-before-422 test gains `/accounts/not-a-uuid/close` |
| `tests/api/test_api_errors.py` | New rows; `UserNotFoundError` row moves to its own fixed-detail test |
| `docs/project/architecture.md` | Status line; Client / Account / User bullets (properties, close, pay_out, deactivate; a closed client's username stays taken); Bank details (close methods, "take no lock" bullet rewritten); Concurrency (client lock, lock order, `AsyncExitStack`; the "can never become false" sentence rewritten for `is_active`, review S7); Storage (`UserRepository` bullet); Closing section details (Q16 replay); error table (`client_closed`); Exceptions tree; Key decisions rows |
| `docs/project/api-errors.md` | `account_not_empty`, `client_closed` sections; `account_closed` also for "close a closed account" (drop "from CR 14"); `forbidden` lists the close-account route; `not_authenticated` notes the fixed detail |
| `docs/python-guide/06-pythonic-practices.md` | §2: `Client.status` is now a read-only property with `close()`; "no reader changed" is the lesson |
| `docs/python-guide/07-testing.md` | §6 example: close an empty account with `close()`; one line on parametrizing an arrange callable instead of a value (no `if` in tests) |
| `docs/python-guide/08-async.md` | §5: "A variable number of locks: `AsyncExitStack`" (unwinds exactly what was entered, also on cancellation; Java's `Deque<AutoCloseable>` closed in a `finally`), "client lock before account locks", and "adding a lock can quietly turn a race test sequential"; one sentence that `asyncio.Lock` is fair (FIFO), which is why the race tests are deterministic |
| `docs/python-guide/09-fastapi.md` | §8: a route-level `AdminDep` on a router open to customers |

## Implementation steps

Each step starts with the failing test(s), then the code, then `pytest`, `ruff check .`,
`ruff format --check .` and `mypy`.

1. **Exceptions and error codes.** Tests: `test_account_not_empty_error_message`,
   `test_client_closed_error_message` (test_exceptions.py); two rows in
   `test_domain_error_maps_to_problem_response`; `test_every_banking_error_has_an_error_code`
   and `test_every_error_code_is_documented` then fail until the code and the `api-errors.md`
   sections exist. Code: the exceptions, re-exports, `ErrorCode`, `PROBLEM_TYPES`,
   `DOMAIN_ERROR_CODES`, `api-errors.md` sections.
2. **`Client.close()` and the rename guard.** Tests in test_client.py (see Test plan). Code:
   `close()` and `_require_active()` writing the plain `status` attribute for now.
3. **`User.deactivate()`.** Tests in test_user.py. Code: `deactivate()` setting the plain
   attribute for now.
4. **`Account.close()`, `Account.pay_out()`, `Account.open` guard.** Tests in test_account.py.
   Code: as in Design, writing the plain `status`; `CLOSING_PAYOUT_TITLE`; `_record(title=)`;
   the `title` comments in `transaction.py` and `api/schemas/transactions.py`.
5. **`UserRepository.update` / `get_by_client`.** Tests in the in-memory user repository file.
   Code: Protocol and implementation. mypy then flags `CrashingUsers` in test_bank.py: add
   both methods (raising `SimulatedCrashError`, like its others).
6. **`Bank.close_account`.** Tests: the close-account `Bank` tests, the "no lock behind" test,
   then the race test with `racing_bank`. Code: `_require_account_exists`, `close_account`.
   Run mutations G and Q.
7. **`Bank.close_client`.** Tests first: the behaviour tests, then the fail-each-write test
   (extend `CountingUnitOfWork` with `CountingClients`, `CountingUsers` and
   `CountingAuditLog`, which tick on `update` / `update` / `append`; the transfer test's write
   count doesn't change, because a transfer writes none of them), the no-login test, the
   race and deadlock tests, the keyed retry after close (Q16). Code: `_client_locks`,
   `_client_lock_for`, `_require_client_exists`, `_account_ids_of`, `close_client`. Run
   mutations H to N and W to Y.
8. **Client lock in `rename_client` / `open_account`.** Tests: closed-client rejections at the
   `Bank` level, the two "no client lock left behind" tests, then the two race tests. **Re-check
   every existing test that used these methods to create concurrency:**
   `test_concurrent_admin_actions_lose_no_audit_entry` renamed ten calls on *one* client; with
   the client lock they would run one after another and the test could no longer catch a lost
   audit append. Change it to ten different clients (and its comment):

   ```python
   clients = [await add_client(bank, f"Ann Smith {n}") for n in range(10)]
   # Ten different clients, so ten different client locks: all ten renames are in flight at once.
   await asyncio.gather(
       *(racing_bank.rename_client(c.id, "Ben Jones", performed_by=TEST_USER_ID) for c in clients)
   )
   ```

   Code: pre-check plus `async with self._client_lock_for(client_id), self._new_uow() as uow:`.
   Run mutations O, P, Z and Z2.
9. **Routes.** Tests in test_api_accounts.py, test_api_clients.py, test_api_main.py, and the
   closed client's login and token tests in test_api_auth.py / test_api_dependencies.py.
   Code: the two routes, `client_closed` in the rename / open-account `responses=`.
10. **Fixed 401 detail.** Test: `test_unhandled_user_not_found_returns_401_without_the_user_id`
    (and remove that row from the parametrized mapping test, whose `detail == str(error)` no
    longer holds for it). Code: `DOMAIN_ERROR_DETAILS`.
11. **Read-only properties (refactor, no behaviour change).** Tests first:
    `test_client_status_is_read_only`, `test_account_status_is_read_only`,
    `test_user_is_active_is_read_only` (each `pytest.raises(AttributeError)` on an assignment
    that mypy rejects on purpose: `# type: ignore[misc]  # read-only on purpose: the test
    proves it`). Code: the three properties and slots. **mypy now lists every writer**:
    - replace `close_in_storage` with

      ```python
      async def close_client_of(bank: Bank, account: Account) -> None:
          """Close the account the real way: closing its client pays the balance out first.

          The account ends CLOSED at 0.00, with a CLOSING_PAYOUT after its opening deposit.
          """
          await bank.close_client(account.client_id, performed_by=TEST_USER_ID)
      ```

      and adjust its **five** call sites (`tests/test_bank.py:1100`, `:1669`,
      `tests/api/test_api_accounts.py:255`, `tests/api/test_api_transfers.py:179`, `:319`):
      the closed account now holds `0.00` and has two ledger entries; the other account is
      untouched. None of them acts as the login whose client is closed (they act as the admin,
      or close Ben's client while acting as Ann), so the switch is safe;
    - domain tests that need a closed account use `Account(client.id, Currency.USD)` followed
      by `close()`;
    - plain `is_active = False` writes become `deactivate()`;
    - the two tests that assign `is_active` **from a parameter** (`test_can_operate` in
      test_user.py, and the `authenticate` test in test_api_security.py) parametrize the
      arrangement instead, so no `if` enters a test (review S1). An unbound method is a plain
      function of its instance, so `User.deactivate` fits `Callable[[User], None]`:

      ```python
      def keep_active(user: User) -> None:
          """Leave the user as created (active)."""

      @pytest.mark.parametrize(
          ("role", "owns_account", "arrange", "expected"),
          [
              (Role.ADMIN, False, keep_active, True),
              ...
              (Role.CUSTOMER, True, User.deactivate, False),
          ],
      )
      def test_can_operate(..., arrange: Callable[[User], None], expected: bool) -> None:
          user = User(...)
          arrange(user)
          ...
      ```

    This step shows guide 06 §2's promise: no *reader* of `status` / `is_active` changes, only
    the writers mypy points at.
12. **Docs:** architecture.md, api-errors.md, guide 06 §2, 07 §6, 08 §5, 09 §8 (Changes by
    file).
13. **Mutation checks** (below), then `pytest --cov=banking` (≥ 90 %), `ruff check .`,
    `ruff format --check .`, `mypy`.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| AC1: `POST /accounts/{id}/close` (admin) only at balance 0, else 409 `account_not_empty`; becomes `CLOSED` and rejects further operations | Domain: `test_close_empty_account_marks_it_closed`, `test_close_account_with_money_raises_account_not_empty_and_stays_open`, `test_operation_on_closed_account_raises_account_closed` (existing, now arranged with `close()`), `test_transfer_with_closed_account_raises_account_closed` (existing, idem). Bank: `test_close_account_closes_an_empty_account`, `test_close_account_with_money_raises_and_changes_nothing`, `test_closed_account_rejects_every_operation` (parametrized deposit / withdraw / transfer from / transfer to), `test_close_unknown_account_raises_account_not_found`, `test_close_unknown_account_leaves_no_lock_behind`, `test_close_account_with_string_id_raises_type_error` (both parameters), `test_concurrent_close_and_deposit_never_both_succeed`, `test_keyed_retry_after_close_client_replays_the_original` (Q16: same key replays, a new key raises `AccountClosedError`). API: `test_close_account_returns_200_with_the_closed_account`, `test_close_account_with_money_returns_409_account_not_empty`, `test_close_unknown_account_returns_404_account_not_found`, `test_deposit_after_close_returns_409_account_closed`, `test_admin_endpoint_called_by_customer_returns_403_forbidden[close-account]`, `test_admin_endpoint_called_by_customer_with_invalid_input_returns_403_not_422[close-account-path]` |
| AC2: `POST /clients/{id}/close` (admin): `CLOSING_PAYOUT` to 0 "paid out externally", every account closed, client `CLOSED`, login disabled, one unit of work | Domain: `test_close_active_client_marks_it_closed`, `test_pay_out_records_closing_payout_of_the_whole_balance` (type, amount, `balance_after` 0.00, title `Paid out externally`, client-name snapshot, `performed_by`, clock), `test_pay_out_empties_the_balance`, `test_pay_out_of_zero_balance_raises_invalid_amount`, `test_pay_out_of_closed_account_raises_account_closed`, `test_pay_out_for_another_client_raises_value_error`, `test_pay_out_with_non_utc_clock_raises_and_keeps_balance`, `test_pay_out_entry_is_a_debit` (`signed_amount` negative), `test_deactivate_makes_user_inactive`, `test_deactivate_twice_keeps_user_inactive`, `test_can_operate[...]` (existing, arrange callable). Repository: `test_update_replaces_the_stored_user`, `test_update_unknown_user_raises_user_not_found`, `test_update_non_user_raises_type_error`, `test_get_by_client_returns_a_copy_of_the_login`, `test_get_by_client_without_login_returns_none`, `test_get_by_client_sees_staged_users`. Bank: `test_close_client_pays_out_every_balance` (two accounts, USD and EUR), `test_close_client_closes_every_account`, `test_close_client_marks_the_client_closed`, `test_close_client_disables_the_login`, `test_close_client_closes_empty_accounts_without_payout`, `test_close_client_skips_accounts_closed_earlier`, `test_close_client_without_accounts_closes_the_client`, `test_close_client_keeps_the_ledger_invariant` (each account: balance == sum of `signed_amount`), `test_close_client_stores_nothing_when_any_write_fails[1..9]`, `test_close_client_without_a_login_raises_runtime_error_and_stores_nothing`, `test_close_unknown_client_raises_client_not_found`, `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[close-client / rename-client / open-account]`, `test_close_client_with_string_id_raises_type_error` (both parameters), `test_concurrent_close_client_and_deposit_keep_the_ledger_invariant`, `test_concurrent_close_client_and_transfers_do_not_deadlock`. API: `test_close_client_returns_200_with_the_closed_client`, `test_close_client_pays_out_and_closes_its_accounts` (statement shows `CLOSING_PAYOUT` with title), `test_close_unknown_client_returns_404_client_not_found`, `test_closed_clients_login_returns_401_like_a_wrong_password`, `test_closed_clients_token_is_rejected_at_once`, `test_authenticate_rejects_wrong_password_unknown_user_and_inactive_user_alike` (existing, arrange callable), `test_admin_endpoint_called_by_customer_returns_403_forbidden[close-client]` |
| AC3: closed clients and accounts remain readable by admins, including statements | Bank: `test_closed_client_and_accounts_remain_readable` (`get_client`, `list_clients`, `list_accounts`, `get_account` as admin), `test_statement_of_closed_account_shows_the_closing_payout` (total out, closing balance 0.00), `test_balances_report_includes_closed_clients_and_accounts` (statuses, 0.00 totals per currency). API: `test_admin_reads_closed_client_account_and_statement` |
| AC4: closing an already closed client / account → 409 | Domain: `test_close_closed_account_raises_account_closed`, `test_close_closed_client_raises_client_closed`. Bank: `test_close_account_twice_raises_account_closed`, `test_close_client_twice_raises_client_closed_and_logs_nothing_more`. API: `test_close_closed_account_returns_409_account_closed`, `test_close_closed_client_returns_409_client_closed` |
| AC5: both actions in the audit log | Bank: `test_close_account_logs_account_closed_with_the_client`, `test_close_client_logs_one_account_closed_per_account_and_client_closed`, `test_rejected_close_logs_nothing` (parametrized: not empty, already closed account, already closed client), `test_audit_log_holds_no_personal_data` (arrangement extended with an account with money and `close_client`), `test_close_client_stores_nothing_when_any_write_fails` (audit writes included), `test_concurrent_admin_actions_lose_no_audit_entry` (ten different clients). API: `test_close_account_records_the_logged_in_admin`, `test_close_client_records_the_logged_in_admin` |
| Q5: closed client can't be renamed or get an account | Domain: `test_rename_closed_client_raises_client_closed_and_keeps_name`, `test_open_account_for_closed_client_raises_client_closed`. Bank: `test_rename_closed_client_raises_client_closed`, `test_open_account_for_closed_client_raises_client_closed`. API: `test_rename_closed_client_returns_409_client_closed`, `test_open_account_for_closed_client_returns_409_client_closed` |
| Q6: client writes serialised | `test_concurrent_close_client_and_rename_lose_no_update`, `test_concurrent_close_client_and_open_account_leave_no_open_account` |
| Q10: fixed 401 detail | `test_unhandled_user_not_found_returns_401_without_the_user_id` |
| Q11: read-only | `test_client_status_is_read_only`, `test_account_status_is_read_only`, `test_user_is_active_is_read_only` |
| Q16: keyed retry after close | `test_keyed_retry_after_close_client_replays_the_original` |

### Notes for the tests

- **Race tests use `racing_bank`** (`YieldingUnitOfWork`: a yield before every commit). With
  FIFO scheduling and fair locks, the outcome is deterministic, so the asserts need no
  branches: in `asyncio.gather(close, deposit, return_exceptions=True)` the close runs first
  and the deposit gets `AccountClosedError`; without the lock both succeed. In
  `gather(close_client, deposit)` the deposit's lock is taken first, the close waits for it
  and pays out 150.00; without the account locks the ledger sums to 50.00 while the balance
  is 0.00. In `gather(close_client, rename)` / `gather(close_client, open_account)` the second
  waits for the client lock and raises `ClientClosedError`; without it, it "succeeds" on a
  client that ends up closed. Each uses `asyncio.timeout(1)` as a hang guard. (Plan review 1
  ran all of these against a prototype; each mutation was detected.)
- **The deadlock test uses `racing_bank`**: through the plain `bank` nothing suspends, so even
  reversed lock order can't deadlock (the existing comment at `tests/test_bank.py:1741`). It
  gathers 50 opposite transfers each way between the client's two accounts with
  `close_client` among them, under `asyncio.timeout(1)` and with `return_exceptions=True`,
  and **asserts only the end state**: both accounts `CLOSED` at 0.00, each ledger sums to its
  balance. Not how many transfers failed: the close spends two units of work before it
  queues for the account locks, so in practice every transfer queues ahead of it and
  succeeds. Mutation J (reverse order) deadlocks reliably here (verified with 5 each way).
- **Fail each write in turn:** a client with a USD account at 100.00 and an EUR account at
  50.00 writes 9 times (2 payouts, 2 account updates, client, user, 3 audit entries). For
  `fail_at` 1 to 9 assert, through `bank` and `new_uow`: the client `ACTIVE`, both accounts
  `OPEN` with their balances, the login active, each ledger one entry long, and the audit
  total unchanged. `repr(storage)` is not enough here: it shows counts, and an update doesn't
  change a count.
- **The no-login test** arranges a client stored without a login through `new_uow`
  (`uow.clients.add(Client("Ann Smith"))`) and an account, then asserts `RuntimeError` and
  that the account is still open with its money.
- **"No lock behind" tests assert on the key, not on emptiness:**
  `assert UNKNOWN_ID not in bank._client_locks` (and `not in bank._locks` for accounts). Every
  fixture that opens an account goes through `open_account`, which creates that client's
  lock, so `assert not bank._client_locks` would fail whatever the code does. `in` on a
  `defaultdict` never inserts; only `[]` does, which is the whole reason for the pre-checks
  (a Java `HashMap.get` never inserts, so this surprises). One parametrized test covers the
  three client-locking methods (`close_client`, `rename_client`, `open_account`), each
  expecting `ClientNotFoundError`; white-box on purpose, like the existing
  `assert not bank._locks`.
- **The keyed retry after close (Q16):** an admin makes a keyed deposit, `close_client` pays
  it out, the same key and body return the original transaction (same ID, ledger unchanged),
  and a new key raises `AccountClosedError`.
- **Login tests** close the client through `bank.close_client` and use the real login form
  (`TEST_PASSWORD`), so the 401 comes from `authenticate`'s own path.
- **The API tests that pin exact audit JSON** arrange with the `api` fixture only, as in CR 13.

### Mutation checks

Apply each mutation alone, run the named test, confirm it fails, revert.

| # | Mutation | Must fail |
| --- | --- | --- |
| A | `Account.close` without the balance check | `test_close_account_with_money_raises_account_not_empty_and_stays_open` |
| B | `Account.close` without the closed check | `test_close_closed_account_raises_account_closed` |
| C | `Client.close` without `_require_active()` | `test_close_closed_client_raises_client_closed` |
| D | `Client.rename` without `_require_active()` | `test_rename_closed_client_raises_client_closed_and_keeps_name` |
| E | `Account.open` without the client-status check | `test_open_account_for_closed_client_raises_client_closed` |
| F | `pay_out` records `TransactionType.WITHDRAWAL` (or omits the title) | `test_pay_out_records_closing_payout_of_the_whole_balance` |
| G | `close_account` without `self._lock_for(account_id)` | `test_concurrent_close_and_deposit_never_both_succeed` |
| H | `close_client` without the account locks (loop removed) | `test_concurrent_close_client_and_deposit_keep_the_ledger_invariant` |
| I | `close_client` stages each account in its own `async with self._new_uow()` | `test_close_client_stores_nothing_when_any_write_fails` (some `fail_at`) |
| J | `sorted(account_ids, reverse=True)` in `close_client` | `test_concurrent_close_client_and_transfers_do_not_deadlock` (times out) |
| K | `close_client` forgets `await uow.users.update(user)` | `test_close_client_disables_the_login` |
| L | The `continue` for accounts closed earlier removed: `close_client` then raises `AccountClosedError` from `account.close()` | `test_close_client_skips_accounts_closed_earlier` |
| M | `close_client`'s `_audit` calls moved to their own unit of work after the block | `test_close_client_stores_nothing_when_any_write_fails[7..9]` |
| N | `_require_client_exists` removed from `close_client` | `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[close-client]` |
| O | `rename_client` without the client lock | `test_concurrent_close_client_and_rename_lose_no_update` |
| P | `open_account` without the client lock | `test_concurrent_close_client_and_open_account_leave_no_open_account` |
| Q | `_require_account_exists` removed from `close_account` | `test_close_unknown_account_leaves_no_lock_behind` |
| R | `close_account` route without `admin: AdminDep` (`performed_by` from elsewhere) | `test_admin_endpoint_called_by_customer_returns_403_forbidden[close-account]` |
| S | The close-client route passes `performed_by=client_id` | `test_close_client_records_the_logged_in_admin` |
| T | `DOMAIN_ERROR_DETAILS` lookup removed (always `str(exc)`) | `test_unhandled_user_not_found_returns_401_without_the_user_id` |
| U | `User.deactivate` sets nothing (empty body) | `test_deactivate_makes_user_inactive`, `test_closed_clients_login_returns_401_like_a_wrong_password` |
| V | `ACCOUNT_CLOSED` details carry the payout amount | `test_close_client_logs_one_account_closed_per_account_and_client_closed` (exact details) |
| W | `close_client` without `self._client_lock_for(client_id)` | `test_concurrent_close_client_and_open_account_leave_no_open_account` (an OPEN account under a CLOSED client) |
| X | `_account_ids_of` called *before* the client lock is entered | `test_concurrent_close_client_and_open_account_leave_no_open_account` (the ID list misses the account opened in between) |
| Y | `close_client` forgets `await uow.transactions.append(payout)` | `test_close_client_keeps_the_ledger_invariant` |
| Z | `_require_client_exists` removed from `rename_client` | `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[rename-client]` |
| Z2 | `_require_client_exists` removed from `open_account` | `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[open-account]` |

## Standards that apply

- [06 §2 properties](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  `status` and `is_active` become read-only properties, changed by domain verbs (`close()`,
  `deactivate()`), never by a setter; no reader changes.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): two
  specific `BankingError`s for caller errors; `RuntimeError` for a broken invariant.
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `User | None` from
  `get_by_client`, narrowed with `is None`.
- [06 §11 context managers](../../../python-guide/06-pythonic-practices.md#11-resources-and-context-managers):
  `AsyncExitStack` for a variable number of managers.
- [07 §3 Arrange / Act / Assert](../../../python-guide/07-testing.md#3-structure-each-test-as-arrange-act-assert)
  and [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste):
  parametrize an arrange callable, never branch in a test.
- [07 §7 fakes](../../../python-guide/07-testing.md#7-mocks-and-test-doubles),
  [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests): fail-each-write
  with hand-written counting fakes; `racing_bank` race tests with no branches.
- [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks): lock encloses the
  commit; existence check before the lock; one global lock order; non-reentrant locks.
- [08 §7 async context managers](../../../python-guide/08-async.md#7-async-context-managers-and-iterators):
  exit order of stacked managers.
- [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place)
  and [09 §8 auth](../../../python-guide/09-fastapi.md#8-authentication-and-authorization):
  two new codes in the central tables; a role check on one route of an open router.

## Reasoning: why this approach

**1. The rules live in the domain, the orchestration in `Bank`.** "Only an empty account can be
closed" and "a closed thing can't be closed again" are facts about one object, so they are
`Account.close()` and `Client.close()`, testable without storage. "Closing a client pays out,
closes every account and disables the login, atomically" spans four kinds of record, so it is
`Bank.close_client`, in one unit of work. `Client` holds no money and doesn't know its
accounts (accounts reference the client by ID), so `Client.close()` can't and shouldn't
check them. This is the same split as transfers: `Account.transfer_to` checks, `Bank.transfer`
locks and stores.

**2. A payout is its own entry, built with the existing machinery.** `pay_out()` passes the
balance through `_check_operation` and `_record`, the same path as `withdraw()`, so the
ordering rules (types, owner, closed, currency, positive) and "build first, assign last" come
for free, and a zero balance is naturally rejected. It records `CLOSING_PAYOUT`, not
`WITHDRAWAL`, because the ledger must say *why* money left: an auditor can tell "the customer
withdrew" from "the bank paid out on closing". CR 08 already counts it as a debit, so the
invariant "balance == sum of the ledger" and the statement totals need no change.

**3. Why a client lock (Q6), and why this order.** Three races appear once clients can close:

- *rename vs close:* `rename_client` reads the whole client, changes the name and writes the
  whole object back. If `close_client` commits in between, the rename writes `ACTIVE` back
  (CR 05's warning). A check in `Client.rename` alone doesn't help: the rename's copy was
  read while the client was still active.
- *open_account vs close:* an account opened while the client is being closed misses the
  close and stays open under a closed client.
- *close_client's account set:* it must lock every account it will touch, so it needs a list
  that can't grow between reading it and locking.

One lock per client, taken by all three writers, fixes all three. The account locks can't do
it: they protect a balance, and a new account has no lock to wait on yet. The deadlock rule
needs one global order. Money operations take only account locks and never a client lock, so
"client lock first, then account locks sorted" can never form a cycle: a task waiting for a
client lock holds no account lock. `_users_lock` is only ever taken alone, and the
idempotency claim never *waits* (it raises at once), so neither can close a cycle either
(plan review 1 confirmed this). A separate registry (`_client_locks`) keeps the existing
"no account lock behind" assertion meaningful and makes the order visible in code. The cost
is one more read-only unit of work in `rename_client` and `open_account` (the existence check
before the lock, so an unknown ID never creates a lock), which is cheap in memory and is the
same shape the money methods already use.

Adding a lock changes what *existing* tests can observe: a test that created concurrency
through `rename_client` on one client now runs sequentially and silently loses its power.
That is why step 8 re-checks every such test (review S2), a habit worth keeping whenever a
lock is added.

**4. `AsyncExitStack` for a variable number of locks.** `Bank.transfer` lists two locks in one
`async with (...)`. A client has 0 to n accounts, so the count isn't known when the code is
written. `contextlib.AsyncExitStack` is the standard answer: `enter_async_context` enters one
manager and registers its exit the moment the enter succeeds, and leaving the
`async with stack` block exits them all in reverse order, also when an exception or a
cancellation interrupts it halfway (a half-entered stack unwinds exactly what was entered;
plan review 1 verified this for a cancellation while waiting for the second account lock).
In Java you would keep a `Deque<AutoCloseable>` and close it in a `finally` loop by hand;
`ExitStack` is that pattern built in. Entering the unit of work *last* keeps the rule that
every lock encloses the commit.

**5. Three units of work in `close_client`, on purpose.** The existence check (before any
lock), the account-ID read (under the client lock, before the account locks) and the write
(under all locks). Reading the IDs inside the final unit of work would mean waiting for the
account locks *inside* it; with a database at snapshot isolation, its snapshot would predate
the lock wait and the balances would be stale, the exact trap CR 10 documented. The ID list
can be trusted across units of work because the client lock stops new accounts, accounts are
never deleted, and `client_id` is `Final`. The final loop reads accounts by the *locked* IDs,
not by listing again, so it can only ever change an account whose lock it holds. Mutations W
and X prove the client lock and the read's position matter.

**6. No `_users_lock` (Q7).** A lock protects an invariant, not a method (08 §5). The users
lock protects "usernames are unique", which only creation can break. Deactivation changes no
username, and the only other write to that user (CR 15's delete) is under the same client
lock. Following the CR 11 note literally would serialise every client close with every user
creation for no rule, and add a third lock to the global order.

**7. `get_by_client` returns `None` (Q10).** Two reasons. The repository convention is "raise
when absence is a caller error, return `None` when absence is normal" (`IdempotencyRepository`);
from CR 15, anonymised clients have no login, which is normal. And `UserNotFoundError` means
"not authenticated" at the API: if admin code raised it, an authenticated admin would see a
401. A missing login under an *active* client can only be a bug, so `close_client` raises
`RuntimeError`, which the API turns into a `500 internal_error` with no detail, while the
server log keeps the traceback. `client.close()` runs before the lookup, so a client that is
already closed or anonymised never reaches that branch. The leftover safety net (a
`UserNotFoundError` that escapes) keeps its 401 but gets a fixed detail, so the response
never carries an internal ID.

**8. Read-only properties last, as a refactor (step 11).** CR 02 and CR 03 kept `status` a
plain attribute and promised that a property could come later "without changing a single
reader". Doing that change as its own step, after the behaviour works, demonstrates it: the
only code that breaks is the code that *writes* the attribute, and mypy lists every such
place (`Property "status" defined in "Account" is read-only`). In Java, going from a public
field to a getter changes every caller; here the syntax `account.status` is the same. Where a
test assigned the value from a parameter, the parameter becomes the *arrangement* (a callable
such as `User.deactivate`), so the test still has no `if`.

**9. Reusing `account_closed` for "already closed".** Its meaning, "this needs an open account
and this one is closed", fits a second close exactly, and clients already handle it. A
separate `account_already_closed` would be a second code for the same state. Clients had no
"closed" code yet, so `client_closed` mirrors it.

**10. A replay after the close is still a replay (Q16).** `Bank` checks the idempotency record
before the domain's checks, so a retry of a deposit that succeeded before the close returns
that deposit. Rejecting it would break CR 12's contract: the client would be told "409" for a
request that did succeed and whose money was then paid out with the rest. Writing the
decision down (and pinning it with a test) stops a later reviewer from "fixing" it.

**11. The `is_active` check before the lock stays safe, for a stated reason (review S7).** The
architecture said the pre-lock check is safe because what it checks "can never become false".
`is_active` now can. It is still safe because the only deactivation closes every account of
that client in the same commit under those accounts' locks, so a customer operation already
past the check meets a closed account inside the lock. The architecture now states that
condition, so CR 15 or a future "disable an admin" feature knows it must keep it or re-check
the actor under the lock.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| `close_client` calls `self.close_account` per account | Reuses the method | `asyncio.Lock` is not reentrant (would wait for itself); one unit of work per account breaks "all in one unit of work"; `close_account` refuses accounts with money | Breaks AC2's atomicity and hangs |
| Payout as a `WITHDRAWAL` performed by the admin | No new domain method | The ledger can't tell a customer withdrawal from a closing payout; the CR names `CLOSING_PAYOUT` | Loses meaning in an audit-relevant record |
| One `Account.close_out()` that pays out and closes | One call in `Bank` | Mixes a money movement with a state change; `close_account` would need a "no payout" flag | Two small verbs read better and test separately |
| "Paid out externally" only implied by the type (no title) | `title` stays transfer-only | The CR's wording isn't visible in statements or the API | Q3: the title shows it with no schema change |
| A `note` field on `Transaction` | Clean separation from `title` | A new field in the domain, the schema and every test that builds a transaction, for one fixed string | Disproportionate |
| No client lock; `close_client` re-lists accounts inside its unit of work and retries if the set changed | No new lock | Doesn't fix the rename lost update; retry loops are hard to test; an unlocked new account could still race a deposit | Q6 |
| One registry for client and account locks | One `defaultdict` | Mixes two kinds of key; the "no account lock behind" test can't tell them apart | Separate registries are clearer |
| Read the client's account IDs inside the final unit of work, then lock | One unit of work fewer | The unit's snapshot would predate the lock wait (stale balances with a database) | Reasoning §5 |
| Early exit: read the client's status in `_account_ids_of` and raise `ClientClosedError` before taking the account locks (review N4) | A second concurrent close doesn't briefly block money operations | One more branch whose only effect is timing, so no test could tell it was removed; the final `client.close()` must stay anyway | Harmless as it is (one payout, `ClientClosedError`); not worth an untestable branch |
| Nested `async with` per lock via recursion | No `AsyncExitStack` | Clever, unreadable | `AsyncExitStack` is the stdlib tool for this |
| Take `_users_lock` for the deactivation (CR 11 note) | Follows the note literally | Serialises closes with user creation for no invariant; a third lock in the order | Q7 |
| `get_by_client` raises `UserNotFoundError` | Like the other `get`s | Admin code could raise a 401-mapped error; CR 15 makes "no login" normal | Q10 |
| Map `UserNotFoundError` to `500` | No 401 for admins | The safety net for authentication would then be a 500 | Keep the 401, fix its detail |
| A distinct login error for a closed client ("account closed") | Friendlier | Tells whoever holds the password that the client exists and is closed; differs from CR 11's rule | Q4 |
| A keyed retry after the close gets `409 account_closed` | Matches a literal reading of AC1 | Reports failure for a request that succeeded; breaks CR 12's contract | Q16 |
| Keep `status` / `is_active` plain attributes | No refactor | Anyone can reopen an account by assignment; the CR 02 / CR 03 promise was the property | Q11 |
| `if not is_active: user.deactivate()` in the two parametrized tests | Smallest edit | Logic in a test | Parametrize an arrange callable (review S1) |
| `204 No Content` for the close endpoints | Common for actions | The client has to `GET` again to see the result | Q1 |
| Close a client automatically when its last account closes | Fewer admin steps | Surprising; a client may want a new account | Q14 |

## Risks

- **A new lock in the global order.** Any future code that takes a client lock while holding
  an account lock can deadlock. Mitigation: the rule is in `Bank.__init__`'s comment, in
  architecture.md's Concurrency section and in guide 08 §5; the deadlock test runs a close
  against opposite transfers on `racing_bank`. CR 15's anonymise must take only the client
  lock (it touches no balance).
- **Race tests depend on scheduling.** They rely on `asyncio`'s FIFO ready queue and fair locks,
  as the existing race tests do. Each mutation (G, H, J, O, P, W, X) is run to prove the test
  can fail; plan review 1's prototype already saw each one detected.
- **Existing race tests can lose their power** when a lock is added (review S2). Step 8 lists
  the one affected test and changes it; the habit is written into guide 08 §5.
- **Test churn from the property refactor.** About ten direct writes to `status` /
  `is_active` in tests change, two parametrized tests switch to an arrange callable, and five
  call sites that closed a 100.00 account in storage now close it through `close_client`, so
  their "unchanged" balances become 0.00. mypy lists every one; step 11 does them together so
  no step leaves the suite red.
- **`close_client` holds every account lock of the client** for the length of one unit of
  work. Money operations on those accounts wait briefly; operations on other accounts don't.
  Clients have few accounts; fine at this scale.
- **The pre-lock actor check reads a snapshot** (`is_active`). Safe only while every
  deactivation also closes the user's accounts under their locks (Reasoning §11); stated in
  architecture.md for later CRs.
- **Several clock calls per close** (Q15): entries of one close may differ by microseconds with
  the real clock. Truthful, and tests use the fixed clock.
- **`errors.py` now imports `api.security`.** If `security` ever imported `errors`, there would
  be a cycle; today it doesn't. The alternative is moving the 401 detail texts to a small
  module of their own if that ever happens.
- **The `RuntimeError` branch is reachable only through a hand-made broken storage.** It is
  tested that way, so coverage stays complete and the branch's behaviour (nothing stored) is
  proven.
- **A closed client's username stays taken** until CR 15 deletes the login (Q4). Intended for
  a soft close; visible to admins who try to reuse it (`409 username_taken`).
- **Admins can still deposit to an open account of an active client right before closing it;**
  that is normal and the payout includes it (the race test proves no deposit is lost).

### Notes for later CRs (not acted on here)

- **CR 15 (hard close):** `anonymise_client` takes `_require_client_exists`, then the client's
  lock (and no account lock: no balances change), checks `status is CLOSED`
  (`client_not_closed` otherwise), replaces the name through a new `Client.anonymise()` (which
  `_require_active` must not block: it requires `CLOSED`, not `ACTIVE`), and deletes the login
  found with `users.get_by_client` (the `ChainMap` tombstone problem from CR 11's note), which
  also frees the username if CR 15 decides so. `Client._require_active` already rejects
  `ANONYMISED` for rename and close, and `close_client` checks the status before looking up
  the login. Decide whether the `CLOSING_PAYOUT` entries' `client_name` snapshots are
  replaced too (CR 15 AC 3).
- **Any future deactivation that doesn't close accounts** (for example disabling an admin)
  must re-check the actor under the account lock (Reasoning §11).
- **Follow-up (no CR yet):** reopening a closed account or client; recording a payout
  destination when a real payment integration exists.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. Applies the CR 14 notes of CR 02, 03, 05, 06, 07, 09, 10, 11, 12 and 13: read-only `status` (CR 02 Q5, CR 03 Q5), closed-client checks and a per-client lock (CR 05), account locks for closing with an existence check first (CR 06, CR 10), `AsyncExitStack` (CR 07), flat exceptions with complete mappings (CR 09), `UserRepository.update` / `get_by_client`, `AdminDep` on the close-account route and the `UserNotFoundError` mapping (CR 11), no idempotency key (CR 12), `performed_by` and one `ACCOUNT_CLOSED` per account (CR 13). Q5 (beyond the CR's wording), Q6 (concurrency design change) and Q7 (departs from the CR 11 note) are flagged. `AsyncExitStack.enter_async_context` typing confirmed against typeshed. CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must-fix) | **S1:** `test_can_operate` (test_user.py) and the `authenticate` test (test_api_security.py) parametrize an arrange callable (`keep_active` / `User.deactivate`) instead of assigning `is_active`; step 11 snippet, Changes by file, Alternatives row, guide 07 note. **S2:** step 8 changes `test_concurrent_admin_actions_lose_no_audit_entry` to ten different clients, with a snippet; Reasoning §3 and Risks on re-checking race tests when a lock is added; guide 08 §5 note. **S3:** the deadlock test names `racing_bank` and asserts only the end state; the `GatedUnitOfWork` fallback is dropped. **S4:** "no lock behind" tests assert `UNKNOWN_ID not in ...`; one parametrized test over `close_client`, `rename_client`, `open_account`; mutations N (re-targeted), Z, Z2. **S5:** mutations W, X, Y. **S6:** new Q16 (a keyed retry after the close replays; a new key gets `account_closed`), Reasoning §10, Alternatives row, `test_keyed_retry_after_close_client_replays_the_original`. **S7:** Design paragraph "The actor snapshot", Reasoning §11, Risks and a later-CR note; architecture.md's "can never become false" sentence rewritten; `api/schemas/transactions.py` `title` comment added to Changes by file. **Nice to know:** N1 cancellation/unwind and fair-lock sentences (Reasoning §4, guide 08 §5); N2 mutation L described correctly; N3 comment on the bare `await` and the mypy note; N4 considered and recorded under Alternatives (not applied: untestable branch); N5 username stays taken (Q4, Risks, architecture.md); N6 five call sites, `# type: ignore[misc]` on the read-only tests, the idempotent-vs-raising asymmetry in Q11; N7 comment pinning `client.close()` before the login lookup, Q13 and the CR 15 note. Q5 to Q7 stay with the owner, defaults kept. Design otherwise unchanged. |
