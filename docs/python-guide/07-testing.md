# 7. Testing with pytest

This page is both a learning guide and the **testing standard for this repository**.
Development agents must follow the **DO** / **DON'T** rules. It builds on
[page 4](04-dev-tools.md) (what pytest is) and [page 6](06-pythonic-practices.md) (general style).

> **Rule zero:** every behaviour change comes with a test, and every acceptance criterion in
> [requirements.md](../project/requirements.md) has at least one test that proves it.

---

## 1. Layout and naming

```
tests/
├── conftest.py          # shared fixtures (client, account, new_uow, backend_uow), found by pytest
├── helpers.py           # shared plain helpers: usd(), FIXED_TIME, fixed_clock(), sqlite_url()
├── test_client.py       # tests for src/banking/client.py
├── test_transaction.py  # tests for src/banking/transaction.py
├── shared/              # contract tests: run against every storage backend (section 6)
│   ├── test_shared_client_repository.py      # the ClientRepository Protocol's promises
│   └── test_shared_unit_of_work.py           # the UnitOfWork Protocol's promises
├── in_memory/           # mirrors src/banking/in_memory/: in-memory internals only
│   ├── test_in_memory_client_repository.py   # tests for in_memory/client_repository.py
│   └── test_in_memory_unit_of_work.py        # tests for in_memory/unit_of_work.py
└── sqlite/              # mirrors src/banking/sqlite/: SQLite-only behaviour
    ├── test_sqlite_types.py                  # tests for sqlite/types.py
    └── test_sqlite_concurrency.py            # BEGIN IMMEDIATE, versions, lock waits
```

**DO** create one test file per module: `src/banking/<name>.py` → `tests/test_<name>.py`, and
mirror subpackages as folders.
**DO** keep test file basenames unique across `tests/`. Without `__init__.py`, pytest and mypy
treat every test file as a top-level module named after its file, so two `test_unit_of_work.py`
files clash ("import file mismatch", "Duplicate module named"). **Tie-breaker:** prefix with the
subpackage, as in `tests/in_memory/test_in_memory_unit_of_work.py` for
`src/banking/in_memory/unit_of_work.py` (`src/banking/unit_of_work.py` may get its own
`tests/test_unit_of_work.py` one day).
**DO** name tests after the behaviour, so a failure reads like a bug report:
`test_<action>_<condition>_<expected_result>`.

```python
# DON'T
def test_withdraw(): ...
def test1(): ...
def testWithdrawWorks(): ...

# DO
def test_withdraw_more_than_balance_raises_insufficient_funds() -> None: ...
def test_withdraw_valid_amount_reduces_balance() -> None: ...
```

**DON'T** add `__init__.py` to `tests/`. With the src layout and an installed package it's not
needed, and leaving it out keeps tests from accidentally importing local files.

