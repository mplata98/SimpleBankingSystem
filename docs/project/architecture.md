# Architecture

> **Status:** every version 1.0.0 change request is implemented: CR 01 (money and
> currencies), CR 02 (client), CR 03 (accounts and transactions), CR 04 (repositories and unit
> of work), CR 05 (`Bank` for clients and accounts), CR 06 (deposits and withdrawals), CR 07
> (transfers), CR 08 (statements and reports), CR 09 (API foundation, errors and client
> endpoints), CR 10 (API for money operations, statements and reports), CR 11 (authentication
> and roles), CR 12 (idempotency keys), CR 13 (admin audit log), CR 14 (closing accounts and
> clients) and CR 15 (hard close). CR 16 (SQLite persistence), dropped from 1.0.0 on
> 2026-12-13, was revived on 2026-12-14 as a post-1.0.0 CR: data can be kept in a SQLite file.
> This page describes the design agreed in the owner's design session of 2026-12-12, based on
> [requirements.md](requirements.md). It is built step by step by the change requests in the
> [inbox](inbox/README.md) and is updated as the code is written. Per-CR status is in the
> feature backlog, [features/README.md](features/README.md).

## Scope in one paragraph

A bank with **clients**, each owning one or more **accounts** in **USD, EUR or PLN**. Customers
log in (OAuth2 + JWT) and deposit, withdraw and transfer on their own accounts. Transfers go
between accounts of the same currency and are atomic. Every balance change is an immutable
entry in an append-only **ledger**, from which statements are built. **Admins** manage clients and
accounts, see bank-wide balances, and leave a trail in an **audit log**. Nothing financial is
ever deleted: clients and accounts are soft-closed, and a hard close only anonymises personal data.

## Package layout

The requirements say "each class should be in a separate file, following a modular structure".
We read that as **"modular, not one big file"**, applied as follows (owner's decision,
2026-12-12):

- **Domain and service classes** (`Client`, `Account`, `Transaction`, `Bank`, repositories): one
  main class per module, as the requirement says.
- **Small, tightly related classes stay together** in one module, which is the normal Python
  convention:
  - all custom exceptions live in `exceptions.py`, under one `BankingError` base class;
  - a class's helper `Enum` (e.g. `TransactionType`, `AccountStatus`) may sit next to the class that uses it;
  - Pydantic request/response schemas are grouped per resource (see the API layout below).

This is a deliberate interpretation, not an oversight: reviewers should not flag it.

The layout below is the target; exact module names are settled in each CR's plan.

```
src/banking/
├── __init__.py              # re-exports the public classes: from banking import Bank
├── py.typed                 # marker telling type checkers this package ships type hints
├── money.py                 # Currency (StrEnum) and Money value object               [sync]
├── exceptions.py            # custom exception hierarchy                              [sync]
├── client.py                # Client: id, name (renamable), status                    [sync]
├── account.py               # Account: id, client_id, currency, balance (property)    [sync]
├── transaction.py           # Transaction (immutable ledger entry) + TransactionType  [sync]
├── statement.py             # Statement read model (one account, one period)          [sync]
├── report.py                # BalancesReport + ClientBalances read models             [sync]
├── user.py                  # User (login), Role, PasswordHash (NewType), USERNAME_PATTERN [sync]
├── idempotency.py           # IdempotencyRecord, request_fingerprint(), key pattern, TTL [sync]
├── audit.py                 # AuditEntry, AuditAction, AuditLogPage, page limits      [sync]
├── repositories.py          # async Protocols: ClientRepository, AccountRepository,
│                            #   TransactionRepository (the ledger), UserRepository,
│                            #   IdempotencyRepository, AuditLogRepository              [async]
├── unit_of_work.py          # UnitOfWork Protocol + UnitOfWorkFactory alias           [async]
├── in_memory/               # dict-backed implementations                             [async]
│   ├── client_repository.py       # InMemoryClientRepository
│   ├── account_repository.py      # InMemoryAccountRepository
│   ├── transaction_repository.py  # InMemoryTransactionRepository
│   ├── user_repository.py         # InMemoryUserRepository
│   ├── idempotency_repository.py  # InMemoryIdempotencyRepository
│   ├── audit_log_repository.py    # InMemoryAuditLogRepository
│   └── unit_of_work.py            # InMemoryStorage (committed data) + InMemoryUnitOfWork
├── sqlite/                  # SQLAlchemy async ORM + aiosqlite implementations (CR 16) [async]
│   ├── types.py                   # UtcDateTime, DecimalText (TypeDecorators)
│   ├── models.py                  # Base and the six *Row classes: the schema
│   ├── database.py                # require_sqlite_url, create_sqlite_engine, create_schema,
│   │                              #   session_maker, SCHEMA_VERSION, DEFAULT_BUSY_TIMEOUT
│   ├── client_repository.py       # SqliteClientRepository
│   ├── account_repository.py      # SqliteAccountRepository
│   ├── transaction_repository.py  # SqliteTransactionRepository
│   ├── user_repository.py         # SqliteUserRepository
│   ├── idempotency_repository.py  # SqliteIdempotencyRepository
│   ├── audit_log_repository.py    # SqliteAuditLogRepository
│   └── unit_of_work.py            # SqliteUnitOfWork: one session, one BEGIN IMMEDIATE
├── bank.py                  # Bank: async service, account locks, users lock, key claims [async]
└── api/                     # HTTP layer (FastAPI). Only this package imports fastapi/pydantic.
    ├── main.py              # lifespan (settings, storage, Bank, first admin), create_app()
    ├── paths.py             # API_PREFIX, TOKEN_URL (no package imports: no cycles)
    ├── settings.py          # Settings: BANKING_* environment variables (pydantic-settings)
    ├── security.py          # Password type, Argon2 hashing (pwdlib), JWT (PyJWT), authenticate
    ├── dependencies.py      # get_bank, get_settings, get_current_user, require_admin (+ *Dep)
    ├── errors.py            # error codes -> RFC 9457 problem responses; OpenAPI helpers
    ├── idempotency.py       # IdempotencyKeyHeader: the required, validated header (CR 12)
    ├── routes/              # one router per URL prefix
    │   ├── auth.py          # /auth/token: log in (OAuth2 password flow)
    │   ├── me.py            # /me, /me/accounts: the logged-in user
    │   ├── clients.py       # /clients: create, list, get, rename, open an account (admin)
    │   ├── accounts.py      # /accounts: get an account, deposit, withdraw, statement
    │   ├── transfers.py     # /transfers: move money between two accounts
    │   └── admin.py         # /admin: balances report, audit log (admin)
    └── schemas/             # Pydantic schemas, grouped per resource
        ├── problems.py      # ErrorCode (StrEnum), FieldError, Problem
        ├── auth.py          # TokenOut
        ├── users.py         # UserOut
        ├── money.py         # AmountIn (request amount text), MoneyIn, MoneyOut
        ├── clients.py       # ClientCreate (with username, password), ClientRename, ClientOut
        ├── accounts.py      # AccountOpen, AccountOut
        ├── transactions.py  # TransactionOut
        ├── transfers.py     # TransferCreate
        ├── statements.py    # UtcBound, StatementQuery, StatementOut
        ├── reports.py       # ClientBalancesOut, BalancesReportOut
        └── audit.py         # AuditLogQuery, AuditEntryOut, AuditLogPageOut
```

## Domain model

```
User (username, password hash, role ADMIN|CUSTOMER, is_active)
  └─1:1 (customers only)─▶ Client (id, name, status ACTIVE|CLOSED|ANONYMISED)
                             └─1:N─▶ Account (id, currency USD|EUR|PLN, balance, status OPEN|CLOSED)
                                       └─1:N─▶ Transaction  (stored in the ledger, not on Account)
```

- **IDs** are `uuid4`, generated when the object is created. There is no class-level counter (hidden global state).
- **Money** is a frozen `Money(amount: Decimal, currency: Currency)`. All three currencies use 2
  decimal places. Amounts with more decimals are rejected, never rounded. `float` is never accepted.
  Mixing currencies raises `CurrencyMismatchError`. There is no currency exchange. Details
  (implemented in `money.py`, CR 01):
  - **Construction** accepts only a `Decimal` amount and a `Currency`; anything else (a `float`,
    `int`, `str`, or a plain `"USD"` string as currency) raises `TypeError`, because it is a
    programming error. Text from users goes through `Money.parse("10.50", Currency.USD)`, which
    raises `InvalidAmountError` for text that is not a number.
  - **Decimal places** are checked on the `Decimal` exponent: anything finer than `0.01` is rejected,
    so `Decimal("10.500")` is rejected even though its value fits in 2 places. `NaN` and `Infinity`
    are rejected too. The amount is stored exactly as given; `__str__` pads it (`10.50 USD`).
  - **Comparisons:** `+`, `-`, `<`, `<=`, `>`, `>=` raise `CurrencyMismatchError` across currencies.
    `==` does not raise: 10 USD and 10 EUR are simply not equal, so `Money` stays usable in sets,
    dicts and `in` checks.
  - **Zero and negative** amounts are valid `Money` (balances, differences). Operations check
    "must be positive" with the `require_positive(money)` guard, which raises `InvalidAmountError`.
  - **Upper bound** (CR 03): the absolute amount must not exceed `MAX_AMOUNT`
    (`999999999999999.99`, just under 10^15), else `InvalidAmountError`. Why: `Decimal`'s default
    context keeps 28 significant digits, so `Decimal("1E+30") + Decimal("0.01")` silently loses
    the cent. With every `Money` below 10^15, the exact sum or difference of two has at most 18
    digits, so `+` and `-` can never round; a result above the bound raises instead. It also
    rejects absurd input such as `1E+1000000`. The check uses `copy_abs()`, which is exact.
- **Client:** the name must be non-empty after stripping, max 100 characters, and duplicates are
  allowed. An admin can rename a client. Details (implemented in `client.py`, CR 02):
  - **`Client` is a plain class, not a dataclass:** it is an *entity* (identity matters), not a value
    object like `Money`. `==` and `hash` are inherited from `object`, so two clients are equal only
    if they are the same object. The SQLite adapter (CR 16) doesn't need ID-based equality
    either: repositories still hand out copies, and callers compare IDs.
  - **`id`** is a plain attribute annotated `Final[UUID]`, set to `uuid4()` in `__init__`. mypy
    rejects any reassignment; there is no runtime enforcement.
  - **Rebuilding a stored client (CR 16).** `__init__` takes a keyword-only `id: UUID | None =
    None` (None draws a `uuid4()`), and `Client.restore(*, id, name, status)` rebuilds a row
    exactly: it runs `__init__` (so every name rule applies), then sets the status from inside
    the class. A `Final` attribute can only be assigned in `__init__`, which is why the ID enters
    there. `restore` refuses an `ANONYMISED` client whose name isn't `ANONYMISED_CLIENT_NAME`, so
    a corrupt row can't bring an erased name back. `Account.restore` (balance and status, no
    ledger replay; a closed account holding money, a negative balance or another currency is
    refused) and `User.restore` (`is_active`) work the same way. Storage adapters only.
  - **`name`** is a read-only `@property` backed by `_name`, and changes only through `rename()`
    (no setter). The length limit is counted **after** stripping, in `str` characters (code
    points). Only surrounding whitespace is stripped; inner whitespace is kept.
  - A name that is not a `str` raises `TypeError` (a programming error). An empty or too-long name
    raises `InvalidClientNameError`, whose message gives only the reason (`Invalid client name:
    must not be empty`), **never the name itself**: names are personal data, and messages end up
    in logs. A failed `rename()` keeps the old name.
  - **`status`** is a `ClientStatus` `StrEnum`: `ACTIVE` (the default), `CLOSED` or
    `ANONYMISED` (CR 15). It is a read-only `@property` backed by `_status` (CR 14; a plain
    attribute before, and no reader changed when it became a property), and changes only through
    **`close()`**, which raises `ClientClosedError` unless the client is `ACTIVE`, and
    **`anonymise()`** (CR 15). There is no reopening and no way back from `ANONYMISED`.
  - **A closed client is frozen (CR 14):** `rename()` raises `ClientClosedError` (checked before
    the name), and `Account.open` refuses it. Both use "not `ACTIVE`", so an `ANONYMISED` client
    is refused too, with the same error. `Client` holds no money and doesn't know its accounts,
    so `close()` checks only the client itself; `Bank.close_client` pays out and closes the
    accounts.
  - **`anonymise()` (CR 15, the hard close):** replaces the name with the constant
    `ANONYMISED_CLIENT_NAME` (`"Anonymised client"`, the same for every client) and sets
    `ANONYMISED`. It raises `ClientAnonymisedError` for an anonymised client, then
    `ClientNotClosedError` unless the client is `CLOSED` ("not `CLOSED`", so a status added later
    is refused too). The old name is not kept anywhere. `Bank.anonymise_client` deletes the login
    and redacts the ledger in the same unit of work.
