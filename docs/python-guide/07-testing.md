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
├── conftest.py          # shared fixtures, auto-discovered by pytest
├── test_client.py       # tests for src/banking/client.py
├── test_bank.py         # tests for src/banking/bank.py
└── test_transaction.py  # tests for src/banking/transaction.py
```

**DO** create one test file per module: `src/banking/<name>.py` → `tests/test_<name>.py`.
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
    client = Client(name="Ann")

    # Act
    client.deposit(Decimal("50.00"))

    # Assert
    assert client.balance == Decimal("50.00")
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
# tests/conftest.py
import pytest
from decimal import Decimal
from banking import Bank, Client, InMemoryClientRepository

@pytest.fixture
def client() -> Client:
    """A client with a known starting balance."""
    return Client(name="Ann", initial_balance=Decimal("100.00"))

@pytest.fixture
def bank() -> Bank:
    return Bank(InMemoryClientRepository())
```

```python
# tests/test_client.py  (sync domain class: plain test)
def test_deposit_increases_balance(client: Client) -> None:
    client.deposit(Decimal("50.00"))
    assert client.balance == Decimal("150.00")

# tests/test_bank.py  (async service: async test, see section 10)
async def test_get_client_returns_added_client(bank: Bank) -> None:
    client = await bank.add_client("Ann", Decimal("100.00"))
    assert await bank.get_client(client.id) is client
```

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
def test_withdraw_more_than_balance_raises(client: Client) -> None:
    with pytest.raises(InsufficientFundsError, match="balance is only 100.00"):
        client.withdraw(Decimal("150.00"))

def test_failed_withdrawal_leaves_balance_unchanged(client: Client) -> None:
    with pytest.raises(InsufficientFundsError):
        client.withdraw(Decimal("150.00"))

    assert client.balance == Decimal("100.00")
    assert client.transactions == []
```

**DO** raise the most specific exception type; `pytest.raises(Exception)` passes on any bug.
**DO** use `match=` (a regex) to check the message when the message matters to users.
**DO** check that a failed operation left **no side effects** (balance, history).
**DO** put only the failing call inside the `with` block.

---

## 6. Parametrize instead of copy-paste

```python
@pytest.mark.parametrize(
    "amount",
    [Decimal("0"), Decimal("-0.01"), Decimal("-100")],
    ids=["zero", "tiny-negative", "large-negative"],
)
def test_deposit_non_positive_amount_raises(client: Client, amount: Decimal) -> None:
    with pytest.raises(InvalidAmountError):
        client.deposit(amount)
```

**DO** parametrize when several inputs should produce the same kind of outcome.
**DO** give readable `ids` so failures say which case broke.
**DON'T** parametrize unrelated scenarios into one test just to save lines.

---

## 7. Mocks and test doubles

**DON'T** mock the domain objects under test (`Client`, `Bank`, `Transaction`). They're cheap,
fast and deterministic; use the real ones.
**DO** fake only things that are slow, external or non-deterministic: files, network, the clock.

Time is the one you'll hit here, since transactions record a timestamp:

```python
# DON'T: flaky, depends on when the test runs
assert tx.timestamp == datetime.now(UTC)

# DO: check the property you actually care about
before = datetime.now(UTC)
tx = client.deposit(Decimal("10"))
assert before <= tx.timestamp <= datetime.now(UTC)
```

If code needs a controllable clock, prefer **passing it in** (a `now: Callable[[], datetime]`
parameter with a default) over patching. When patching is unavoidable, use pytest's built-in
`monkeypatch` fixture rather than `unittest.mock.patch` decorators.

For files, use the built-in `tmp_path` fixture, which gives each test a fresh temporary folder.

---

## 8. What to test (and what not)

**DO** test:
- Every acceptance criterion in the requirements.
- Public behaviour: what callers can observe (return values, balance, raised errors,
  recorded transactions).
- Boundaries: zero, negative, exactly the balance, one cent over the balance.
- `__str__` / `__repr__` output where the format matters to users.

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
async def test_open_account_registers_client(bank: Bank) -> None:
    client = await bank.add_client("Ann", Decimal("100"))

    assert await bank.get_client(client.id) is client
```

**DO** keep domain-class tests (`Client`, `Transaction`) synchronous; they have nothing to await.
**DO** test concurrency explicitly, e.g. two simultaneous withdrawals with `asyncio.gather`.
**DON'T** add `@pytest.mark.asyncio` (auto mode makes it redundant) or manage event loops yourself.

### API tests

HTTP endpoints are tested in-process with `httpx.AsyncClient` and `ASGITransport`, with the
`Bank` dependency overridden per test. The full pattern is in
[page 9, section 7](09-fastapi.md#7-testing-the-api). Keep API tests about the HTTP contract
(status codes, bodies, validation, error mapping); business rules are tested one layer down.

```
tests/
├── test_client.py        # sync domain tests
├── test_bank.py          # async service tests
└── api/
    └── test_clients_api.py   # HTTP tests via httpx.AsyncClient
```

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