`from helpers import usd` works because pytest's default ("prepend") import mode puts `tests/` on
`sys.path` when it loads `tests/conftest.py`, and mypy finds `helpers.py` next to the files it
checks. If the project ever switches to `--import-mode=importlib` (which pytest recommends for
new projects), add `pythonpath = ["tests"]` to `[tool.pytest.ini_options]` (see
[pytest import modes](https://docs.pytest.org/en/stable/explanation/pythonpath.html)).

---

## 2. Coming from JUnit

| JUnit habit | pytest idiom |
| --- | --- |
| `class ClientTest { @Test void ... }` | Plain module-level `def test_...()` functions |
| `assertEquals(a, b)`, `assertTrue(x)` | `assert a == b`, `assert x` (pytest shows a detailed diff) |
| `@BeforeEach setUp()` | `@pytest.fixture` |
| `@BeforeAll` | `@pytest.fixture(scope="module")` (use sparingly) |
| `assertThrows(X.class, () -> ...)` | `with pytest.raises(X):` |
| `@ParameterizedTest` + `@ValueSource` | `@pytest.mark.parametrize` |
| `@Disabled` | `@pytest.mark.skip(reason="...")` |
| Mockito everywhere | Real objects; mock only external boundaries (section 7) |

**DON'T** use `unittest.TestCase` or `self.assertEqual` in this repo.
**DO** use a test class only to group many tests that share a topic, never for setup:
fixtures do setup.

---

## 3. Structure each test as Arrange, Act, Assert

```python
def test_deposit_increases_balance() -> None:
    # Arrange
    client = Client("Ann Smith")
    account = Account(client.id, Currency.USD)

    # Act
    account.deposit(
        Money(Decimal("50.00"), Currency.USD), client=client, performed_by=TEST_USER_ID
    )

    # Assert
    assert account.balance == Money(Decimal("50.00"), Currency.USD)
```

**DO** keep one behaviour per test. Several `assert` lines are fine if they check the same
outcome (e.g. a transaction's type *and* amount).
**DON'T** put `if`, `for` or `try` in a test. Logic in tests hides bugs; use `parametrize`.
**DON'T** make tests depend on each other or on execution order. Each test builds its own state.
**DO** keep comments optional: blank lines between the three parts are often enough.

---

## 4. Fixtures

A fixture is a function that provides a ready-made object. pytest injects it by matching the
**parameter name**.

```python
# tests/conftest.py  (fixtures used by several test files)
import pytest

from banking import Account, Client, Currency
from helpers import TEST_USER_ID, fixed_clock, usd

@pytest.fixture
def client() -> Client:
    return Client("Ann Smith")

@pytest.fixture
def account(client: Client) -> Account:
    """An open USD account of ``client`` holding 100.00 USD (not stored anywhere yet)."""
    account, _ = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    return account

# tests/test_account.py
def test_deposit_increases_balance(account: Account, client: Client) -> None:
    account.deposit(usd("50.25"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    assert account.balance == usd("150.25")
```

`Account.open` returns the account and its opening transaction as a tuple; the fixture unpacks
it and names the unused part `_`, which reads better than indexing with `[0]`. `TEST_USER_ID`
(in `tests/helpers.py`) is *some* user's ID, for domain tests that record `performed_by` but
need no `User`.

The `account` fixture asks for the `client` fixture by naming it as a parameter, and the test gets
the **same** `client` object, so it can pass the account's owner to `deposit`.

`usd("100.00")` builds `Money(Decimal("100.00"), Currency.USD)`. It lives in
[`tests/helpers.py`](../../tests/helpers.py) with `FIXED_TIME` and `fixed_clock` (section 7) and
is imported as `from helpers import usd`. It is a plain function, not a fixture, because it is
also called inside `@pytest.mark.parametrize` lists, where fixtures aren't available, and pytest
discourages importing `conftest.py`. Rule of thumb: **fixtures in `conftest.py`, plain helpers
in `helpers.py`**.

```python
# tests/conftest.py
@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:
    """A Bank over the test's ``storage``, with a fixed clock."""
    return Bank(new_uow=new_uow, clock=fixed_clock)

# tests/test_bank.py  (async service: async test, see section 10)
async def test_get_client_returns_created_client(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")  # helpers.py: the client plus a test login

    loaded = await bank.get_client(client.id)

    assert loaded.id == client.id
    assert loaded.name == "Ann Smith"
```

Repositories hand out **copies** (CR 04), and `Client` keeps identity equality, so a loaded client
is never `is` (or `==`) the one you created. Compare the `id` and the fields that matter.

**DO** put fixtures used by several files in `tests/conftest.py`; fixtures for one file stay in
that file.
**DO** keep fixtures small and obvious. A reader should know the starting state without
opening five files.
**DO** use the default function scope (fresh object per test). Wider scopes share state
between tests.
**DO** use `yield` in a fixture when cleanup is needed (code after `yield` is the teardown).
**DON'T** hide the thing under test inside a fixture when building it inline is clearer.

---

## 5. Testing errors with `pytest.raises`

The requirements demand clear errors, so error paths need as many tests as happy paths.

```python
def test_withdraw_more_than_balance_raises_insufficient_funds(
    account: Account, client: Client
) -> None:
    with pytest.raises(
        InsufficientFundsError,
        match=re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD"),
    ):
        account.withdraw(usd("100.01"), client=client, performed_by=TEST_USER_ID)

def test_failed_withdrawal_leaves_balance_unchanged(account: Account, client: Client) -> None:
    with pytest.raises(InsufficientFundsError):
        account.withdraw(usd("500.00"), client=client, performed_by=TEST_USER_ID)

    assert account.balance == usd("100.00")
```

`match=` is a regular expression, so `.` matches any character: wrap literal text in
`re.escape(...)`. The "no side effects" check reads only the balance, because an `Account` keeps
no history (the ledger does, from CR 04); the returned transaction is never created when the
operation fails.

**DO** raise the most specific exception type; `pytest.raises(Exception)` passes on any bug.
**DO** use `match=` (a regex) to check the message when the message matters to users.
**DO** check that a failed operation left **no side effects** (balance, stored records).
**DO** put only the failing call inside the `with` block. ruff's `PT012` rule enforces it.

When the code that raises needs an open `async with` block, keep the block outside
`pytest.raises`. When the exception must escape the **whole** block (a rollback test), name the
block as a local coroutine and await that single call:

```python
# One call that raises: open the block outside, keep pytest.raises to one statement.
async with new_uow() as uow:
    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await uow.clients.get(unknown_id)

# The block itself is the subject (tests/in_memory/test_in_memory_unit_of_work.py).
async def transfer_then_crash() -> None:
    async with new_uow() as uow:
        ...                                  # load both accounts, update both, append both
        raise SimulatedCrashError

with pytest.raises(SimulatedCrashError):
    await transfer_then_crash()
```

---

## 6. Parametrize instead of copy-paste

```python
@pytest.mark.parametrize(
    "amount", ["0", "-0.01", "-100"], ids=["zero", "tiny-negative", "large-negative"]
)
def test_deposit_non_positive_amount_raises_invalid_amount(
    account: Account, client: Client, amount: str
) -> None:
    with pytest.raises(InvalidAmountError, match=re.escape("must be positive")):
        account.deposit(usd(amount), client=client, performed_by=TEST_USER_ID)
```

You can also parametrize over **functions**. `tests/test_account.py` runs each validation test
for both operations by passing the unbound methods: `Account.deposit(account, money, ...)` is the
same call as `account.deposit(money, ...)`.

```python
@pytest.mark.parametrize(
    "operation", [Account.deposit, Account.withdraw], ids=["deposit", "withdraw"]
)
def test_operation_on_closed_account_raises_account_closed(
    client: Client, operation: Callable[..., Transaction]
) -> None:
    closed = Account(client.id, Currency.USD)
    closed.close()  # only an empty account can be closed

    with pytest.raises(AccountClosedError):
        operation(closed, usd("10.00"), client=client, performed_by=TEST_USER_ID)
```

**Parametrize the arrangement, not a flag.** Some tests need the same check for an active and
an inactive user. A parameter `active: bool` would need `if not active: user.deactivate()`, and
no `if` belongs in a test. Pass the arranging *function* instead: `keep_active` (in
`tests/helpers.py`, it does nothing) or the unbound `User.deactivate`, which is a plain function
of its instance, so both fit `Callable[[User], None]` (`test_can_operate` in
[`tests/test_user.py`](../../tests/test_user.py)):

```python
@pytest.mark.parametrize(
    ("role", "owns_account", "arrange", "expected"),
    [(Role.ADMIN, False, keep_active, True), ..., (Role.CUSTOMER, True, User.deactivate, False)],
)
def test_can_operate(..., arrange: Callable[[User], None], expected: bool) -> None:
    user = User(...)
    arrange(user)
    assert user.can_operate(account) is expected
```

**DO** parametrize when several inputs should produce the same kind of outcome.
**DO** give readable `ids` so failures say which case broke.
**DON'T** parametrize unrelated scenarios into one test just to save lines.

### Contract tests: one test, several implementations

The storage Protocols have two implementations since CR 16, in memory and SQLite, and both must
keep the same promises. In JUnit you would write an abstract test class and one subclass per
implementation. In pytest you **parametrize a fixture** instead: `params=` runs every test that
uses it once per value, and `request.param` says which one this run is. From
[`tests/conftest.py`](../../tests/conftest.py):

```python
@pytest.fixture(params=["memory", "sqlite"])
async def backend_uow(
    request: pytest.FixtureRequest, tmp_path: Path
) -> AsyncIterator[UnitOfWorkFactory]:
    if request.param == "memory":
        storage = InMemoryStorage()
        yield lambda: InMemoryUnitOfWork(storage)
    else:
        engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"))
        await create_schema(engine)
        sessions = session_maker(engine)
        yield lambda: SqliteUnitOfWork(sessions)
        await engine.dispose()  # teardown: runs after the test, pass or fail
```

- **Test IDs name the backend.** A string param becomes part of the test ID:
  `test_get_unknown_client_raises_client_not_found[sqlite]`. Use `ids=` when the params are
  objects with unreadable reprs.
- **An async fixture with `yield` has async teardown.** The code after `yield` runs after the
  test, like a `finally`; with pytest-asyncio in auto mode an `async def` fixture needs no marker.
- **One folder per role.** `tests/shared/` holds the contract tests (they use only the
  Protocol, through `backend_uow`); `tests/in_memory/` and `tests/sqlite/` test what only one
  implementation has (a `__repr__`, tombstones, `BEGIN IMMEDIATE`, a schema version).
- **No mocks: a real database.** Each SQLite run gets a fresh file under `tmp_path`, so tests
  never share data and never write into the repository. A file costs a few milliseconds.

---

## 7. Mocks and test doubles

**DON'T** mock the domain objects under test (`Client`, `Bank`, `Transaction`). They're cheap,
fast and deterministic; use the real ones.
**DO** fake only things that are slow, external or non-deterministic: files, network, the clock.
**DO** use a small hand-written fake to force a failure the real code can't produce on demand (a
storage error halfway through an operation). Inject it the way production code is wired:
`Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage))` in
[`tests/test_bank.py`](../../tests/test_bank.py). Fail each write in turn, so the test catches a
non-atomic implementation whichever write it does first.

A transfer makes four writes (two balance updates, two ledger entries), so "fail each write"
becomes "fail write N of the whole operation", for N = 1 to 4. `WriteCounter` and
`CountingUnitOfWork` in [`tests/test_bank.py`](../../tests/test_bank.py) do that: the test
creates one counter and the factory shares it with every unit of work it makes
(`Bank(new_uow=lambda: CountingUnitOfWork(storage, writes=writes))`), and
`test_transfer_stores_nothing_when_any_write_fails` is parametrized over `fail_at`. Because the
count spans units of work, a `Bank` that (wrongly) split the transfer into two units of work
fails at writes 3 and 4 for the right reason: the sender's half is already stored. A counter per
unit of work would never reach write 3, the transfer would succeed, and pytest would report only
`DID NOT RAISE`, which points at the fake instead of the missing atomicity.

Time is the one you'll hit here, since transactions record a timestamp. The best fix is to
**pass the clock in**. `Account.deposit` and `Account.withdraw` take a
keyword-only `clock: Clock = utc_now` parameter, where `Clock` is `Callable[[], datetime]`: any
function with no arguments that returns a `datetime`. Production code uses the default (or, from
CR 05, the `Bank`'s clock); tests pass a function that always returns the same time:

```python
# tests/helpers.py
FIXED_TIME: Final = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)

def fixed_clock() -> datetime:
    return FIXED_TIME

# tests/test_account.py
def test_deposit_returns_deposit_transaction(account: Account, client: Client) -> None:
    tx = account.deposit(
        usd("50.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )

    assert tx.timestamp == FIXED_TIME
```

A one-off clock can be a lambda: `clock=lambda: FIXED_TIME`. No mocking library and no patching
of `datetime` are involved; in Java you would implement `java.time.Clock`, here a function is
enough.

**A clock that moves.** Date-range tests (CR 08's statements) need each operation at a different
time. `stepping_clock` in [`tests/test_bank.py`](../../tests/test_bank.py) is a fixture that
returns a **closure**: a function that keeps a counter alive between calls, so call *n* returns
`FIXED_TIME + n days`:

```python
@pytest.fixture
def stepping_clock() -> Clock:
    days = itertools.count()  # 0, 1, 2, ... (one counter per test: fixtures are per test)
    return lambda: FIXED_TIME + timedelta(days=next(days))
```

`dated_bank` is a `Bank` with that clock, so in the `dated_account` fixture the first deposit
is on day 0, the next deposit on day 1, and so on. Every successful `Bank` call that records
something calls the clock: money operations for their ledger entries, and since CR 13 the admin
actions for their audit entries. So `dated_account` creates the client and opens the account
through the fixed-clock `bank` (the same storage), and only the money operations use
`dated_bank`. A change that adds a clock call shifts the dates, and the tests fail loudly: that
is exactly how CR 13 found this. Put a bound **exactly** on an entry's time (`start=day(1)`) to test the
half-open range's edge: that entry is in the period and must not also count in the opening balance.

When a test uses the **default** clock, don't compare with the current time:

```python
# DON'T: flaky, depends on when the test runs
assert tx.timestamp == datetime.now(UTC)

# DO: check the property you actually care about
before = datetime.now(UTC)
tx = account.deposit(usd("1.00"), client=client, performed_by=TEST_USER_ID)
after = datetime.now(UTC)
assert before <= tx.timestamp <= after
assert tx.timestamp.tzinfo is UTC
```

When patching is truly unavoidable, use pytest's built-in `monkeypatch` fixture rather than
`unittest.mock.patch` decorators. This repo uses it only where the thing under test *is* the
environment: `monkeypatch.setenv` / `delenv` for the `BANKING_*` settings, and
`monkeypatch.chdir` (section 10). `monkeypatch.setattr` can also turn a real function into a
**call-counting spy**: `test_lifespan_restart_does_not_hash_the_admin_password` in
[`tests/api/test_api_main.py`](../../tests/api/test_api_main.py) replaces
`banking.api.main.hash_password` with a wrapper that records each call and then calls the real
function, and asserts the list is empty after a restart. Patch the name **where it is looked
up**: `main.py` did `from banking.api.security import hash_password`, so patching
`banking.api.security.hash_password` would leave `main`'s own reference untouched.

For files, use the built-in `tmp_path` fixture, which gives each test a fresh temporary folder.

---

## 8. What to test (and what not)

**DO** test:
- Every acceptance criterion in the requirements.
- Public behaviour: what callers can observe (return values, balance, raised errors,
  recorded transactions).
- Boundaries: zero, negative, exactly the balance, one cent over the balance.
- `__str__` / `__repr__` output where the format matters to users.

**Testing a cached function without patching.** `functools.cache` gives the function a
`cache_info()` (hits, misses, current size) and a `cache_clear()`. The security tests use them
to prove that a login with an unknown username still spends a password verify on the dummy
hash, a property no response shows (the time it takes is too noisy to assert):

```python
async def test_authenticate_unknown_username_verifies_against_the_dummy_hash(bank: Bank) -> None:
    before = _dummy_hash.cache_info()

    with pytest.raises(AuthenticationError):
        await authenticate(bank, "nobody", TEST_PASSWORD)

    after = _dummy_hash.cache_info()
    assert after.hits + after.misses == before.hits + before.misses + 1
```

Counting hits *plus* misses makes the test independent of whether an earlier test already
filled the cache. When a test needs the cache empty (to prove that startup fills it), it calls
`_dummy_hash.cache_clear()` first: the cache is shared by the whole test run, so without the
clear the test would pass whatever the code does. Importing a private name (`_dummy_hash`) is a
deliberate exception here: it pins a security property.

**DON'T** test:
- Private details (`_balance`, `_next_id`). If you need to, the public API is missing something.
- Python or the standard library (that `dataclass` generates `__eq__`).
- Trivial code with no logic.

---

## 9. Coverage

```bash
pytest --cov=banking --cov-report=term-missing
```

`term-missing` lists the line numbers that no test runs.

**DO** treat coverage as a map of untested code, not a score. Read the missing lines and decide
whether they need a test.
**DO** aim for full coverage of `src/banking/`; this project is small enough.
**DON'T** write tests that execute code without asserting anything just to raise the number.

---

## 10. Async tests

The service and repository layers are async (see [page 8](08-async.md)). pytest-asyncio runs
in auto mode, so async tests and fixtures are written like normal ones, just with `async def`:

```python
# tests/test_bank.py
async def test_create_client_returns_active_client_with_given_name(bank: Bank) -> None:
    client = await add_client(bank, "  Ann Smith ")   # helpers: a client plus a test login

    assert client.name == "Ann Smith"
    assert client.status is ClientStatus.ACTIVE
```

**DO** keep domain-class tests (`Client`, `Account`, `Transaction`) synchronous; they have nothing
to await.
**DO** test concurrency explicitly, e.g. ten simultaneous withdrawals with `asyncio.gather`,
and make sure the race can happen: inject a yield point (`YieldingUnitOfWork` in
[`tests/helpers.py`](../../tests/helpers.py), moved there in CR 12 because an API test needs it
too) and check that the test fails without the lock (see
[page 8, section 9](08-async.md#9-testing-async-code)).
**DO** assert exact counts when the interleaving is deterministic. Through `racing_bank`, ten
deposits with one idempotency key always give exactly one `Transaction` and nine
`IdempotencyKeyInUseError`s, so the test says so (`Counter(...) == {Transaction: 1,
IdempotencyKeyInUseError: 9}`). Over HTTP the stack adds scheduling the test doesn't control,
so `test_concurrent_requests_with_one_key_deposit_once` checks only the guarantee: exactly one
new ledger entry, every status 201 or 409, and every 201 body equal.
**DO** move time with a clock the test controls when a rule depends on elapsed time.
`SettableClock` in [`tests/helpers.py`](../../tests/helpers.py) is a tiny class with a public
`now` and a `__call__`, so `Bank` calls it like any clock; the 24-hour expiry tests move it with
`clock.now = FIXED_TIME + IDEMPOTENCY_KEY_TTL` and check both sides of the boundary (one
microsecond before replays, exactly 24 hours runs again). A real object, not a mock, and no
patching of `datetime`.
**DO** make a fixture `async def` when its setup awaits: `opened_account` in `tests/conftest.py`
opens an account through `bank`. Annotate it with what it returns (`-> Account`), not a coroutine
type.
**DON'T** add `@pytest.mark.asyncio` (auto mode makes it redundant) or manage event loops yourself.

### API tests

HTTP endpoints are tested in-process with `httpx.AsyncClient` and `ASGITransport`, with the
`Bank` and `Settings` dependencies overridden per test. The full pattern is in
[page 9, section 7](09-fastapi.md#7-testing-the-api). Keep API tests about the HTTP contract
(status codes, bodies, validation, error mapping); business rules are tested one layer down.

**Who is calling.** Since CR 11 every endpoint except the login needs a token, so there are three
client fixtures:

| Fixture | Logged in as | Used for |
| --- | --- | --- |
| `api` | the admin (may call everything) | most tests: what an endpoint does |
| `customer_api` | Ann Smith, owner of `opened_account` | ownership: "not yours" is a 404, own accounts work |
| `anonymous_api` | nobody | 401s, and the login itself |

**Mint tokens, don't log in.** `bearer(user, settings)` in `tests/helpers.py` builds the
`Authorization` header with `create_access_token`, so only the login tests pay for an Argon2
verify. Every stored test user has the same real hash, `TEST_PASSWORD_HASH`, computed once when
`helpers.py` is imported, so any of them *can* log in with `TEST_PASSWORD`. A fake hash would make
`verify_password` raise, and a test that logged in would get a 500 that looks like a bug.

**Settings and the environment.** The `settings` fixture passes every field to `Settings(...)`;
init arguments win over environment variables and `.env`, so no developer machine can change
it. The tests that *do* read the environment (the settings tests and the lifespan tests) start
from the `clean_environment` fixture in `tests/conftest.py`:

```python
@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No exported BANKING_* variable and no developer .env may change the test."""
    for name in list(os.environ):
        if name.upper().startswith("BANKING_"):  # pydantic-settings matches case-insensitively
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)  # env_file=".env" is relative to the working directory
```

and then set what they need with `monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)`.
`monkeypatch` undoes every change after the test. The fixture is not `autouse`: only these
tests need it, and naming it shows why. (A fixture that needs another to run first, like
`required_environment` in `tests/api/test_api_settings.py`, takes it as a parameter: the order
of `usefixtures` marks is not something to rely on.)

```
tests/
├── conftest.py               # all shared fixtures, including `app`, `api`, `customer_api`, ...
├── helpers.py                # plain helpers: assert_problem(), add_client(), bearer(),
│                             #   idempotency_header(), YieldingUnitOfWork, TEST_*
├── test_client.py            # sync domain tests
├── test_bank.py              # async service tests
└── api/                      # HTTP tests via httpx.AsyncClient
    ├── test_api_main.py          # lifespan, route table, OpenAPI document, 401/403 tables
    ├── test_api_dependencies.py  # current user, roles, bad tokens; the real lifespan
    ├── test_api_settings.py      # Settings from BANKING_* variables
    ├── test_api_security.py      # hashing, tokens, authenticate()
    ├── test_api_errors.py        # error mapping, problem responses, documented codes
    ├── test_api_auth.py          # /auth/token login    (src/banking/api/routes/auth.py)
    ├── test_api_me.py            # /me endpoints        (src/banking/api/routes/me.py)
    ├── test_api_clients.py       # /clients endpoints   (src/banking/api/routes/clients.py)
    ├── test_api_accounts.py      # /accounts endpoints  (src/banking/api/routes/accounts.py)
    ├── test_api_transfers.py     # /transfers endpoint  (src/banking/api/routes/transfers.py)
    ├── test_api_idempotency.py   # the Idempotency-Key header (src/banking/api/idempotency.py)
    └── test_api_admin.py         # /admin endpoints     (src/banking/api/routes/admin.py)
```

The `test_api_` prefix keeps every test file name unique (section 1): `routes/clients.py` would
otherwise give a second `test_clients.py`. For the same reason the API fixtures live in the one
`tests/conftest.py`: the test folders have no `__init__.py`, so a second `tests/api/conftest.py`
would make mypy report "Duplicate module named 'conftest'".

---

## 11. Running tests

| Command | Use |
| --- | --- |
| `pytest` | Run everything |
| `pytest tests/test_client.py` | One file |
| `pytest -k withdraw` | Tests whose name contains "withdraw" |
| `pytest --lf` | Only the tests that failed last time |
| `pytest -x` | Stop at the first failure |
| `pytest -v` | Show each test name |

VS Code's Testing panel runs the same tests (configured in `.vscode/settings.json`).

---

## Checklist before a change is done

- [ ] New or changed behaviour has tests, including error paths and boundaries.
- [ ] Test names describe behaviour; no logic inside tests.
- [ ] Async layers have async tests, including at least one concurrency test.
- [ ] No mocks of domain objects; no dependence on the current time or test order.
- [ ] `pytest`, `ruff check .` and `mypy` pass (tests are type-checked too).

## Further reading

- [pytest: How to use fixtures](https://docs.pytest.org/en/stable/how-to/fixtures.html)
- [pytest: Parametrizing tests](https://docs.pytest.org/en/stable/how-to/parametrize.html)
- [pytest: Assertions about expected exceptions](https://docs.pytest.org/en/stable/how-to/assert.html#assertions-about-expected-exceptions)
- [pytest: Good integration practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html)

---

<sub>← [6. Pythonic practices](06-pythonic-practices.md) · [Guide index](README.md) · [8. Async with asyncio](08-async.md) →</sub>