- **Account:** one currency. A client may have several accounts, including several in the same
  currency. `balance` is a read-only `@property`. `deposit()`, `withdraw()` and `transfer_to()`
  change it and **return** the `Transaction`(s). They don't store history. Details (implemented
  in `account.py`, CR 03 and CR 07):
  - **A plain class with `__slots__`**, an entity like `Client` (identity equality). `id` (a
    `uuid4`), `client_id` and `currency` are `Final`. There is no history attribute, and
    `__slots__` makes that structural.
  - **`status`** is an `AccountStatus` `StrEnum` (`OPEN`, `CLOSED`), a read-only `@property`
    backed by `_status` since CR 14, changed only by **`close()`**: `AccountClosedError` if it is
    already closed, then `AccountNotEmptyError` unless the balance is exactly zero
    (`Decimal` compares by value, so `0.00 == 0`). The history stays in the ledger.
  - **`pay_out(*, client, performed_by, clock)`** (CR 14) returns a `CLOSING_PAYOUT` of the
    whole balance, titled `CLOSING_PAYOUT_TITLE` ("Paid out externally": the money leaves the
    bank, there is no real payment integration), and sets the balance to zero. It runs the
    balance through the usual `_check_operation` and `_record`, so the check order and "build
    first, assign last" apply unchanged, and a zero balance fails `require_positive`
    (`InvalidAmountError`: a payout of nothing is not a payout). It doesn't close the account;
    `close()` does. A `CLOSING_PAYOUT` is a debit, so the ledger invariant holds.
  - **The owning `Client` is passed to each operation** (`client=`), because the transaction
    snapshots the client's current name and the account knows only `client_id`. The account checks
    `client.id == self.client_id` and raises `ValueError` otherwise (a programming error in the
    caller). Passing the object rather than a name string lets the account verify ownership.
  - **Check order** for `deposit` / `withdraw`: programming errors (`TypeError` for non-`Money` or
    non-`Client`, `ValueError` for the wrong client), then `AccountClosedError`, then
    `CurrencyMismatchError`, then `InvalidAmountError` (not positive, or a deposit that would push
    the balance over `MAX_AMOUNT`), then, for withdrawals only, `InsufficientFundsError`. A
    withdrawal may take the balance to exactly zero.
  - **Build first, assign last:** every check, and building the `Transaction` (including calling
    the clock), happens before the balance changes, so any failure leaves the account unchanged
    with nothing to roll back. The private `_entry()` builds a ledger entry without changing
    anything; `_record()` (deposit, withdraw, pay_out) and `transfer_to()` are the only code that
    writes the balance, always as the last step.
  - **`transfer_to(receiver, money, *, client, receiver_client, performed_by, title=None,
    clock)`** returns `(outgoing, incoming)`. Check order: receiver type (`TypeError`), same
    account (`SameAccountTransferError`), title, then the sender's usual checks (money type,
    client, closed, currency, positive), then the receiver's (client, closed, currency), then
    funds (`InsufficientFundsError`), then the receiver's new balance (`InvalidAmountError`
    above `MAX_AMOUNT`). Build first, assign last covers *both* accounts: both new balances are
    computed and both entries built before either balance is assigned, so a full receiver
    leaves the sender untouched. Inside `Account`'s own methods `receiver._balance` is fine: a
    leading underscore means "internal to this class", not "this instance".
- **Opening balance:** an initial balance > 0 is recorded as an opening `DEPOSIT`. Invariant:
  **balance == sum of the account's ledger entries.** `Account(client_id, currency)` creates an
  empty account (no transaction); the alternative constructor
  `Account.open(client, currency, initial_balance, *, performed_by, clock)` returns
  `(account, opening_transaction | None)`: `None` for a zero balance, `InvalidAmountError` for a
  negative one.
- **Transaction** (frozen dataclass): `id`, `account_id`, `client_id`, `client_name` (snapshot for
  humans, kept after a rename; a hard close redacts it to the placeholder, CR 15), `type`,
  `amount`, `timestamp` (UTC), `balance_after`, `performed_by` (the ID of the `User` who made
  it), optional `transfer_id` and `title`.
  Types: `DEPOSIT`, `WITHDRAWAL`, `TRANSFER_OUT`, `TRANSFER_IN`, `CLOSING_PAYOUT`. Details
  (implemented in `transaction.py`, CR 03):
  - **Frozen, slotted and `kw_only`:** immutable, with value equality and a hash; every field is
    passed by name, because 11 fields (several of the same type) are easy to swap positionally.
    `id` defaults to a fresh `uuid4()`; `timestamp` deliberately has no default.
  - **`amount` is always positive;** the type gives the direction. The read-only `signed_amount`
    property returns `+amount` for credits (`DEPOSIT`, `TRANSFER_IN`) and `-amount` for debits,
    so the invariant is `sum(t.signed_amount for t in transactions) == balance`.
  - **The timestamp must have `tzinfo is datetime.UTC`**, else `ValueError`. That rejects naive
    datetimes and other zones, including zero-offset ones such as GMT or `Europe/London` in winter,
    whose offset is only *sometimes* zero. Callers with another UTC object convert with
    `.astimezone(UTC)`.
  - `performed_by` is always a real user's ID: `Bank` records the acting user's ID (CR 11).
- **Transfer:** double entry: a `TRANSFER_OUT` and a `TRANSFER_IN` sharing one `transfer_id`. Same
  currency only, to any open account. Optional title, max 140 characters. Details (implemented in
  `account.py` and `bank.py`, CR 07):
  - **One timestamp and one `transfer_id`:** the clock is called once and `uuid4()` once, and
    both entries use them, so the two halves of one transfer never show different times.
  - **`performed_by` is the same on both entries:** the user who made the transfer. The
    receiver's owner did nothing.
  - **Title rules** (the `Client` name rules): surrounding whitespace is stripped; empty after
    stripping or longer than `MAX_TITLE_LENGTH` (140, in `transaction.py`) raises
    `InvalidTransferTitleError`; anything other than `str` / `None` raises `TypeError`. The
    message never contains the title (free text, may hold personal data).
  - **`Bank.transfer(from_account_id, to_account_id, money, *, actor, title=None)`
    returns only the sender's `TRANSFER_OUT`.** It carries the `transfer_id`; the `TRANSFER_IN`
    holds the receiver's balance and name, which the sender must not see, so it stays in the
    ledger. `POST /transfers` returns the same entry (CR 10): its `transfer_id` is "the transfer
    ID" of CR 10's criterion, and the receiver's `TRANSFER_IN` is never shown to the sender.
- **Statement:** per account, optional date range, opening balance, transactions oldest first,
  totals in and out, closing balance. There is no combined cross-currency statement. Details
  (implemented in `statement.py` and `bank.py`, CR 08):
  - **`await bank.statement(account_id, *, actor, start=None, end=None)`**, keyword-only. The
    period is the ledger query's: timezone-aware `datetime`s in any zone, half-open
    `[start, end)`, so consecutive periods never overlap. The `Statement` stores the bounds
    converted to UTC (`tzinfo is UTC`, like `Transaction`). The API takes datetimes too, not
    dates (CR 10): "which day, in whose time zone" depends on the customer, and a client can
    send `2026-01-01T00:00:00+01:00`. Without bounds it covers the whole history.
  - **A frozen, slotted, `kw_only` dataclass** with only the inputs as fields: `account`, `start`,
    `end`, `opening_balance`, `transactions` (a `tuple`, because `frozen` is shallow). `account`
    is the snapshot read in the same unit of work: `account.balance` is the balance *then*,
    `closing_balance` the balance at the end of the period.
  - **Derived values are properties:** `total_in` / `total_out` split on the new
    `Transaction.is_credit` (`DEPOSIT`, `TRANSFER_IN`; `signed_amount` uses it too), and
    `closing_balance` adds the `signed_amount`s onto the opening balance. So an inconsistent
    statement can't be built, and `opening + in - out == closing` compares two calculations.
  - **Opening balance** = the sum of the `signed_amount`s of the entries before `start` (a second
    ledger query with `end=start`); zero without a `start`. `[beginning, start)` and
    `[start, end)` tile the ledger, so an entry exactly at `start` is counted once.
  - **Check order:** ID and actor guards, account lookup and the actor's access (both
    `AccountNotFoundError`, CR 11), then the bounds (checked
    by the period query, which runs first so errors name the right bound). Bad bounds raise
    `TypeError` / `ValueError`: programming errors at this level. The API rejects every bad
    bound with `422 validation_error` before `Bank` is called (CR 10): a naive bound, `from`
    after `to`, and a bound with no UTC equivalent, which the schema converts to UTC itself, so
    `Bank`'s own conversion can't raise `OverflowError` (a 500) on HTTP input.
  - **The statement only validates what keeps it truthful**, all as `ValueError` (only `Bank`
    builds one): UTC bounds, an opening balance in the account's currency, and no transaction of
    another account. The last check is what makes "no combined statement" structural.
  - **`str(statement)`**: a header, the period (`all history`, `from ...`, `before ...` or both;
    "before" because `end` is excluded), the opening balance, one `str(transaction)` line per
    entry (or `No transactions in this period`), total in, total out and closing balance.
- **Balances report:** `await bank.balances_report()` returns a frozen `BalancesReport` (in
  `report.py`, CR 08): a tuple of `ClientBalances(client, accounts)`, every client in creation
  order with their accounts in opening order (a client without accounts is included). A
  `ClientBalances` rejects another client's account (`ValueError`). `totals` is a
  `dict[Currency, Money]` of the currencies held (an account at 0.00 counts), in `Currency`
  declaration order, built with `defaultdict(Decimal)`; there is no grand total (no exchange).
  Closed clients and accounts (CR 14) are included, at 0.00.
