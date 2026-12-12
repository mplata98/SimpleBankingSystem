# 6. Pythonic practices (for developers coming from Java)

This page is both a learning guide and the **coding standard for this repository**. Development
agents (see `CLAUDE.md`) must follow the rules marked **DO** / **DON'T**. Target: Python 3.12+.

Each rule has a short reason and an example. When a rule and the
[requirements](../project/requirements.md) disagree, the requirements win, as interpreted in
[architecture.md](../project/architecture.md#package-layout) (for example, "each class in a
separate file" is read as "one main class per module", with small related classes such as
exceptions grouped).

> **The mindset shift.** Java pushes you toward classes, interfaces, and ceremony up front.
> Python favours the simplest thing that works, made explicit later only when needed:
> functions before classes, plain attributes before properties, duck typing before interfaces.
> Read `import this` ([PEP 20](https://peps.python.org/pep-0020/)) once.

---

## 1. Naming and style

**DO** follow [PEP 8](https://peps.python.org/pep-0008/) (ruff enforces most of it):

| Kind | Style | Example |
| --- | --- | --- |
| Modules, packages | `snake_case` | `client.py`, `banking` |
| Functions, methods, variables | `snake_case` | `get_client`, `client_id` |
| Classes, exceptions, type aliases | `PascalCase` | `Client`, `InsufficientFundsError` |
| Constants | `UPPER_SNAKE_CASE` | `MAX_DAILY_WITHDRAWAL` |
| Internal (non-public) | leading `_` | `_balance`, `_validated_name()` |

**DON'T** use Java names: `getBalance()`, `clientList`, `IAccount`, `AccountImpl`,
`BankManagerFactory`.

**DON'T** use double underscores (`__balance`) for "private". It triggers name mangling, which
exists to avoid clashes in subclasses, not for access control. A single `_` means "internal,
don't touch" and that convention is respected.

---

## 2. Getters, setters and `@property`

Java: make every field private, add `getX()`/`setX()` "in case we need logic later".
Python: start with a plain attribute. If you later need logic, turn it into a `@property` and
**callers don't change**. So there's no reason to write accessors up front.

```python
# DON'T
class Client:
    def __init__(self) -> None:
        self._status = ClientStatus.ACTIVE

    def get_status(self) -> ClientStatus:
        return self._status

    def set_status(self, status: ClientStatus) -> None:
        self._status = status

# DO: plain public attribute (this is how `Client.status` works in client.py)
class Client:
    def __init__(self) -> None:
        self.status = ClientStatus.ACTIVE
```

`Client.status` has no rules yet, so it is a plain attribute. When CR 14 adds `close()`, it can
turn `status` into a read-only property, and every `client.status` read keeps working unchanged.
Knowing when *not* to use a property is part of the lesson.

**DO** use a read-only property when a value has an invariant and must only change through
controlled methods. This is how `Client.name` works in
[`src/banking/client.py`](../../src/banking/client.py): the name must always be stripped,
non-empty and at most 100 characters, so outside code can read it but not assign it.

```python
class Client:
    def __init__(self, name: str) -> None:
        self._name = _validated_name(name)
        ...

    @property
    def name(self) -> str:
        """The client's name, stripped. Changes only through ``rename()``."""
        return self._name

    def rename(self, new_name: str) -> None:
        """Change the name, with the same validation as on construction."""
        self._name = _validated_name(new_name)
```

`client.name = "Bob"` raises `AttributeError`. Renaming is a domain action with its own verb,
`rename()`, rather than a validating `@name.setter`: an assignment like `x.attr = value` looks as
if it can't fail, so a setter that raises domain errors surprises readers.

The same pattern guards a balance. The example below is **illustrative; the real `Account`
arrives in CR 03**:

```python
class Account:
    ...

    @property
    def balance(self) -> Money:
        """Current balance. Changes only via deposit() and withdraw()."""
        return self._balance
```

**DON'T** add a `@x.setter` unless outside code genuinely needs to assign the value.

**DON'T** do expensive work or I/O in a property; a property should be cheap like attribute access.

---

## 3. Data classes instead of boilerplate

Java pre-records: constructor, `equals`, `hashCode`, `toString` by hand. Python:
[`@dataclass`](https://docs.python.org/3/library/dataclasses.html) generates `__init__`,
`__repr__` and `__eq__` for you.

```python
from dataclasses import dataclass, field
from datetime import datetime, UTC
from decimal import Decimal
from enum import Enum

class TransactionType(Enum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"

# DO: immutable value object
@dataclass(frozen=True, slots=True)
class Transaction:
    client_name: str
    type: TransactionType
    amount: Decimal
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
```

- **DO** use `frozen=True` for records that must not change (audit trails, money values).
- **DO** use `slots=True` for small, numerous objects: less memory, and typos like
  `t.ammount = 5` raise an error.
- **DO** use `field(default_factory=list)` for mutable defaults, never `= []` (see section 10).
- **DO** still write `__str__` yourself when users need friendlier output than `__repr__`.
- **DON'T** use a dataclass for objects that are mostly behaviour with protected state (such
  as `Account` with its guarded balance, CR 03); a normal class is clearer there.

**Value object vs entity.** `Money` ([`money.py`](../../src/banking/money.py)) is a *value
object*: two `Money(Decimal("10.00"), Currency.USD)` are the same value, so the dataclass-generated
`__eq__` is exactly right (a Java `record`). `Client` ([`client.py`](../../src/banking/client.py))
is an *entity*: two clients called "Ann Smith" are different people, and a client stays the same
client after a rename. A generated `__eq__` comparing names would be wrong, so `Client` is a plain
class that keeps `object`'s identity equality. It declares `__slots__ = ("_name", "id", "status")`
by hand, which fixes the attribute set like a dataclass's `slots=True`; the property name `name`
must not also appear in `__slots__`, or class creation fails.

### `__repr__` vs `__str__`

- `__repr__`: for developers, unambiguous, ideally looks like code that recreates the object:
  `Client(id=UUID('1b4e28ba-2fa1-4d2e-883f-0016d3cca427'), name='Ann Smith', status=ClientStatus.ACTIVE)`.
- `__str__`: for end users: `Ann Smith (ACTIVE, id 1b4e28ba-2fa1-4d2e-883f-0016d3cca427)`.
- If you only write one, write `__repr__`; `str()` falls back to it.

---

## 4. Not everything needs to be a class

Java requires a class for everything. Python has modules and first-class functions.

```python
# DON'T: a class that's just a namespace for static methods
class MoneyUtils:
    @staticmethod
    def format_amount(amount: Decimal) -> str:
        return f"{amount:,.2f}"

# DO: a module-level function (money.py), imported as `from banking.money import format_amount`
def format_amount(amount: Decimal) -> str:
    return f"{amount:,.2f}"
```

**DON'T** write classes with only `__init__` and one method; that's a function.

**DON'T** build Singletons. A module is already a singleton: create one instance at module
level if you really need shared state (and usually you don't; pass the object in).

**DON'T** write Factory classes. A function (or a `@classmethod` like `Client.from_dict(...)`)
does the job.

**DON'T** create `IThing` interfaces "in case" there's a second implementation (see section 5).

**DO** group small, closely related classes in one module. Java's one-public-class-per-file rule
doesn't exist in Python; a module is a unit of related code. Here, all exceptions live in
`exceptions.py`, while each main domain class still gets its own module.

**DO** use `@staticmethod` rarely; usually a module-level function is better.
**DO** use `@classmethod` for alternative constructors.

---

## 5. Interfaces: duck typing and `Protocol`

Python checks behaviour, not declared types: "if it walks like a duck...". When you do want a
type checker to verify an interface, use
[`typing.Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)
(structural typing, [PEP 544](https://peps.python.org/pep-0544/)). Classes satisfy it
**without inheriting from it**.

```python
from typing import Protocol

class StatementFormatter(Protocol):
    def format(self, transactions: list[Transaction]) -> str: ...

class PlainTextFormatter:            # no "implements" needed
    def format(self, transactions: list[Transaction]) -> str:
        return "\n".join(str(t) for t in transactions)

def print_statement(fmt: StatementFormatter, txs: list[Transaction]) -> None:
    print(fmt.format(txs))           # mypy checks PlainTextFormatter fits
```

**DO** prefer `Protocol` for "anything with method X" contracts.
**DO** use `abc.ABC` + `@abstractmethod` only when you want shared base behaviour *and* to
force subclasses to implement something.
**DON'T** introduce an interface with exactly one implementation.

---

## 6. Inheritance: keep hierarchies shallow

**DO** prefer composition: a `Bank` *has* clients; it doesn't extend a `ClientRepository`.
**DON'T** build `AbstractBaseAccount -> BaseAccount -> StandardAccount` chains. One level of
inheritance is normal; three is a smell.
**DO** inherit for exceptions (section 7) and genuine "is-a" relationships.

---

## 7. Exceptions

Python has no checked exceptions and no `throws` clauses. Exceptions are the normal way to
signal errors, including in control flow.

**DO** define a small hierarchy with one base class for the package:

```python
class BankingError(Exception):
    """Base class for all banking errors."""

class InsufficientFundsError(BankingError):
    def __init__(self, balance: Decimal, requested: Decimal) -> None:
        super().__init__(f"Cannot withdraw {requested}: balance is only {balance}")
        self.balance = balance
        self.requested = requested
```

**DO** end exception names with `Error`.
**DO** raise built-in exceptions when they fit exactly: `ValueError` (bad value),
`TypeError` (wrong type), `KeyError`/`LookupError` (missing key).
**DO** chain when translating: `raise ClientNotFoundError(client_id) from err`. This keeps the
original traceback.
**DO** document raised exceptions in the docstring (`Raises:` section) instead of `throws`.

**DON'T** catch everything:

```python
# DON'T
try:
    bank.withdraw(client_id, amount)
except Exception:          # hides bugs such as typos (AttributeError)
    pass

# DO: catch only what you can handle, as narrowly as possible
try:
    bank.withdraw(client_id, amount)
except InsufficientFundsError as err:
    print(f"Declined: {err}")
```

**DON'T** use bare `except:`; it even catches `KeyboardInterrupt`.
**DON'T** return error codes, `None`, or `False` to signal failure where an exception is clearer.

### EAFP vs LBYL

Python prefers **EAFP** ("Easier to Ask Forgiveness than Permission") over Java-style
**LBYL** ("Look Before You Leap"):

```python
# LBYL: two lookups, and racy in concurrent code
if client_id in self._clients:
    return self._clients[client_id]
raise ClientNotFoundError(client_id)

# EAFP: one lookup, idiomatic
try:
    return self._clients[client_id]
except KeyError:
    raise ClientNotFoundError(client_id) from None
```

Validation of *inputs* (e.g. "amount must be positive") is still an explicit `if` + `raise`.
EAFP is about not pre-checking things that the operation itself will check.

---

## 8. Typing

Type hints are optional at runtime, but this repo requires them everywhere (`mypy --strict`).

**DO** use built-in generics and `|`, not the old `typing` aliases:

```python
# DON'T (pre-3.9 style)
from typing import Dict, List, Optional
def find(ids: List[int]) -> Optional[Dict[int, str]]: ...

# DO
def find(ids: list[int]) -> dict[int, str] | None: ...
```

**DO** accept abstract types and return concrete ones: take `Iterable[Transaction]` or
`Sequence[...]` (from `collections.abc`), return `list[Transaction]`.
**DO** use the 3.12 `type` statement for aliases: `type ClientId = int`
([PEP 695](https://peps.python.org/pep-0695/)).
**DO** use `Enum` for fixed sets of choices instead of strings or int constants.
**DO** use `Final` for constants and `@override` (from `typing`, 3.12+,
[PEP 698](https://peps.python.org/pep-0698/)) when overriding methods, like Java's `@Override`.
**DON'T** use `Any` to silence mypy. If you must, leave a comment saying why.
**DON'T** write type information in docstrings when it's already in the signature.

---

## 9. Idioms that replace Java loops and ceremony

```python
# Comprehensions instead of build-a-list loops
balances = [c.balance for c in clients]
rich = {c.id: c for c in clients if c.balance > 1000}

# Generator expressions for aggregates (no intermediate list)
total = sum(c.balance for c in clients)

# Iterate directly; enumerate if you need an index
for i, tx in enumerate(transactions, start=1):
    print(f"{i}. {tx}")

# zip instead of parallel indices
for name, amount in zip(names, amounts, strict=True): ...

# f-strings for formatting
msg = f"{client.name} has {client.balance:.2f}"

# Truthiness: empty collections are falsy
if not client.transactions:
    print("No transactions yet")

# Unpacking
first, *rest = transactions

# dict.get / setdefault instead of containsKey dances
count = counts.get(key, 0)
```

**DON'T** write `for i in range(len(items)):` just to index `items[i]`.
**DON'T** write `if len(items) == 0:` or `if flag == True:`.
**DO** compare to `None` with `is` / `is not`, never `==`.
**DON'T** cram complex logic into a comprehension. If it needs nested conditions or two loops,
use a normal `for` loop.

---

## 10. Common traps

**Mutable default arguments.** Defaults are evaluated once, at function definition:

```python
# DON'T: every client shares the same list
def __init__(self, name: str, history: list[Transaction] = []) -> None: ...

# DO
def __init__(self, name: str, history: list[Transaction] | None = None) -> None:
    self.history = history if history is not None else []
```

**Floats for money.** `0.1 + 0.2 == 0.30000000000000004`. **DO** use `decimal.Decimal`, and
build it from strings: `Decimal("0.10")`, not `Decimal(0.1)`.

**Naive datetimes.** **DO** use timezone-aware times: `datetime.now(UTC)`.

**Returning internal mutable state.** Returning `self._transactions` lets callers mutate it.
**DO** return a copy (`list(self._transactions)`) or a `tuple`.

**Class attributes vs instance attributes.** A list declared in the class body is shared by all
instances. Initialise per-instance state in `__init__`.

**A class-level ID counter.** The Java reflex `private static int nextId = 1;` becomes
`_next_id = 1` in the class body. That is hidden global state: every instance in the process shares
it, tests depend on the order they run in, and two processes (or a restart with a database) hand
out the same IDs. **DO** generate IDs with `uuid4()` in `__init__`, as `Client` does: unique
without any coordination.

```python
# DON'T
class Client:
    _next_id = 1

    def __init__(self, name: str) -> None:
        self.id = Client._next_id
        Client._next_id += 1

# DO
from typing import Final
from uuid import UUID, uuid4


class Client:
    def __init__(self, name: str) -> None:
        self.id: Final[UUID] = uuid4()
```

---

## 11. Resources and context managers

Java's try-with-resources is Python's `with`:

```python
with open("statement.txt", "w", encoding="utf-8") as f:
    f.write(statement)
```

**DO** always use `with` for files, locks and connections.
**DO** always pass `encoding="utf-8"` when opening text files.
**DO** use `pathlib.Path` instead of string paths and `os.path`.

---

## 12. Modules, imports and project structure

**DO** use absolute imports within the package: `from banking.client import Client`.
**DO** order imports: standard library, third-party, local (ruff's `I` rules do this).
**DON'T** use `from module import *`.
**DO** expose the public API in `__init__.py` and list it in `__all__`.
**DON'T** run code at import time (I/O, printing). Put scripts behind
`if __name__ == "__main__":`.
**DON'T** mirror Java's deep package trees (`com/bank/core/domain/model/`); keep it flat.

---

## 13. Documentation

**DO** write docstrings ([PEP 257](https://peps.python.org/pep-0257/)) for public modules,
classes and functions, in Google style:

```python
def withdraw(self, amount: Decimal) -> Transaction:
    """Withdraw money from the account.

    Args:
        amount: The amount to withdraw. Must be positive.

    Returns:
        The recorded withdrawal transaction.

    Raises:
        InvalidAmountError: If amount is zero or negative.
        InsufficientFundsError: If amount exceeds the balance.
    """
```

**DON'T** write comments that repeat the code. Comment *why*, not *what*.

---

## 14. Testing

Testing has its own page: **[7. Testing with pytest](07-testing.md)**. The short version for
Java developers: plain functions and `assert` instead of JUnit classes and `assertEquals`,
fixtures instead of `setUp`, and `@pytest.mark.parametrize` instead of copy-pasted tests.

---

## Quick reference: Java habit to Python idiom

| Java habit | Python idiom |
| --- | --- |
| `getX()` / `setX()` | Public attribute, then `@property` if logic is needed |
| Boilerplate POJO / `toString` / `equals` | `@dataclass` |
| `interface IFoo` | `typing.Protocol`, or nothing (duck typing) |
| Utility class with static methods | Module-level functions |
| Singleton | Module-level instance, or pass the object in |
| Factory class | Function or `@classmethod` |
| Checked exceptions / `throws` | Exception hierarchy + `Raises:` in docstring |
| `if (map.containsKey(k))` then `get` | `try` / `except KeyError` (EAFP) or `.get(k, default)` |
| `for (int i = 0; i < n; i++)` | `for item in items`, `enumerate`, `zip` |
| Building lists in loops | Comprehensions |
| `null` checks everywhere | `X \| None` type hints, `is None` |
| String constants for choices | `Enum` |
| try-with-resources | `with` statement |
| `private` | `_leading_underscore` convention |
| `@Override` | `@typing.override` |
| JUnit test classes, `assertEquals` | Test functions, plain `assert` (see [page 7](07-testing.md)) |
| `double` for money | `decimal.Decimal` |
| Deep package hierarchy | Flat package, a few modules |

## Further reading

- [PEP 8: Style Guide](https://peps.python.org/pep-0008/)
- [The Python Tutorial: Classes](https://docs.python.org/3/tutorial/classes.html)
- [Python Glossary: EAFP](https://docs.python.org/3/glossary.html#term-EAFP)
- [typing documentation](https://docs.python.org/3/library/typing.html)
- [dataclasses documentation](https://docs.python.org/3/library/dataclasses.html)
- [pytest: Get started](https://docs.pytest.org/en/stable/getting-started.html)

---

<sub>← [5. Caches and .gitignore](05-caches-and-gitignore.md) · [Guide index](README.md) · [7. Testing with pytest](07-testing.md) →</sub>