- **User** (CR 11, `user.py`): a login. Details:
  - **A plain class with `__slots__`**, an entity like `Client`. `id`, `username`,
    `password_hash`, `role` and `client_id` are `Final`; `is_active` is a read-only `@property`
    (CR 14), changed only by **`deactivate()`**, which is one-way and idempotent (deactivating
    twice changes nothing; unlike a second `close()`, there is no request it could reject).
    `Bank.close_client` disables a closed client's login. The login is kept, not deleted, so a
    closed client's **username stays taken** until a hard close (`Bank.anonymise_client`, CR 15)
    deletes the login; then the username is free for a new user. Every constructor
    argument is keyword-only: `username` and `password_hash` are both `str` at runtime and easy
    to swap.
  - **`role`** is a `Role` `StrEnum`, `ADMIN` or `CUSTOMER`. A customer must have a `client_id`
    and an admin must not (`ValueError`).
  - **Usernames:** 3 to 32 ASCII characters from `A-Z a-z 0-9 . _ -`, starting with a letter or
    digit, checked with `USERNAME_PATTERN.fullmatch` *before* lowercasing (so look-alikes such as
    the Kelvin sign `K`, which `.lower()` turns into an ASCII `k`, are rejected), then stored in
    lower case: usernames are case-insensitive. A rule break raises `InvalidUsernameError`, whose
    message never contains the username.
  - **`password_hash`** is a `PasswordHash`, a `typing.NewType` over `str`: free at runtime, but
    mypy rejects a plain `str` (such as a password) where a hash is expected. The plain password
    never reaches the domain: the API hashes it (Argon2id) first. Neither `__repr__` nor
    `__str__` shows the hash.
  - **`can_operate(account)`** is the access rule: an active admin may operate any account, an
    active customer only their own (`account.client_id == self.client_id`), an inactive user none.
- **Time** comes from an injectable `clock: Callable[[], datetime]` (the `Clock` type alias in
  `transaction.py`), so tests use a fixed time. The clock is **passed to each operation**
  (`clock=`, default `utc_now`), not stored on the account: repositories copy accounts (CR 04) and
  a database adapter would rebuild them, and neither should carry a function. The `Bank` (CR 05) owns one
  clock and passes it to every call.

## Sync core, async shell

The project uses **async on purpose, as a teaching example** (owner's decision, see
[python-guide/08-async.md](../python-guide/08-async.md)). The rule is:

- **Domain classes are synchronous:** `Money`, `Client`, `Account`, `Transaction`, the read
  models `Statement` and `BalancesReport`, and the exceptions only do validation and
  arithmetic. There is nothing to wait for, so they stay plain and easy to test.
- **The storage and service layers are async:** each repository is an async `Protocol`, with
  in-memory implementations and, since CR 16, SQLite ones. `Bank` did not change for them.
- **`Bank` is the async service** that callers use. It loads objects from the repositories, calls
  the synchronous domain methods, and saves the results through a Unit of Work.
- The HTTP entry point is FastAPI, served by Uvicorn, which runs the event loop. A CLI or demo
  script, if added, would be the only place that calls `asyncio.run()`.

```
HTTP ─▶ FastAPI routes (api/) ──await──▶ Bank (async service, locks, UoW) ──await──▶ Repositories
                                               │                                         ▲
                                               └── calls sync methods on ──▶ Account ────┘
                                                                               └── returns ▶ Transaction ─▶ ledger
```

Details (implemented in `bank.py`, CR 05):

- **Constructor and composition root.** `Bank(*, new_uow: UnitOfWorkFactory, clock: Clock = utc_now)`,
  keyword-only. The composition root (a test fixture, or the API's `lifespan`) builds it:
  `storage = InMemoryStorage()` and `Bank(new_uow=lambda: InMemoryUnitOfWork(storage))`. `Bank`
  never imports `banking.in_memory`.
- **One unit of work per method, reads included.** Every method is a single
  `async with self._new_uow() as uow:` block. A read-only block stages nothing, so its commit is a
  no-op. `open_account` stages the account and its opening `DEPOSIT` in the same block. (Since
  CR 10, `deposit`, `withdraw` and `transfer` first run one extra read-only block, the existence
  check before locking; all their writes are still in one block. See
  [Concurrency](#concurrency).)
- **Snapshots are returned.** Reads return the repository's copies; `create_client`,
  `rename_client` and `open_account` return the object they built or changed, which is safe
  because storage holds a deep copy. Changing a returned object changes nothing stored.
- **ID type guards.** A `client_id` / `account_id` that is not a `UUID` raises
  `TypeError("client_id must be a UUID, not str")` before a unit of work opens (otherwise a string
  ID would give a misleading "not found"). Names, currencies and money are checked by `Client`
  and `Account`, not repeated in `Bank`, with one exception (CR 12): a call with an
  `idempotency_key` fingerprints the money and the title, so it checks their *types* first
  (`_require_money`, `_require_title`), and the key's form (`_require_idempotency_key`). Their
  *rules* (positive, decimals, currency, length) are still checked by `Account`. `open_account` also guards `performed_by`, and the
  account methods guard `actor` (`TypeError("actor must be a User, not UUID")`), because nothing
  downstream checks them (a `str` would end up in the ledger). The guards run before the
  account's lock is taken, so the lock registry is only ever keyed by `UUID`s.
- **Check order:** ID guard, then the storage lookup (`...NotFoundError`), then domain validation.
  So `open_account` with an unknown client raises `ClientNotFoundError` even if the currency or
  initial balance is also wrong. A *keyed* money call (CR 12) adds the key, money-type and
  title-type guards after the ID, actor and same-account checks and before the lookup, so a
  non-`Money` argument is a `TypeError` before `AccountNotFoundError` there; *unkeyed* calls
  keep this order exactly. `create_client` validates the name before opening a unit of work.
- **`list_accounts` checks the client:** an unknown client raises `ClientNotFoundError`; a client
  without accounts gives `[]`.
- **Who acts (CR 11).** `get_account`, `deposit`, `withdraw`, `transfer` and `statement` take a
  required keyword-only **`actor: User`**: `Bank` checks the actor may operate the account and
  records `actor.id` as `performed_by`, from one argument, so a caller can't authorize one user
  and record another. `open_account` takes a required keyword-only **`performed_by: UUID`** (the
  admin who opens it, recorded on the opening `DEPOSIT`). Since CR 13, `create_client` and
  `rename_client` take a required keyword-only `performed_by: UUID` too, and all three record
  it in their audit entry (see [Storage](#storage-repositories-ledger-and-unit-of-work)). A
  `UUID`, not `actor: User`: `Bank` authorizes nothing with it, so it only needs the ID.
- **Ownership: "not yours" is "not found", in one place.** The module-level
  `_require_access(actor, account)` raises `AccountNotFoundError(account.id)`, the exact
  exception and message of an unknown ID, unless `actor.can_operate(account)`. `get_account` and
  `statement` call it right after their lookup; the money methods call it inside
  `_require_accessible` before any lock (see [Concurrency](#concurrency)). `Bank` never checks
  *roles* for its admin methods (`create_client`, `rename_client`, `open_account`,
  `close_account`, `close_client`, `anonymise_client`, `list_clients`, `get_client`,
  `balances_report`, `audit_log`): the API guards their endpoints with `require_admin`.
- **Users (CR 11).** `create_client(name, *, username, password_hash, performed_by)` builds the
  `Client` (`performed_by`'s type checked first, then the name) and its customer `User`, and stores both in **one** unit of work: a taken
  username (`UsernameTakenError`) stores no client either. `create_admin(username,
  password_hash)` stores an admin (the lifespan ensures the first one exists). `get_user(user_id)` and
  `get_user_by_username(username)`; the latter applies `USERNAME_PATTERN` first and only ever
  raises `UserNotFoundError` (or `TypeError`), so a malformed or look-alike name is simply "not
  found", lowercases, then looks up. **Every user creation holds `self._users_lock`** (one
  `asyncio.Lock`) around its unit of work including the commit: unique usernames are a
  read-check-write across the whole user store, and a lock protects an invariant, not one
  method, so every writer takes it.
- **`open_account` and `rename_client` take the client's lock (CR 14)**, after an existence
  check (`_require_client_exists`) that runs before the lock, and the lock encloses the commit.
  Without it, a rename racing `close_client` would write back the whole client it read, status
  `ACTIVE` included, and an account opened while the client is being closed would stay open
  under a closed client. A rename still takes no *account* lock: a deposit only *reads* the
  client (for the name snapshot), so a rename racing a deposit gives it either the old or the
  new name, both correct at that moment. All locks are under [Concurrency](#concurrency).
- **Closing (CR 14).** `close_account(account_id, *, performed_by)` closes an empty account
  under its lock (an existence check first), with one `ACCOUNT_CLOSED` audit entry
  (`{"client_id": ...}`), and returns it. `close_client(client_id, *, performed_by)` takes the
  client's lock and every account lock, then in **one** unit of work closes the client
  (`ClientClosedError` if it already is), deactivates its login, and for each open account
  appends a `CLOSING_PAYOUT` if it holds money and closes it; accounts closed earlier are
  skipped, and an empty one gets no zero-amount payout. One `ACCOUNT_CLOSED` entry per account
  it closes and one `CLIENT_CLOSED` (`{"user_id": <the disabled login's ID>}`) go into the same
  unit of work, after the writes; no amounts (the payouts are ledger entries with
  `performed_by`). Check order: ID guards, unknown client, the locks, then `ClientClosedError`,
  *then* the login lookup, so an already closed (or anonymised, login-less) client is a
  409. A client without a login under an active client is a broken invariant, so
  `close_client` raises `RuntimeError` (a 500), never the 401-mapped `UserNotFoundError`:
  `UserRepository.get_by_client` returns `None` rather than raising. Closing the last account
  doesn't close the client.
- **Hard close (CR 15).** `anonymise_client(client_id, *, performed_by)` takes **only the
  client's lock** (after the usual existence check), and in **one** unit of work calls
  `client.anonymise()`, deletes the login (`users.delete`), redacts the client's name snapshots
  in the ledger (`transactions.redact_client_name(client_id, placeholder=client.name)`), stores
  the client and appends a `CLIENT_ANONYMISED` audit entry (`{"user_id": <the deleted login's
  ID>}`). Check order: ID guards, unknown client (`ClientNotFoundError`, before the lock), then
  `ClientAnonymisedError`, then `ClientNotClosedError`, *then* the login lookup (`RuntimeError`
  for a closed client without a login, a broken invariant), then the writes. The status check
  comes first so a second hard close is a 409, not the 500 meant for a broken invariant. No
  account lock: once `CLOSED` is committed, a client's balances and ledger entries can't change
  (lock invariant 2 under [Concurrency](#concurrency)).
- **Reads (CR 08):** `statement` and `balances_report` each read everything in **one** unit of
  work and take **no lock**. A reader can't see half an operation, because a commit is a few
  `dict.update` calls with no `await`. Strictly, the in-memory unit of work reads committed data
  live (a `ChainMap`), which is "read committed", not a snapshot; it acts as a snapshot only
  because no repository `await` ever suspends, so the whole block runs without another task in
  between. On SQLite (CR 16) the guarantee is stronger and doesn't depend on that: the block is
  one `BEGIN IMMEDIATE` transaction, and no other writer runs while it does, so the reads are
  serializable. (Another database would need at least snapshot isolation, `REPEATABLE READ`.)
  That is also why `balances_report` does not call
  `list_clients()` and `list_accounts()` (N+1 separate blocks). Locking every account instead
  would stop all money movement while an admin reads a report.

Honest note: with in-memory repositories nothing really waits, so async brings no speed-up
here. Its value in this project is learning the patterns in a codebase small enough to read.

## Storage: repositories, ledger and Unit of Work

- Repositories: clients, accounts, **transactions (the ledger)**, users, idempotency keys, audit log.
  CR 04 adds the first three as async `Protocol`s in `repositories.py`, with dict-backed
  implementations in `in_memory/`; CR 11 adds users, CR 12 idempotency records, CR 13 the audit
  log.
- The ledger is **append-only, with one exception**: entries are never deleted and no field of
  an entry changes, except that a hard close (CR 15) redacts a client's `client_name` snapshots
  through the one narrow method `redact_client_name`. There is no general update or delete.
  Transactions are linked to accounts by ID, and are not an attribute of `Account`.
- The audit log is **strictly append-only**: no updates or deletes, ever (it holds no personal
  data, so a hard close has nothing to erase from it).
- **Unit of Work:** `Bank` writes inside `async with uow:`. Staged changes are applied only if the
  block finishes. If it raises, nothing is applied. This makes a transfer (two balances and two
  ledger entries) **atomic**. On SQLite (CR 16) it *is* a database transaction.
- **Two backends, one contract.** In memory (the default) everything is lost on restart. With
  `BANKING_DATABASE_URL` set to a `sqlite+aiosqlite:///...` file URL, the data lives in that
  SQLite file (CR 16; dropped from 1.0.0 on 2026-12-13, revived on 2026-12-14). The same contract
  tests (`tests/shared/`) run against both, through one parametrized fixture.

Details (implemented in `repositories.py`, `unit_of_work.py` and `in_memory/`, CR 04):

- **The unit of work owns the repositories.** Code reaches storage only as `uow.clients`,
  `uow.accounts`, `uow.transactions`, `uow.users` (CR 11), `uow.idempotency` (CR 12) and
  `uow.audit_log` (CR 13), inside an `async with uow:` block; outside a block the
  properties raise `RuntimeError`. So no write can bypass a unit of work.
- **One unit of work per operation.** `Bank` (CR 05) receives a `UnitOfWorkFactory`
  (`Callable[[], UnitOfWork]`) and a clock, and calls `async with self._new_uow() as uow:` in every
  method. A shared instance would mix concurrent operations' staged changes, so entering an active
  unit of work raises `RuntimeError`. The composition root builds storage once:
  `storage = InMemoryStorage()` and `new_uow=lambda: InMemoryUnitOfWork(storage)`.
- **Copies:** `Client` and `Account` are stored as a `copy.deepcopy` (on `add` and `update`) and
  returned as a fresh one (on `get` and the list methods). Changing a loaded object changes
  nothing until `update()` is called and the block commits. `Transaction` is frozen and is not
  copied. Entities keep identity equality, so tests compare `id` and fields, not `==`.
- **Staging with read-your-writes:** each block stages its writes in a private, empty
  `InMemoryStorage`. The repositories read through `collections.ChainMap(staged, committed)`, so a
  block sees its own staged changes, and other blocks see committed data only.
- **Commit on normal exit, discard on any exception** (including `asyncio.CancelledError`).
  `__aexit__` returns `None`, so the exception propagates. The commit is one `dict.update` call
  per repository (and, since CR 15, a `pop` per deleted user), with no `await` and no validation (every check ran when the change was staged), so it can't
  fail halfway and no other task can see it half-applied.
- **`add` / `update` / `append`; one delete (users) and one redaction (the ledger).** `add` and
  `append` of an existing ID raise `ValueError`; `update` of an unknown ID raises
  `ClientNotFoundError` / `AccountNotFoundError`, as does `get`. Writes check the argument type
  (`TypeError`). Listing an unknown client's accounts gives an empty list: the repository
  doesn't check references, `Bank` does. Since CR 15, `UserRepository.delete(user_id)` and
  `TransactionRepository.redact_client_name(client_id, *, placeholder)` exist for the hard
  close only; each takes IDs, so a database would do it in one statement (`DELETE ... WHERE id
  = ?`, `UPDATE transactions SET client_name = ? WHERE client_id = ?`).
- **Deletes through the `ChainMap`: tombstones (CR 15).** `ChainMap(staged, committed)` can't
  delete a committed entry (`del` and `pop` reach only the staged map). So a unit of work's
  staging `InMemoryStorage` has a `deleted_users: set[UUID]`: `InMemoryUserRepository.delete`
  unstages the user (if staged) and adds its ID to that set, every read of the repository skips
  IDs in it (`_exists`, `_live_users`; a username deleted in the block is free again in the same
  block), and `InMemoryStorage.apply()` removes them from the committed users on commit,
  **after** the users' update (`pop(user_id, None)`, so it can't fail halfway). A failed block
  drops the set with the rest of its staging area. The committed storage's set is always
  empty. Like any "deleted" flag in a hand-written unit of work, a tombstone holds only if
  nobody writes the row back: `apply()` is an upsert, so lock invariant 1 (every write to a
  client or its login holds the client's lock) is what keeps a deleted login deleted.
- **The ledger redaction (CR 15)** writes a `dataclasses.replace(entry, client_name=...)` copy
  of each of the client's entries (the same ID, every other field kept) into the staged layer,
  where it shadows the committed entry; `apply()`'s `dict.update` then replaces the value but
  keeps the key's position, so the ledger's order (and so equal-timestamp order in statements)
  is unchanged. Entries already showing the placeholder are left alone.
- **Ledger lookup by ID (CR 12):** `get(transaction_id)` returns the entry (staged ones included)
  or raises `TransactionNotFoundError`, like the other repositories' `get`. A replay reads its
  original transaction with it.
- **Ledger queries:** `list_by_account(account_id, *, start=None, end=None)` returns oldest first
  (equal timestamps keep append order) within the half-open range `[start, end)`. Bounds must be
  timezone-aware `datetime`s in any zone (`TypeError` / `ValueError` otherwise), and `start > end`
  raises `ValueError`.
- **Last commit wins.** The unit of work doesn't detect two blocks updating the same account;
  CR 06's per-account lock prevents that lost update: it encloses the whole block, including
  its exit.
- **Users (CR 11):** `UserRepository` has `add`, `get` and `get_by_username` (an exact match;
  `Bank` lowercases), and since CR 14 `update(user)` (`UserNotFoundError` for an unknown ID; no
  username check, because `username` is `Final`) and `get_by_client(client_id)`, which returns
  the client's login or `None` (an anonymised client has none, which is normal, and
  `UserNotFoundError` means 401 at the API); since CR 15 also `delete(user_id)` (tombstones,
  above). `add` raises `UsernameTakenError` if
  another user, committed or staged in the same block, has the username; the check scans every
  user (O(n), fine in memory; a database would use a unique index). Users are deep-copied like
  clients.
- **Idempotency records (CR 12):** `IdempotencyRepository` has `get(user_id, key)`, which
  returns the record or `None` (no record is the normal case, not an error), and `save(record)`,
  which stages it and replaces any record of the same user and key. Records are kept under
  `(user_id, key)`, are frozen (not copied), and are never deleted: an expired one is simply
  overwritten, because a delete through the `ChainMap` would only reach the staged layer.
  `get` returns expired records too; expiry is `Bank`'s business, because it owns the clock.
- **The audit log (CR 13):** `AuditLogRepository` has `append(entry)`, `list_newest_first(*,
  limit, offset)` and `count()`, and no update or delete. An `AuditEntry` is frozen (ID,
  timestamp, `performed_by`, `action`, `target_id`, `details`); its `details` are a read-only
  `MappingProxyType` copy of `str` to `str`, because `frozen=True` is shallow. Newest first is
  by timestamp; equal timestamps list the later-*stored* entry first (committed entries in
  commit order, then the block's staged ones): `sorted(reversed(entries), key=...,
  reverse=True)`, a stable sort. `count()` includes staged entries.
- **Admin actions are audited in their own unit of work.** `create_client` (`CLIENT_CREATED`,
  details `{"user_id": ...}`), `rename_client` (`CLIENT_RENAMED`, no details) and
  `open_account` (`ACCOUNT_OPENED`, details `{"client_id": ..., "currency": ...}`) stage the
  entry last in the block that does the action (`Bank._audit`, like `_remember`), so the action
  and its entry are stored together or not at all, and a rejected action logs nothing. Money
  operations are not audited: the ledger has them, with `performed_by`. `create_admin` is not
  audited either: only the lifespan calls it, so no admin performs it. Appends need no lock: each
  is a new `uuid4` key in the block's own staging dict, with no read-check-write.
- **No personal data in the audit log.** `details` hold IDs and codes only, never names,
  usernames or titles: the log is strictly append-only, so a hard close (CR 15) could never
  erase them.
  `Bank.audit_log(*, limit=50, offset=0)` returns an `AuditLogPage` (entries, total, limit,
  offset) read in one block; it checks the page itself (`TypeError` / `ValueError`, a `bool` is
  not an `int` here), because Python callers bypass the API's query model.
- `__repr__` of storage, repositories and the unit of work shows counts, never contents (client
  names and usernames are personal data).

Details (implemented in `sqlite/`, CR 16):

- **A separate persistence model.** The domain classes are not mapped: they use `__slots__` and
  `Final`, and mapping would make every loaded object session-bound, which breaks "repositories
  hand out copies". `models.py` holds one `*Row` class per table on one `Base.metadata`, and
  each repository translates both ways (`Client.restore(...)` out, `ClientRow(...)` in). The
  domain imports nothing from SQLAlchemy; `import banking` doesn't load it.
- **Schema.** `clients`, `accounts`, `transactions`, `users`, `idempotency_records`,
  `audit_log`. A `seq INTEGER PRIMARY KEY` (SQLite's rowid, assigned in insert order) only where
  the contract promises an order: clients and accounts in creation order, the ledger's append
  order for equal timestamps, the audit log's storage order. The UUID stays the identity, as a
  unique column. Users are keyed by ID with a unique `username`; idempotency records by
  `(user_id, key)`. No foreign keys: repositories don't check references (`Bank` does), and the
  shared tests store, for example, ledger entries for accounts that were never stored.
- **Types.** Money is `DecimalText`: the exact `str(Decimal)` in a TEXT column, because SQLite's
  NUMERIC is a float and `999999999999999.99` has one digit more than a double holds; the
  exponent survives too (`10.5` stays `10.5`). Times are `UtcDateTime`: naive UTC text in
  SQLAlchemy's fixed-width format (so text order is time order), with `datetime.UTC` attached on
  the way out, the very object the domain checks with `is`. Enums are stored by name (equal to
  the value for every `StrEnum` here), UUIDs as 32 hex characters, audit `details` as JSON. The
  repositories check every argument the Protocols promise to check *before* any SQL runs: an
  error inside a `TypeDecorator` arrives wrapped in `StatementError`.
- **Every read is a `select()`, never `session.get()`.** A select first flushes the session's
  pending changes (autoflush), so a block reads its own writes, like the `ChainMap`. Every read
  builds a new domain object, so callers get copies, like `deepcopy`.
- **The versioned repositories keep the rows they read.** `ClientRow`, `AccountRow` and
  `UserRow` have a `version` column (`version_id_col`, JPA's `@Version`). The session's identity
  map holds rows only weakly, so once `get()` has turned a row into a domain object Python would
  free it, and `update()`'s select would load the *current* version: the check would compare a
  version with itself. Each of these repositories therefore holds its rows in a dict for the
  unit of work's lifetime (found by the stale-data test, not foreseen in the plan).
- **Writes.** `add` / `append` select by ID (`ValueError` if present), then `session.add(row)`;
  `update` selects the row (`...NotFoundError` if absent) and copies the changeable fields onto
  it. `users.delete` deletes the row and **flushes at once**: inside one flush SQLAlchemy emits
  INSERTs and UPDATEs before DELETEs, so re-adding the freed username in the same block would
  otherwise hit the unique index. The repository also remembers the IDs deleted in the block,
  so their reuse raises `ValueError`, like the in-memory tombstones. `redact_client_name` is one
  ORM `UPDATE ... WHERE client_id = ? AND client_name != ?`; `seq` and every financial field stay.
  `idempotency.save` selects, then updates or adds (never two INSERTs for one key).
- **The version only moves when a value changes.** SQLAlchemy compares attribute history with
  `==`, so copying an equal value emits no UPDATE: `Decimal("150.0")` replacing
  `Decimal("150.00")` would keep the old text. No domain operation produces an equal balance
  with a new exponent, so this is a documented limit, not a bug.
- **The unit of work** opens one `AsyncSession` in `__aenter__` (no SQL yet), builds the six
  repositories on it, and in `__aexit__` commits or rolls back, then always closes the session
  (which returns the connection to the pool). A commit can fail here, unlike in memory: a lock
  timeout, a unique index, a stale version. The error then propagates as a 500, and nothing is
  stored.
- **Engine** (`create_sqlite_engine`): `hide_parameters=True`, so error messages and logs show
  the SQL but never the values (names, usernames, password hashes); never turn on `echo`, which
  logs them separately. Every connection uses WAL, and every transaction starts with `BEGIN
  IMMEDIATE` (see [Concurrency](#concurrency)). In-memory SQLite URLs are refused: they share
  one connection, so concurrent units of work would share one transaction.
- **Schema creation: `create_all` plus a version stamp, no Alembic yet.** `create_schema()`
  creates missing tables and stamps `PRAGMA user_version = 1` on a new database, and refuses to
  start (`RuntimeError`) on a database stamped with another version, because `create_all`
  never alters an existing table. The first CR that changes the schema brings Alembic and
  stamps existing databases.
- **Personal data on disk.** Names, usernames and password hashes now live in a file, which is
  git-ignored with its `-wal`, `-shm` and `-journal` companions. A hard close still erases them
  (an UPDATE and a DELETE); old values can stay in free pages or the WAL until overwritten
  (`PRAGMA secure_delete` could be a later CR).

## Concurrency

- asyncio runs on one thread, and a task only pauses at an `await`. The danger is a
  read-check-write sequence that spans an `await` (a lost update, e.g. two withdrawals both seeing
  the same balance).
- **One `asyncio.Lock` per account** (owner's decision) guards every read-check-write. Operations on
  different accounts run concurrently (interleaved on one event loop, not in parallel: see
  [08-async.md §1](../python-guide/08-async.md#1-the-mental-model)).
- **Transfers take both locks in sorted account-ID order**, which prevents deadlocks.
- **One `asyncio.Lock` per client (CR 14)** for the writes that change a client, its login or
  the set of its accounts: `rename_client`, `open_account`, `close_client`, `anonymise_client`
  (CR 15). **The global lock order: a client's lock first, then account locks in sorted ID
  order; never a client lock while holding an account lock.**
- **Two lock invariants that later CRs must keep (written down in CR 15):**
  1. **Every write to a client record or to a customer's login (`clients.update`,
     `users.update`, `users.delete`) holds that client's lock**, which encloses the commit. In
     memory, `apply()` is an upsert: a stale update staged before a hard close and committed
     after it would bring the deleted login (or the erased name) back. A future password
     change, re-activation or "unlock user" must take the client's lock too. Admin logins have
     no client and are never deleted, so they are outside this rule.
  2. **No ledger entry is ever appended for a `CLOSED` account** (`Account` checks its status
     inside the account lock), and no account is opened for a non-active client
     (`open_account`, under the client lock). So once `CLOSED` is committed, a client's ledger
     entries are final, and `anonymise_client` needs no account lock. A race test pins this.
- **`_users_lock` is not taken by a delete (CR 15).** It protects one invariant, unique
  usernames, during the read-check-write of a creation. A delete can only free a username, never
  create a duplicate: a creation racing it reads the username either taken (nothing stored) or
  free after the commit (stored), both correct. Leaving it out keeps the lock order unchanged.
- Validation happens before any change, and the Unit of Work guarantees all-or-nothing.
- **Single server instance only** (owner's decision): in-memory locks don't work across processes.
  On SQLite, `BEGIN IMMEDIATE`, the unique keys and the version columns live in the file and
  would still hold for several processes; the asyncio locks and the idempotency claim set would
  not. Multiple instances stay out of scope.
- **What the asyncio locks still guarantee, and what SQLite enforces (CR 16).** Single process:

  | Mechanism | In memory | With SQLite |
  | --- | --- | --- |
  | Per-account `asyncio.Lock` | **The** guard against lost updates | Not needed for correctness: `BEGIN IMMEDIATE` serializes every unit of work. Kept because `Bank` is shared, and because it queues same-account work in the event loop (FIFO, cheap) instead of in SQLite's busy handler. |
  | Sorted lock order (transfers) | Prevents deadlock | Unchanged. The database lock is always taken **last** (the unit of work is the innermost context manager), so it can't close a cycle. |
  | Per-client lock, lock invariant 1 | Stops a stale upsert from resurrecting a deleted login or an erased name | Kept. The database adds a backstop: `update` of a deleted row finds nothing (`UserNotFoundError`) instead of upserting, and a stale version raises `StaleDataError`. |
  | `_users_lock` (unique usernames) | The only guard | Kept. The **unique index on `username`** is now the real guard. |
  | Idempotency claim set | 409 for a key in flight | Kept, for the immediate 409. The **primary key `(user_id, key)`** guarantees one record per key. |
  | Statement / report consistency | Holds only because in-memory `await`s never suspend | **Serializable**: one `BEGIN IMMEDIATE` transaction, with no other writer while it runs |
  | Lock invariant 2 (no entry for a CLOSED account) | Unchanged | Unchanged |

- **`BEGIN IMMEDIATE`, not row locks (CR 16).** SQLite has no row locks and no `SELECT ... FOR
  UPDATE`; its finest lock is "one writer for the whole file". Python's `sqlite3` driver by
  default starts a transaction only before the first write, so the engine disables that
  (`isolation_level = None`, SQLAlchemy's documented recipe) and emits its own BEGIN from a
  `begin` event. A plain (DEFERRED) `BEGIN` reads first and upgrades at the first write, which
  fails with `SQLITE_BUSY` (in WAL, `SQLITE_BUSY_SNAPSHOT`, which waiting can't fix) when another
  connection wrote meanwhile: two deposits on different accounts would fail at random.
  `BEGIN IMMEDIATE` takes the write lock up front, so a transaction never fails halfway, and a
  waiting one retries until the busy timeout (5 s by default). The cost: every unit of work,
  reads included, runs one at a time; for a single-process app with short transactions that is
  the right trade. The wait happens on aiosqlite's thread, so the event loop keeps serving
  other tasks.
- **Optimistic `version` columns as well.** With `BEGIN IMMEDIATE` a lost update can't happen,
  so the check never fires in normal operation. It keeps working where `BEGIN IMMEDIATE` doesn't
  exist (PostgreSQL at `READ COMMITTED`), and it turns the one remaining way to lose an update
  (someone changing the transaction mode) into a loud `StaleDataError` (a 500) instead of a
  wrong balance. The domain objects carry no version: `Bank` reads and writes in the *same*
  unit of work, and the repository remembers the row (and its version) that was read.
- **Lock invariant 3 (CR 16): while a unit of work is open, never await an `asyncio` lock and
  never open a second unit of work in the same task.** Under `BEGIN IMMEDIATE` a nested unit of
  work waits for a write lock its own outer one holds; it fails with `OperationalError: database
  is locked` after the busy timeout (not a hang). `Bank` keeps the rule: every lock is entered
  before its unit of work, and the existence checks are separate, closed units. A test documents
  the failure mode.

Details (implemented in `bank.py`, CR 06 and CR 07):

- **`deposit` / `withdraw`** take `(account_id, money, *, actor)` and return the
  `Transaction`. `actor` is keyword-only and required: with no default, no route can forget to
  pass the logged-in user (CR 06's `performed_by: UUID` became `actor: User` in CR 11). Both
  share one private helper, `_change_balance`, which receives the `TransactionType` and looks
  the unbound `Account.deposit` / `Account.withdraw` up in `_BALANCE_OPERATIONS` (since CR 12,
  so the domain method and the fingerprint's operation name come from one value).
- **Lock registry.** `self._locks = defaultdict(asyncio.Lock)`, read through `_lock_for(account_id)`.
  A lock is created the first time an account ID is used (no `await` between the lookup and the
  insert, so two tasks can't both create one) and is never removed: removing a lock that a
  waiting task still holds would let two tasks into the "same" critical section.
- **Existence and ownership check before locking (CR 10, CR 11).** HTTP callers can send any
  `UUID`, and a lock for an unknown ID would stay in the registry for good. So
  `_require_accessible(actor, account_id, *, receiver_id=None)` looks the account up and checks
  the actor may operate it (`_require_access`), then checks a transfer's receiver exists, in its
  own short, read-only unit of work *before* any lock is taken (`_change_balance` and
  `transfer`, after the same-account check). A foreign ID is rejected there too, so probing
  other customers' IDs never creates a lock. The registry is then bounded by the number of
  accounts. **Two units of work, not one wrapped around the lock:** with a
  database at snapshot isolation (`REPEATABLE READ`), the snapshot starts at the first read,
  *before* the lock wait, so the locked section would read a stale balance: a lost update. So the
  shape is a short read-only unit, then the lock, then a fresh unit inside it. This check-then-act
  is safe because what it checks either never changes or, when it changes, makes the locked
  section fail anyway. Accounts are never deleted (CR 14 closes, CR 15 anonymises, both keep
  the ID), and an account's `client_id` is `Final`, so its owner never changes. The actor's
  `is_active` *can* become false since CR 14, but only through `close_client`, which closes
  **every account of that login's client in the same commit, under those accounts' locks**: a
  customer operation that passed the check before the close then meets a closed account inside
  the lock (`AccountClosedError`), so no money moves after the close. **Any future deactivation
  that doesn't close the accounts (for example disabling an admin) must re-check the actor
  under the lock.** The lookups inside the locked block stay: they load the copies that get
  changed.
- **The lock encloses the commit.** One `async with (self._lock_for(account_id), self._new_uow() as uow):`.
  Managers are exited in reverse order, so the unit of work commits before the lock is released;
  the other way round, the next waiter could read the balance before this change is committed.
- **Check order:** ID and actor guards, the existence and ownership check
  (`AccountNotFoundError`), then the lock, the
  unit of work, the account lookup, the owner lookup, and the domain checks. So an unknown
  account is reported before invalid money.
- **The owner is loaded for every operation**, so the transaction records the client's current
  name, and `Bank` passes its clock.
- **Locks live in the `Bank`:** use one `Bank` per storage and per event loop (an `asyncio.Lock`
  is tied to the loop it is first contended in). Two `Bank` objects over one storage would not
  share locks.
- **`asyncio.Lock` is not reentrant.** A `Bank` method holding an account's lock must never call
  another lock-taking method for the same account (it would wait for itself forever). The
  transfer calls `Account.transfer_to` directly inside its own locked block, never
  `self.withdraw` / `self.deposit`.
- **Transfers: same account first, then two sorted locks.** `Bank.transfer` checks
  `from_account_id == to_account_id` *before* taking any lock (raising
  `SameAccountTransferError`), because the same non-reentrant lock taken twice would hang. Then
  `first, second = sorted((from_account_id, to_account_id))` and one
  `async with (self._lock_for(first), self._lock_for(second), self._new_uow() as uow):`, so both
  locks enclose the commit. Check order: ID guards, actor guard, same account, sender exists
  and the actor may operate it, receiver exists (any account may receive), locks, unit of work,
  sender lookup, receiver lookup, owner lookups, domain checks (an unknown or foreign sender is
  reported before an unknown receiver, both before invalid money or title).
- **Why sorted order prevents deadlock.** A deadlock needs a cycle: T1 holds A and waits for B
  while T2 holds B and waits for A. When every transfer takes the smaller `UUID` first, a task
  waiting for the larger lock already holds the smaller one, so nobody can hold the larger lock
  while waiting for the smaller: no cycle can form. Any total order works as long as every caller
  uses the same one; `UUID`s are orderable, so `sorted()` is the whole implementation.
- **All four writes in one unit of work.** Both balance updates and both ledger entries are
  staged in one block and applied in one commit, so a failure at any of them stores nothing.
- **The client locks (CR 14).** `self._client_locks`, a second `defaultdict(asyncio.Lock)`
  read through `_client_lock_for(client_id)`, separate from the account locks so the two kinds
  of ID never share a lock and "no account lock left behind" stays checkable. `rename_client`,
  `open_account` and `close_client` each check the client exists (`_require_client_exists`, its
  own read-only unit of work) before taking it, so an unknown ID never creates a lock. One
  lock per client fixes three races at once: a rename writing back `ACTIVE` over a close, an
  account opened during a close, and `close_client`'s own list of accounts, which must not grow
  between reading it and locking every account in it. The account locks can't do that: they
  protect a balance, and a new account has no lock to wait on yet.
- **Why the order "client lock, then account locks" can't deadlock.** Money operations take
  only account locks and never a client lock, so a task waiting for a client lock holds no
  account lock, and no cycle can form. `_users_lock` is only ever taken alone, and the
  idempotency claim never waits. Deactivating a login takes no `_users_lock`: that lock
  protects unique usernames, and a deactivation changes no username; the client's lock already
  serialises the one write to an existing user.
- **`close_client`: a variable number of locks with `AsyncExitStack`.** A client has 0 to n
  accounts, so the locks can't be listed in one `async with (...)`.
  `contextlib.AsyncExitStack.enter_async_context()` enters one manager at a time and registers
  its exit the moment the enter succeeds; leaving the `async with stack` block exits them all
  in reverse order, also when an error or a cancellation interrupts it halfway (only what was
  entered is unwound). Entered: the client lock, the account locks in sorted ID order, the
  unit of work last, so every lock encloses the commit. **Three units of work, on purpose:**
  the existence check (before any lock), the account-ID read (`_account_ids_of`, under the
  client lock, before the account locks), and the write (under every lock). Reading the IDs
  inside the final unit would wait for the account locks *inside* it, and with a database its
  snapshot would predate the wait. The ID list stays valid across units because the client
  lock stops new accounts, accounts are never deleted, and `client_id` is `Final`; the final
  loop reads accounts by the *locked* IDs, so it only ever changes an account whose lock it
  holds.
- **The users lock (CR 11).** `create_client` and `create_admin` both hold `self._users_lock`
  around their unit of work, including the commit, so two concurrent creations of the same
  username can't both pass the uniqueness check. User creation is rare, so serialising it costs
  nothing.
- **The idempotency claim (CR 12).** A keyed money operation *claims* `(actor.id, key)` in
  `self._keys_in_flight`, a plain `set`, after the existence check and before the account
  locks, and releases it after the commit. A second request with a claimed key raises
  `IdempotencyKeyInUseError` (409) at once instead of waiting. The `in` check and the `add` have
  no `await` between them, so two tasks can't both take a claim: the set is a complete try-lock.
  `_claim` is a sync `@contextmanager` whose `finally` releases the claim on success, error and
  cancellation. A claim never waits, so it can't be part of a deadlock, and the account-lock
  order needs no new rule. It must enclose the commit, like the account lock: released earlier,
  a retry on *another* account (another lock) could miss the record and move money twice. The
  set holds only running requests, so it can't grow without bound.
- **Testing the race.** The in-memory repositories never suspend, so concurrent operations
  through them run one after the other and a race test would pass without a lock. The tests inject
  a `YieldingUnitOfWork` that does `await asyncio.sleep(0)` before committing, where a database
  round trip would pause (see [07-testing.md §10](../python-guide/07-testing.md#10-async-tests)).

## Security

- **OAuth2 password flow + JWT** (FastAPI's `OAuth2PasswordBearer`). `POST /api/v1/auth/token`
  returns a short-lived token (about 30 min), signed with PyJWT. Passwords are hashed with Argon2 (pwdlib).
- **Roles:** `ADMIN` manages clients and accounts, sees reports and the audit log, and can operate
  any account. `CUSTOMER` deposits, withdraws, transfers *from* and reads statements of **their own
  accounts only**, and may transfer *to* any open account.
- Another customer's account returns **404, exactly like a non-existent one**, so account IDs can't be probed.
- The first admin and the JWT secret come from environment variables. Secrets are never committed.
- `performed_by` on every transaction is the user from the token.
- **Idempotency:** deposit, withdrawal and transfer **require** an `Idempotency-Key` header. A
  retry with the same key and body returns the first response without moving money again. The
  same key with a different body returns 422. Keys are per user and kept for 24 h.

### Details (implemented, CR 11)

- **Authentication vs authorization.** Authentication ("who are you?") is at the edge:
  `get_current_user` (in `api/dependencies.py`) reads the bearer token, decodes it and loads the
  user. Authorization ("may you do this?") is **split by kind**: *role* checks are FastAPI
  dependencies on the routers (`APIRouter(dependencies=[Depends(require_admin)])` on `/clients`
  and `/admin`, so a route added later can't forget the check); *ownership* checks are in
  `Bank` (`_require_access`), because they need the account, which `Bank` loads anyway, and so
  "not yours" and "not found" are one code path, tested without HTTP.
- **Login** is `POST /api/v1/auth/token` with the OAuth2 password form (`username`,
  `password`). `authenticate` looks the user up, verifies the password with Argon2id (pwdlib)
  in a worker thread (`asyncio.to_thread`: about 33 ms of CPU on purpose), and only then looks
  at `is_active`. An unknown, malformed or look-alike username, a wrong password and an inactive
  user all give the same `401` with `Incorrect username or password`. For an unknown username
  the password is still verified against a **dummy hash** (computed at startup by `warm_up()`),
  so the response time doesn't reveal which usernames exist either.
- **The token** is an HS256 JWT signed with `BANKING_JWT_SECRET_KEY`, with only `sub` (the user
  ID as a string), `iat` and `exp` (default 30 minutes, `BANKING_ACCESS_TOKEN_MINUTES`). All three
  are required on decode, and the algorithm list is pinned to `["HS256"]`, never read from the
  token, which stops `alg: none` and algorithm-confusion tokens. The token holds **no role**:
  the user is loaded on every request, so a deactivation or role change applies at once. The
  response is `{"access_token", "token_type": "bearer", "expires_in": 1800}` with
  `Cache-Control: no-store`.
- **Every 401** is `not_authenticated` with `WWW-Authenticate: Bearer` (one row in
  `PROBLEM_HEADERS`): a missing, malformed, wrongly signed or expired token, an unknown or
  inactive token user, and a failed login. `OAuth2PasswordBearer(auto_error=False)` returns
  `None` for a missing header, so FastAPI's own `HTTPException(401)` never appears. A customer
  on an admin endpoint gets `403 forbidden`.
- **Passwords:** 15 to 128 characters, no composition rules (NIST SP 800-63B-4), checked only at
  the API edge by the `Password` type (a `SecretStr`, masked in `repr`). `POST /clients` takes
  `username` and `password` and hashes the password in a worker thread before calling `Bank`.
- **What a transfer reveals about a receiver.** A customer may transfer to *any* open account. An
  unknown receiver is `404 account_not_found`, a closed one `409 account_closed`, one in another
  currency `422 currency_mismatch`. That is accepted on purpose (real banks do the same): the
  sender must learn why a transfer failed, and only someone who already knows the random
  receiver ID learns it. Sender, statement and account reads never reveal another customer's
  account.
- **Settings** (`api/settings.py`, pydantic-settings) are read in the lifespan, never at import:
  `BANKING_JWT_SECRET_KEY` (required, at least 32 characters), `BANKING_ADMIN_USERNAME`
  (default `admin`; the username rules, checked with `User`'s own `normalize_username`),
  `BANKING_ADMIN_PASSWORD` (required, the password rules),
  `BANKING_ACCESS_TOKEN_MINUTES` (default 30, 1 to 1440), `BANKING_DATABASE_URL` (CR 16;
  optional: unset keeps the data in memory, a `sqlite+aiosqlite:///` file URL keeps it in that
  file; one setting, so there is no contradictory "sqlite without a URL"), from the environment or a git-ignored
  `.env`. A missing or invalid value stops startup with a `ValidationError` whose text hides the
  input (`hide_input_in_errors=True`). How to set them up: [development.md](development.md).
- **Single instance:** unique usernames rely on `Bank`'s users lock, like the account locks.

### Details (implemented, CR 12)

- **Where the check runs: in `Bank`, not a middleware.** `deposit`, `withdraw` and `transfer`
  take `idempotency_key: str | None = None`. The record (`IdempotencyRecord`: user ID, key,
  fingerprint, transaction ID, `expires_at`) is staged in the **same unit of work** as the
  balance updates and ledger entries, so the money and the record are stored together or not at
  all; nothing can fall in a gap between them. A middleware would also run before
  authentication, so it wouldn't know whose key it is. `api/idempotency.py` only declares the
  header (`IdempotencyKeyHeader`): required, 1 to 255 visible ASCII characters (an anchored
  `pattern` plus `max_length`), and a missing or malformed one is `422 validation_error`. The
  three routes pass it to `Bank`. Python callers may leave it out (`None`: not idempotent).
- **Keys are per user** (`(actor.id, key)`) and live **24 hours** from the original transaction's
  timestamp (`IDEMPOTENCY_KEY_TTL`): at exactly `expires_at` a record has expired (`now >=
  expires_at`), measured with `Bank`'s injectable clock. Expiry is lazy: an expired record is
  ignored and overwritten when the key is used again.
- **"The same request"** is compared by a SHA-256 fingerprint of the operation name (a
  `TransactionType`; a transfer is `TRANSFER_OUT`), the account ID(s), the amount *value*
  (`f"{amount:.2f}"`, so `10.5` equals `10.50`), the currency and, for transfers, the stripped
  title: what the domain would store. The parts are a JSON array before hashing, so a title
  containing a separator can't collide with another request, and `ensure_ascii` keeps the
  payload pure ASCII (even a lone surrogate encodes). The record holds only the digest, not
  the title.
- **A retry with the same key and request** (within 24 hours, from the same user) returns the
  original transaction, read back from the ledger by ID (`TransactionRepository.get`), so the
  replayed `201` body is identical and nothing moves. **The same key with a different request**
  raises `IdempotencyKeyReusedError` (`422 idempotency_key_reused`); the operation name is in
  the fingerprint, so a deposit's key can't be reused for a withdrawal.
- **Only successes are remembered.** A failed operation's unit of work is discarded, and its
  record with it; the failure changed nothing, so a retry runs again (and may now succeed).
  Requests rejected before `Bank` (401, 403, validation) are never remembered either.
- **Concurrent duplicates** get `409 idempotency_key_in_use` (the claim, see
  [Concurrency](#concurrency)). A replay still checks access first ("not yours" is "not
  found").
- **Order in `Bank`** for a keyed call: ID and actor guards, same-account check (transfers), the
  key, money-type and title-type guards and the fingerprint, the existence and access check,
  the claim, the account lock(s) and unit of work, the record lookup (replay or reused), then
  the domain checks, the writes plus the record, the commit; locks released, then the claim.

## Closing clients and accounts

- **Close account** (admin): only at balance 0. It becomes `CLOSED` and rejects operations, and its history is kept.
- **Close client (soft)** (admin): each remaining balance is paid out with a `CLOSING_PAYOUT`
  transaction ("paid out externally", no real integration). All accounts close, the login is
  disabled, and the client becomes `CLOSED`. Everything stays readable.
- **Hard close** (admin, only after a soft close): **anonymise**. The name is replaced and the login
  is deleted, but the ledger is kept under the same IDs. It's irreversible and never deletes
  financial records. (An automatic hard close after a retention period is on the later list.)
- Every admin action is recorded in the **audit log** (`AuditEntry`: who, when, action, target,
  details), in the same unit of work as the action itself. The audit log holds **no personal
  data** (only IDs and codes), so a hard close has nothing to erase from it; a `CLIENT_CREATED`
  entry's `user_id` then points at a deleted login, which is intended.

Details (implemented, CR 14):

- **Endpoints:** `POST /api/v1/accounts/{account_id}/close` and
  `POST /api/v1/clients/{client_id}/close`, both admin only, both `200 OK` with the closed
  resource (`AccountOut` / `ClientOut`, status `CLOSED`): nothing is created (not 201), and the
  new status is worth showing (not 204). The payouts are in each account's statement. The
  `/accounts` router is open to customers, so the close route takes `AdminDep` itself; FastAPI
  resolves it before the path parameter, so a customer gets 403, never 422.
- **Errors:** an account with money is `409 account_not_empty`; closing a closed account is the
  existing `409 account_closed` (the same state); a closed client is `409 client_closed`,
  also for a rename or a new account. There is no reopening.
- **A closed client's login** behaves like any inactive user (CR 11): the login form gives the
  usual `Incorrect username or password` (the password is still verified first), and a token
  issued earlier is rejected on its next request, because every request re-reads the user. No
  separate "your account is closed" message: whoever holds the password would learn the
  client's state.
- **Readable:** `GET /clients/{id}`, `GET /accounts/{id}`, the statement and the balances report
  include closed clients and accounts.
- **A keyed retry after the close still replays (CR 12).** A retry with the same
  `Idempotency-Key` of a deposit, withdrawal or transfer that succeeded *before* the close
  returns the original transaction (no money moves): the replay is checked before the domain
  checks, and the request did succeed. Any new operation gets `409 account_closed`.
- **No `Idempotency-Key` on the close endpoints:** a repeated close is simply a 409.

Details (implemented, CR 15):

- **Endpoint:** `POST /api/v1/clients/{client_id}/anonymise`, admin only, `200 OK` with the
  anonymised `ClientOut` (`name: "Anonymised client"`, `status: "ANONYMISED"`). An active client
  is `409 client_not_closed` (a hard close only after a soft close); a second hard close is
  `409 client_anonymised`. No `Idempotency-Key`, like the close endpoints.
- **What is erased:** the client's name (replaced by `"Anonymised client"`), its customer login
  as a whole (username, password hash; deleted, so the username is free again and an old token
  or the old password gets 401), and the `client_name` snapshots on the client's own ledger
  entries (redacted to the placeholder, so statements and `str(transaction)` show it).
- **What is kept:** the client's ID and record (status `ANONYMISED`), every account, and every
  ledger entry with its ID, account, client ID, type, amount, timestamp, `balance_after`,
  `performed_by` (a user ID, now of a deleted login), `transfer_id` and **title**. Titles are
  kept on purpose: a title is the payment reference, shared with the counterparty's entry.
  **Known limit:** a title is free text and may contain a name; title redaction would be a
  later CR. Other clients' entries are untouched: each entry's `client_name` is its own
  account owner's. The audit log (IDs only), idempotency records (IDs and a digest) and the
  lock registries (IDs) hold nothing to erase.
- **Irreversible and audited:** the old name is stored nowhere; a `CLIENT_ANONYMISED` entry
  records the admin and the deleted login's ID. A keyed retry of an operation from before the
  close still replays (CR 12), and returns the redacted ledger entry (over HTTP the JSON is
  unchanged: `TransactionOut` never shows `client_name`).
- **The placeholder is a valid name.** An admin could give an active client the name
  `"Anonymised client"`; `status` is what tells them apart. Reserving the name would be a later
  change.

## HTTP API (FastAPI)

Design rules (full guide: [python-guide/09-fastapi.md](../python-guide/09-fastapi.md)):

- **Thin routes:** each route validates input via a Pydantic schema, makes one `await` call on
  `Bank`, and returns a response schema. No business rules in `api/`.
- **Schemas separate from domain classes.** Domain and service modules never import FastAPI or Pydantic.
- **Dependency injection:** routes get the `Bank` through `Depends(get_bank)`, the settings
  through `get_settings` and the logged-in user through `get_current_user` / `require_admin`
  (CR 11). The `Bank` and the settings are created in the app's `lifespan`.
- **Money in JSON is always a string** (`"100.50"`), never a JSON number, because JavaScript clients
  parse numbers as floats.
- All routes are under **`/api/v1`**.

| Who | Method | Path | Purpose |
| --- | --- | --- | --- |
| anyone | `POST` | `/auth/token` | log in, get a JWT |
| logged in | `GET` | `/me`, `/me/accounts` | my profile and accounts (`[]` for an admin) |
| admin | `POST` / `GET` | `/clients` | create a client (with its login) / list clients |
| admin | `GET` / `PATCH` | `/clients/{id}` | get / rename a client |
| admin | `POST` | `/clients/{id}/accounts` | open an account (currency, initial balance) |
| admin | `POST` | `/clients/{id}/close` | soft close a client |
| admin | `POST` | `/clients/{id}/anonymise` | hard close (after soft close) |
| owner / admin | `GET` | `/accounts/{id}` | account details |
| admin | `POST` | `/accounts/{id}/close` | close an account at balance 0 |
| owner / admin | `POST` | `/accounts/{id}/deposits`, `/accounts/{id}/withdrawals` | money in or out (Idempotency-Key) |
| owner / admin | `POST` | `/transfers` | transfer between same-currency accounts (Idempotency-Key) |
| owner / admin | `GET` | `/accounts/{id}/statement?from=&to=` | statement |
| admin | `GET` | `/admin/balances` | all clients' balances, totals per currency |
| admin | `GET` | `/admin/audit-log` | admin actions, paginated |

### Details (implemented in `api/`, CR 09)

- **Composition root:** the `lifespan` in `main.py` opens the storage and creates one `Bank`
  at startup and stores the `Bank` on `app.state`; `get_bank` reads it from there. Since CR 11 it
  also reads the `Settings`, creates the first admin and warms up the dummy hash. Since CR 16,
  `_open_storage(settings.database_url)` yields the unit-of-work factory: in memory, or a SQLite
  engine (schema created if missing) that is disposed at shutdown. The first admin is
  **ensured**, not created (`_ensure_admin`): missing, it is created (only then is the password
  hashed); present as an admin, it is kept as stored, so `BANKING_ADMIN_PASSWORD` does not
  rotate its password; held by a customer, startup stops with a `RuntimeError` that doesn't
  name the user. Tests build a
  fresh app with `create_app()` and override `get_bank` and `get_settings` with their own.
- **Docs stay at the root:** `/docs` and `/openapi.json` are not under `/api/v1`; every API route is.
- **Request schemas forbid unknown fields** (`extra="forbid"`), so a misspelled field is a 422
  instead of being silently ignored.
- **The schema checks the shape, the domain checks the rules.** A request amount is a JSON
  string matching `^-?[0-9]+(\.[0-9]+)?$` (ASCII digits only); a JSON number or malformed text
  is a `validation_error`. Decimal places, sign and maximum are checked by `Money` / `Account`
  and come back as `invalid_amount` with the domain's message. Client names are validated only
  by `Client` (Pydantic's length limits count before stripping, so they would disagree).
- **Money in responses** is `MoneyOut`, `{"amount": "100.50", "currency": "USD"}`, always with
  two decimals (`"100"` is sent as `"100.00"`).
- `GET /clients` returns a bare JSON array in creation order, without pagination.

### Details (implemented in `api/`, CR 10)

- **Money routes** (`POST /accounts/{id}/deposits`, `/withdrawals`, `POST /transfers`) take
  `{"amount": "10.00", "currency": "USD"}` (`MoneyIn`; a transfer's `TransferCreate` adds
  `from_account_id`, `to_account_id` and an optional `title`) and answer `201` with a
  `TransactionOut`: the entry the request wrote on the account acted on. For a transfer that is
  the sender's `TRANSFER_OUT`, whose `transfer_id` is also on the receiver's `TRANSFER_IN`.
  There is no `Location` header (no `GET /transactions/{id}`). Every operation is performed by
  the logged-in user (CR 11).
- **`TransactionOut`** has `id`, `account_id`, `type`, `amount`, `balance_after`, `timestamp`
  (UTC, written with a trailing `Z`), `transfer_id` and `title` (both always present, `null`
  when unset). Left out on purpose: `client_name` (personal data, CR 15), `client_id` (on the
  account) and `performed_by` (user IDs, CR 11). Adding a field later is safe;
  removing one breaks clients.
- **Statement query:** `GET /accounts/{id}/statement?from=&to=` reads the `StatementQuery`
  model (`Annotated[StatementQuery, Query()]`). Both bounds are optional, timezone-aware ISO
  8601 datetimes (`UtcBound`: `AwareDatetime`, then converted to UTC), half-open `[from, to)`.
  `from` after `to` is rejected by a model validator, and unknown parameters by
  `extra="forbid"`; the Python field names `start` / `end` are unknown parameters too, so each
  parameter has exactly one spelling. `from == to` is an empty period.
- **Statement response** (`StatementOut`): `account`, `start`, `end` (UTC or `null`),
  `opening_balance`, `transactions` (oldest first), `total_in`, `total_out`, `closing_balance`.
  The period fields are `start` / `end`, like the domain: `from` is a Python keyword, so a
  response field of that name would need an alias.
- **Balances report** (`GET /admin/balances`, admins only since CR 11): `{"clients": [{"client":
  ClientOut, "accounts": [AccountOut, ...]}, ...], "totals": {"USD": MoneyOut, ...}}`. Clients
  in creation order, accounts in opening order, totals keyed by currency in `Currency` order;
  an empty bank gives `{"clients": [], "totals": {}}`.
- **HTTP check order:** a body that isn't JSON (`validation_error`), then (CR 11) the token
  (`401`) and the role (`403`), then FastAPI's validation (`validation_error`), then the route's
  `Money.parse`, then `Bank`'s own order. So a customer posting an invalid body to an admin
  endpoint gets a 403, never the schema's 422. So `"10.001"` sent to an unknown account is
  `422 invalid_amount`, while `"-5.00"` (which parses) sent to an unknown account is
  `404 account_not_found`. A transfer to the same unknown account twice is
  `422 same_account_transfer`.

### Details (implemented in `api/`, CR 13)

- **Audit log** (`GET /admin/audit-log?limit=&offset=`, admins only): reads the
  `AuditLogQuery` model (`extra="forbid"`; `limit` 1 to 100, default 50; `offset` at least 0,
  default 0). A bad value or an unknown parameter is `422 validation_error`, after the role
  check (a customer gets 403 first). The limits are constants in `banking/audit.py`, used by
  both the schema and `Bank`.
- **Response** (`AuditLogPageOut`): an envelope `{"items": [AuditEntryOut, ...], "total": 3,
  "limit": 50, "offset": 0}`, not a bare array (CR 09 Q9): `total` tells a client when to stop
  paging, and fields can be added later without a breaking change. An offset past the end
  gives `items: []` and the real `total`. `AuditEntryOut` has `id`, `timestamp` (UTC, trailing
  `Z`), `performed_by` (shown: the endpoint is admin-only), `action`, `target_id` and
  `details` (a `{string: string}` object).
- **Who acted:** `POST /clients`, `PATCH /clients/{id}` and `POST /clients/{id}/accounts` pass
  `performed_by=admin.id` from `AdminDep`.

### Errors

Every error, including FastAPI's own, is an **RFC 9457 problem response**
(`application/problem+json`) with `type`, `title`, `status`, `detail` and our stable **`code`**. The
`code` says *why*: a mistyped URL gives `404 route_not_found`, while our own 404 gives
`account_not_found`. A plain-language page, [api-errors.md](api-errors.md), lists each HTTP
status's standard meaning next to what each of our codes means. Mapping happens centrally in `api/errors.py`:

- **`type`** is the relative URI reference `/problems/<code>` (one constant,
  `PROBLEM_TYPE_PREFIX`). It identifies the code's section in `api-errors.md`; it is not a link
  to fetch. Switching to an absolute URL later is a one-line change.
- **`errors`** appears only on `validation_error`: a list of `{loc, msg, type}` from Pydantic,
  never the input the caller sent.
- **Routes never raise `HTTPException`;** they raise a domain error. A route's
  `HTTPException(404)` would be reported as `route_not_found`.
- The tables are data and tests check them: every `BankingError` subclass has a code, and every
  code has exactly one status source (our table, or the framework's status).

| Status | Used for | Example codes |
| --- | --- | --- |
| 401 | missing, invalid or expired token; bad login | `not_authenticated` |
| 403 | customer calling an admin endpoint | `forbidden` |
| 404 | not found, **or not yours** | `client_not_found`, `account_not_found`, `route_not_found`, `transaction_not_found` (no endpoint today) |
| 405 | wrong HTTP method for an existing path | `method_not_allowed` |
| 409 | conflicts with current state | `insufficient_funds`, `account_closed`, `username_taken`, `idempotency_key_in_use`, `account_not_empty`, `client_closed`, `client_not_closed`, `client_anonymised` |
| 422 | invalid input | `invalid_amount`, `currency_mismatch`, `invalid_client_name`, `invalid_username`, `same_account_transfer`, `invalid_transfer_title`, `idempotency_key_reused`, `validation_error` (request validation) |
| 500 | unexpected bug (details only in the server log) | `internal_error` |
| other | any other framework HTTP error, keeping its status | `http_error` |

### Exceptions

All errors derive from one base class so callers can catch "any banking error" at once. Each CR
adds the ones it needs. The planned set:

```
BankingError
├── InvalidAmountError         # zero/negative, >2 decimals, above the maximum, negative opening balance
├── CurrencyMismatchError      # mixing currencies
├── InvalidClientNameError     # empty or too long name
├── InvalidTransferTitleError  # empty or too long transfer title
├── InsufficientFundsError     # withdrawal/transfer larger than balance
├── ClientNotFoundError / AccountNotFoundError
├── AccountClosedError         # operation on a closed account
├── SameAccountTransferError   # transfer from an account to itself
├── InvalidUsernameError       # username breaks the rules (CR 11)
├── UsernameTakenError         # username already used, case-insensitively (CR 11)
├── UserNotFoundError          # unknown user ID or username (CR 11)
├── AuthenticationError        # who you are can't be established: 401 (CR 11, raised in api/)
├── PermissionDeniedError      # role too low: 403 (CR 11, raised in api/; not the OSError
│                              #   builtin PermissionError)
├── IdempotencyKeyReusedError  # key already used for a different request: 422 (CR 12)
├── IdempotencyKeyInUseError   # a request with the key is still running: 409 (CR 12)
├── TransactionNotFoundError   # unknown ledger entry ID: 404, no endpoint today (CR 12)
├── AccountNotEmptyError       # closing an account that still holds money: 409 (CR 14)
├── ClientClosedError          # closing, renaming or opening an account for a closed client:
│                              #   409 (CR 14; a closed account reuses AccountClosedError)
├── ClientNotClosedError       # anonymising a client that is still active: 409 (CR 15)
└── ClientAnonymisedError      # anonymising a client a second time: 409 (CR 15)
```

## Roadmap

**Version 1.0.0** is defined as these 15 change requests in the [inbox](inbox/README.md), in dependency order: 01 Money and
currencies, 02 Client, 03 Accounts and transactions, 04 Repositories and Unit of Work, 05 Bank:
clients and accounts, 06 Deposits and withdrawals, 07 Transfers, 08 Statements and reports,
09 API foundation, 10 API: money and statements, 11 Authentication and roles, 12 Idempotency
keys, 13 Admin audit log, 14 Closing accounts and clients, 15 Hard close. CR 16 SQLite persistence was dropped on
2026-12-13 and revived on 2026-12-14 as a **post-1.0.0** CR (the owner may decide otherwise; record in
[features/016-sqlite-persistence](features/016-sqlite-persistence/notes.md)).

**Later list (no CR yet):** Alembic migrations (with the first schema change), transfer reversal by an admin (a new pair of entries, never edits),
automatic hard close after a retention period, multiple server instances. A UI (static frontend or
a separate Django project) is also out of scope for now.

## Key design decisions

| Decision | Reason |
| --- | --- |
| `decimal.Decimal` in a `Money` value object | `float` cannot represent values like 0.1 exactly; pairing amount and currency makes mixing currencies impossible by accident. |
| Reject >2 decimals instead of rounding | Silent rounding is a silent failure. |
| Accounts per currency, several per client | The owner wants USD, EUR and PLN accounts, like a real bank. |
| UUIDs created with the object | No shared counter or global state; unique without coordination. |
| Opening balance recorded as a deposit | Keeps the invariant: balance == sum of the ledger. |
| Separate append-only ledger | Auditing; statements filter by date; transfers write to one place. |
| Double-entry transfers with `transfer_id` | Each account's history stays complete on its own. |
| Statement totals and closing balance as derived properties | An inconsistent statement can't be built; the invariant test compares two calculations. |
| Opening balance summed from the ledger before `start` | Uses the tested invariant "balance == sum of the ledger"; the half-open range counts each entry once. |
| Unit of Work | Atomic (all-or-nothing) transfers; on SQLite it is one database transaction (CR 16). |
| UoW factory; repositories reached through the UoW | One staging area per operation (concurrency-safe); every write goes through a UoW; on SQLite one `AsyncSession` per unit of work (CR 16). |
| Copies + per-UoW staging area | Uncommitted changes can't leak through shared objects or shared storage; read-your-writes inside a block. |
| Balance as a read-only property | Every balance change goes through validated methods and creates a transaction. |
| Custom exceptions, all in `exceptions.py` | Callers can react to specific errors; the hierarchy reads as one unit. |
| "One class per file" read as "modular" | One main class per module; small related classes (exceptions, enums, schemas) grouped. |
| Sync domain, async repository + service | Teaches async where it belongs (I/O boundaries) without making pure logic noisy. |
| `asyncio.Lock` per account, sorted for transfers | Prevents lost updates and deadlocks; single server instance only. |
| Injectable clock | Deterministic tests without patching `datetime`. |
| OAuth2 password flow + JWT, ADMIN/CUSTOMER | Standard FastAPI security; teaches authentication vs authorisation. |
| "Not yours" == "not found" (404) | Doesn't reveal which account IDs exist. |
| Role checks as router dependencies, ownership checks in `Bank` (CR 11) | A role belongs to the endpoint, and a router-level dependency guards routes added later; ownership needs the account, and one `_require_access` keeps "not yours" and "not found" one code path, checked before any lock. |
| `actor: User` instead of `performed_by: UUID` on the account methods (CR 11) | One argument both authorizes and records, so a route can't check one user and record another. |
| `PasswordHash` as a `NewType` (CR 11) | Free at runtime, but mypy rejects a plain password where a hash is expected; the domain never sees a password. |
| Argon2 hashing in a worker thread (CR 11) | Hashing is slow on purpose; `asyncio.to_thread` keeps the event loop serving other requests. |
| Token holds only the user ID; user re-read per request (CR 11) | Deactivation and role changes apply at once, without the revocation list the CR puts out of scope. |
| RFC 9457 problem details with a `code` | Industry standard, consistent errors; the `code` explains why. |
| Money as JSON strings | Avoids float rounding in clients. |
| Required Idempotency-Key on money POSTs | Retries never move money twice. |
| Idempotency checked in `Bank`, record in the operation's unit of work (CR 12) | The record and the money are stored together or not at all; a middleware or a separate store would leave a gap, and wouldn't know the user. |
| A claim set returns 409 for a key still in flight (CR 12) | Follows the IETF draft and Stripe; nothing waits, so no lock registry grows and no deadlock is possible. |
| Only successful operations remembered (CR 12) | A failure changed nothing, so re-running it is safe; storing errors would need a write outside the discarded unit of work. |
| Record holds the transaction ID and a digest, not the response (CR 12) | No personal data in a store that is never purged; the ledger stays the one source of truth, and a replay is byte-identical. |
| Soft close; hard close anonymises | Financial records are never deleted; personal data can be. |
| A hard close redacts the ledger's name snapshots (CR 15) | The name is personal data and the snapshot only a display copy; one narrow `redact_client_name` keeps every financial field and the order, so the ledger is "append-only, with one exception" while the audit log stays strictly append-only. |
| Tombstones for deleting a login (CR 15) | `ChainMap` can't delete a committed entry; a set of deleted IDs that reads skip and `apply()` processes after the update keeps deletes staged, read-your-writes and all-or-nothing. A `None` sentinel would widen the users dict's type for every reader. |
| Transfer titles kept by a hard close (CR 15) | A title is the payment reference, on both halves of a transfer; erasing it would change the other client's statement. Known limit: free text may hold a name. |
| Close rules in the domain, orchestration in `Bank` (CR 14) | "Only an empty account closes" and "closed twice is an error" are facts about one object (`Account.close`, `Client.close`); paying out, closing every account and disabling the login atomically spans four records, so `Bank.close_client` does it in one unit of work. |
| A `CLOSING_PAYOUT` titled "Paid out externally", not a `WITHDRAWAL` (CR 14) | The ledger says *why* money left; the title shows it in statements and the API with no schema change. |
| A per-client lock, taken before any account lock (CR 14) | Serialises rename, open account and close for one client; one global order (client, then sorted accounts) keeps it deadlock-free. |
| `AsyncExitStack` for `close_client`'s locks (CR 14) | A variable number of locks, unwound exactly in reverse, also on errors and cancellation. |
| `status` / `is_active` as read-only properties (CR 14) | Changed only by domain verbs (`close()`, `deactivate()`); turning the attributes into properties changed no reader. |
| A fixed 401 detail for an escaped `UserNotFoundError` (CR 14) | A 401 never carries an internal user ID. |
| Admin audit log | Records who did which admin action. |
| Audit entry staged in the action's own unit of work (CR 13) | The action and its entry are stored together or not at all; logging in a second block, a decorator or a middleware would leave a gap. |
| No personal data in audit `details` (CR 13) | The log stays strictly append-only, and a hard close has nothing to erase from it; it still says who did what, to which ID, and when. |
| `performed_by: UUID` on the admin methods (CR 13) | `Bank` authorizes nothing with it (the router does), so it records only the ID, as `open_account` already did. |
| Paginated envelope with `total` for the audit log (CR 13) | A bare array can't grow without a breaking change; `total` tells a client when to stop. |
| SQLAlchemy async ORM with separate `*Row` classes (CR 16) | The domain stays free of the database and keeps its copy semantics; every Python-to-storage conversion has one home. |
| `BEGIN IMMEDIATE` plus optimistic `version` columns (CR 16) | SQLite has no row locks; taking the write lock up front means no transaction fails halfway, and the versions are the portable, loud check. |
| Money as exact text, times as naive UTC text (CR 16) | SQLite has no decimal or zoned time type; text keeps every digit and the exponent, and fixed-width UTC text sorts as time. |
| `create_all` plus a `user_version` guard, Alembic later (CR 16) | One schema version, nothing to migrate yet; the guard turns a mismatch into a clear startup error. |
| One `BANKING_DATABASE_URL`, in memory by default (CR 16) | Tests, CI and `fastapi dev` behave as before; one optional setting can't contradict itself. |
| The first admin is ensured, not created (CR 16) | Stored data survives a restart, so the admin does too; the password setting never silently rotates it. |
| FastAPI as a thin layer; schemas separate from domain | The API can change without touching business rules, and rules are tested without HTTP. |
| Every class has `__repr__` and `__str__` | `__repr__` helps debugging, `__str__` gives user-friendly output (required by the spec). |

---

<sub>[Project docs index](README.md) · [Back to README](../../README.md)</sub>
