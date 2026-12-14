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

# DO: plain public attribute, until a rule needs to guard it
class Client:
    def __init__(self) -> None:
        self.status = ClientStatus.ACTIVE
```

This is how `Client.status` started (CR 02): it had no rules, so it was a plain attribute.
Knowing when *not* to use a property is part of the lesson.

Then CR 14 added `close()`, with a rule: a closed client stays closed. So `status` became a
read-only property backed by `_status`, changed only by the domain verb, in
[`src/banking/client.py`](../../src/banking/client.py) (trimmed):

```python
class Client:
    __slots__ = ("_name", "_status", "id")

    @property
    def status(self) -> ClientStatus:
        """ACTIVE, or CLOSED after close(). Changes only through close()."""
        return self._status

    def close(self) -> None:
        self._require_active()               # ClientClosedError if it isn't ACTIVE
        self._status = ClientStatus.CLOSED
```

**No reader changed.** Every `client.status` in the code base, the API schemas and the tests
kept working as it was. The only code that broke was code that *wrote* the attribute, and mypy
listed every such place (`Property "status" defined in "Client" is read-only`). In Java, going
from a public field to a getter changes every caller. `Account.status` (with `close()`) and
`User.is_active` (with `deactivate()`) made the same move in the same CR.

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

The same pattern guards a balance in [`src/banking/account.py`](../../src/banking/account.py)
(trimmed):

```python
class Account:
    def __init__(self, client_id: UUID, currency: Currency) -> None:
        ...
        self._balance = Money(Decimal("0"), currency)

    @property
    def balance(self) -> Money:
        """Current balance. Changes only through deposit(), withdraw() and transfer_to()."""
        return self._balance

    def deposit(
        self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
    ) -> Transaction: ...
```

There is no `@balance.setter`: money moves only through the domain verbs `deposit()`,
`withdraw()` and `transfer_to()`, and each one returns the `Transaction`(s) it produced, so every
balance change leaves a record. Returning `self._balance` directly is safe because `Money` is
immutable; no defensive copy is needed.

**Private means "this class", not "this instance".** `Account.transfer_to` changes two
balances, its own and the receiver's, so it writes `receiver._balance`. That is fine: a leading
underscore means "internal to this class (or module)", not "only through `self`", and Python
enforces nothing anyway ([PEP 8, naming](https://peps.python.org/pep-0008/#descriptive-naming-styles)).
Java's `private` is class-scoped in the same way: a method may read `other.balance` of another
instance of its own class. The alternative, a public setter so a service could change both
balances, would let any code bypass the rules.

**DON'T** add a `@x.setter` unless outside code genuinely needs to assign the value.

**DON'T** do expensive work or I/O in a property; a property should be cheap like attribute access.

---

## 3. Data classes instead of boilerplate

Java pre-records: constructor, `equals`, `hashCode`, `toString` by hand. Python:
[`@dataclass`](https://docs.python.org/3/library/dataclasses.html) generates `__init__`,
`__repr__` and `__eq__` for you.

A trimmed copy of [`src/banking/transaction.py`](../../src/banking/transaction.py):

```python
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

class TransactionType(StrEnum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    ...

# DO: immutable record; kw_only=True forces Transaction(account_id=..., amount=..., ...)
@dataclass(frozen=True, slots=True, kw_only=True)
class Transaction:
    account_id: UUID
    client_name: str
    type: TransactionType
    amount: Money
    timestamp: datetime          # no default: it comes from an injected clock
    ...
    id: UUID = field(default_factory=uuid4)
```

`timestamp` deliberately has **no** `default_factory=datetime.now`: a hidden call to the real
clock would make every test depend on the current time. `Account` passes the time from a clock
function it is given (see [page 7, controlling time](07-testing.md#7-mocks-and-test-doubles)).
`kw_only=True` is Python's built-in answer to the Java builder pattern: with 11 fields, several of
the same type, positional arguments would be easy to swap silently.

- **DO** use `frozen=True` for records that must not change (audit trails, money values).
- **DO** use `slots=True` for small, numerous objects: less memory, and typos like
  `t.ammount = 5` raise an error.
- **DO** use `field(default_factory=list)` for mutable defaults, never `= []` (see section 10).
- **DO** still write `__str__` yourself when users need friendlier output than `__repr__`.
- **DON'T** use a dataclass for objects that are mostly behaviour with protected state (such
  as [`Account`](../../src/banking/account.py) with its guarded balance); a normal class is
  clearer there.

**Value object vs entity.** `Money` ([`money.py`](../../src/banking/money.py)) is a *value
object*: two `Money(Decimal("10.00"), Currency.USD)` are the same value, so the dataclass-generated
`__eq__` is exactly right (a Java `record`). `Client` ([`client.py`](../../src/banking/client.py))
is an *entity*: two clients called "Ann Smith" are different people, and a client stays the same
client after a rename. A generated `__eq__` comparing names would be wrong, so `Client` is a plain
class that keeps `object`'s identity equality. It declares `__slots__ = ("_name", "_status", "id")`
by hand, which fixes the attribute set like a dataclass's `slots=True`; the property names
`name` and `status` must not also appear in `__slots__`, or class creation fails.

**Read models: frozen dataclasses with derived properties.** [`Statement`](../../src/banking/statement.py)
(CR 08) is a snapshot of facts, so it is a frozen, slotted, `kw_only` dataclass, like a Java
`record`. Its fields are only the inputs; the totals are computed:

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Statement:
    account: Account
    start: datetime | None = None    # kw_only lets defaulted fields come before required ones
    end: datetime | None = None
    opening_balance: Money
    transactions: tuple[Transaction, ...]   # a tuple, not a list

    @property
    def closing_balance(self) -> Money:
        return sum((t.signed_amount for t in self.transactions), start=self.opening_balance)
```

Three things a Java developer should know (they hold for Java records too):

- **`frozen=True` is shallow.** It stops `statement.transactions = ...`, but a `list` field could
  still be appended to. That is why `transactions` is a `tuple` (and `Transaction` is frozen).
  A mapping needs the same care; see "Read-only mappings" below.
- **`functools.cached_property` needs a `__dict__`**, and a `slots=True` dataclass has none, so
  caching a derived value that way fails. `Statement` uses plain properties: the sums are small,
  and a property can never disagree with the fields ("make the wrong state unrepresentable").
- **The generated `__eq__` is a value equality only if every field is a value.** A `Statement`
  holds an `Account`, an entity with identity equality, and every read returns a new copy, so
  two statements of the same account built from two reads are *not* equal. Nothing compares
  statements, so the default is kept; `eq=False` would say it in code.

**Read-only mappings: `MappingProxyType`.** [`AuditEntry`](../../src/banking/audit.py) (CR 13)
has free-form `details`, a mapping of `str` to `str`. A frozen dataclass holding a plain `dict`
can't be rebound, but `entry.details["x"] = "y"` would still change it. The standard library's
[`types.MappingProxyType`](https://docs.python.org/3/library/types.html#types.MappingProxyType)
is a read-only view of a dict, like Java's `Collections.unmodifiableMap` (with a copy first, it
is `Map.copyOf`):

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class AuditEntry:
    ...
    details: Mapping[str, str] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        details = dict(self.details)  # a copy: the caller's dict can't change the entry later
        ...
        # frozen=True blocks self.details = ...; object.__setattr__ is the documented way to
        # finish initialising a frozen dataclass in __post_init__.
        object.__setattr__(self, "details", MappingProxyType(details))
```

- **Copy, then wrap.** A proxy is a *view*: wrapping the caller's dict directly would let the
  caller change the entry through their own reference.
- **`field(hash=False)`.** A frozen dataclass gets a generated `__hash__` from its fields. A
  proxy hashes the dict it wraps (Python 3.12+), and a `dict` is unhashable, so `hash(entry)`
  would raise `TypeError`. Leaving `details` out of the hash is safe: it still takes part in
  `==`, and equal objects still have equal hashes, which is the whole `__hash__` contract (the
  same as Java's `equals` / `hashCode`).
- **The signature says `Mapping[str, str]`,** the read-only interface from `collections.abc`:
  callers may pass any mapping, and mypy rejects `entry.details[...] = ...`.
- A proxy can't be deep-copied or pickled, so `copy.deepcopy(entry)` and
  `dataclasses.asdict(entry)` raise `TypeError`; nothing here needs either.
- Python 3.15 adds a built-in `frozendict` ([PEP 814](https://peps.python.org/pep-0814/)), which
  fits better; this project supports 3.12, so it uses the proxy.

**Changing a frozen record: `dataclasses.replace`.** A frozen object is never changed; you build
a new one that differs in one field. A hard close (CR 15) redacts the client's name on every
ledger entry, and keeps everything else, in
[`InMemoryTransactionRepository.redact_client_name`](../../src/banking/in_memory/transaction_repository.py):

```python
# DON'T: copy every field by hand. Forget one (or the id) and the "same" entry silently changes.
Transaction(account_id=entry.account_id, client_id=entry.client_id, client_name=placeholder, ...)

# DO: every field of the old entry, except the ones named
redacted = dataclasses.replace(entry, client_name=placeholder)
```

- It is Python's built-in "wither" (Java: `withClientName(...)` on a record, or Lombok's
  `toBuilder()`): no builder or copy constructor to write or keep in step with the fields.
- **It copies the `id` too.** `id` is an ordinary field with a `default_factory`, and `replace`
  passes every existing value to the constructor, so the factory doesn't run and no new UUID is
  drawn. Building a `Transaction(...)` by hand without `id=` would; a test compares each entry
  with `dataclasses.replace(before, client_name=...)` to catch that.
- **It runs `__init__` and `__post_init__` again,** so the new object passes the same checks
  (here: the timestamp must be UTC). A field with `init=False` can't be passed to it.
- Python 3.13 adds `copy.replace()`, the same for any class that supports it; this project
  supports 3.12, so it uses `dataclasses.replace`.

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

**DON'T** write Factory classes. A function, or a `@classmethod` alternative constructor, does
the job. `Account.open(client, currency, initial_balance, *, performed_by)` in
[`account.py`](../../src/banking/account.py) is one: `__init__` cannot return the opening
`DEPOSIT` transaction, so `open` builds the account with `cls(...)`, deposits, and returns both as
a tuple, which the caller unpacks: `account, opening = Account.open(...)`. Java would need a result
class for that.

**DON'T** create `IThing` interfaces "in case" there's a second implementation (see section 5).

**DO** pass collaborators in through `__init__` (dependency injection without a framework).
[`Bank`](../../src/banking/bank.py) takes its collaborators as keyword arguments,
`Bank(*, new_uow, clock=utc_now)`, and never builds them itself. The *composition root* builds
them: a test fixture now, and the FastAPI `lifespan` from CR 09. The unit-of-work factory is a
`lambda`, not a factory class:

```python
storage = InMemoryStorage()
bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))   # clock defaults to utc_now
```

Coming from Java, this is Spring's constructor injection minus the container: the "wiring" is
those two lines. The arguments are keyword-only (`*`) because both are zero-argument callables
that a positional call could swap without anyone noticing. To swap storage (a test fake, say),
you change that one line.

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

The real Protocols in this repo are the storage interfaces in
[`repositories.py`](../../src/banking/repositories.py) (`ClientRepository`, `AccountRepository`,
`TransactionRepository`) and [`unit_of_work.py`](../../src/banking/unit_of_work.py). The
`InMemory*` classes in [`in_memory/`](../../src/banking/in_memory/) satisfy them without
inheriting from them, and a database version could follow later without `Bank` changing. Because
there is no `implements`, mypy compares a class with a Protocol **where a concrete object is used
as the Protocol type**, so you choose that place. Here it is the unit of work's properties:
`InMemoryUnitOfWork.clients` is declared to return `ClientRepository` and returns an
`InMemoryClientRepository`, so a mismatched method signature fails type-checking right there,
next to the implementation.

**Callback protocols: typing a function parameter.** `Callable[[Account, Money], Transaction]`
describes positional parameters only. When a function parameter is called with keyword-only
arguments, a `Protocol` with a `__call__` method describes it exactly. `Bank` in
[`bank.py`](../../src/banking/bank.py) passes the **unbound** methods `Account.deposit` and
`Account.withdraw` to one private helper: looked up on the class, a method is a plain function
whose first parameter is `self`, so `Account.deposit(account, money, client=...)` is the same
call as `account.deposit(money, client=...)`.

```python
class _BalanceOperation(Protocol):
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

# in Bank: a dict of functions, keyed by the TransactionType, instead of a strategy class
_BALANCE_OPERATIONS: Final[Mapping[TransactionType, _BalanceOperation]] = {
    TransactionType.DEPOSIT: Account.deposit,
    TransactionType.WITHDRAWAL: Account.withdraw,
}

# deposit and withdraw differ only in the kind they pass to _change_balance, which calls
# _BALANCE_OPERATIONS[kind](account, money, client=..., performed_by=..., clock=...)
return await self._change_balance(TransactionType.DEPOSIT, account_id, money, actor, key)
```

Since CR 12 the kind is passed rather than the method, because it also names the operation in
an idempotency fingerprint: one value instead of two arguments that could disagree.

The `/` makes `account` and `money` positional-only, so any parameter names match (the real
first one is called `self`); the keyword-only names must match exactly. mypy checks
`Account.deposit` against the Protocol where it is passed in.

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
    """A debit (a withdrawal or a transfer) is larger than the account balance."""

    def __init__(self, *, balance: Money, requested: Money) -> None:
        super().__init__(f"Insufficient funds: requested {requested}, balance is {balance}")
        self.balance = balance
        self.requested = requested
```

This is the real one from [`exceptions.py`](../../src/banking/exceptions.py). Two details:

- The arguments are **keyword-only** (the bare `*`): both are `Money`, so swapping them
  positionally would type-check and silently produce a wrong message.
- The message names **no operation**: withdrawals and transfers raise the same error, so
  "cannot withdraw" would be wrong for half of its uses. The caller already knows what it called.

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
    account.withdraw(money, client=client, performed_by=user.id)
except Exception:          # hides bugs such as typos (AttributeError)
    pass

# DO: catch only what you can handle, as narrowly as possible
try:
    account.withdraw(money, client=client, performed_by=user.id)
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
**DO** use `typing.NewType` when a value must not be mixed up with others of the same base type.
A `type` alias is only another name: `type PasswordHash = str` accepts *any* `str`, including a
plain password. A `NewType` is a distinct type to mypy and costs nothing at runtime
([`user.py`](../../src/banking/user.py), CR 11):

```python
PasswordHash = NewType("PasswordHash", str)

def hash_password(password: str) -> PasswordHash:      # the one place that makes one
    return PasswordHash(_HASHER.hash(password))        # at runtime just the str

bank.create_client(
    "Ann", username="ann", password_hash=body.password, performed_by=admin.id
)   # mypy: error (a str is not a PasswordHash)
```

In Java you'd write a small wrapper class for this; here `PasswordHash("x")` *is* the string
`"x"`, so there is no wrapping or unwrapping anywhere.
**DO** use `Enum` for fixed sets of choices instead of strings or int constants.
**DO** use `Final` for constants and `@override` (from `typing`, 3.12+,
[PEP 698](https://peps.python.org/pep-0698/)) when overriding methods, like Java's `@Override`.
**DON'T** use `Any` to silence mypy. If you must, leave a comment saying why.
**DON'T** write type information in docstrings when it's already in the signature.

---

## 9. Idioms that replace Java loops and ceremony

```python
# Comprehensions instead of build-a-list loops
balances = [a.balance for a in accounts]
usd_accounts = [a for a in accounts if a.currency is Currency.USD]
rich = {a.id: a for a in usd_accounts if a.balance > Money(Decimal("1000"), Currency.USD)}

# Generator expressions for aggregates (no intermediate list): Statement.total_in
zero = Money(Decimal("0"), currency)
total_in = sum((t.amount for t in transactions if t.is_credit), start=zero)

# Iterate directly; enumerate if you need an index
for i, tx in enumerate(transactions, start=1):
    print(f"{i}. {tx}")

# zip instead of parallel indices
for name, amount in zip(names, amounts, strict=True): ...

# f-strings for formatting
msg = f"{client.name}: {account.balance}"

# Truthiness: empty collections are falsy
if not transactions:
    print("No transactions yet")

# ... so `or` gives a fallback without an if (Statement.__str__)
lines = [str(t) for t in transactions] or ["No transactions in this period"]

# Unpacking
first, *rest = transactions

# dict.get / setdefault instead of containsKey dances
count = counts.get(key, 0)
```

`sum()` needs `start=` for anything that is not a number: its default start is the integer `0`,
and `0 + Money(...)` raises `TypeError`. The balances are filtered to one currency first, because
adding USD to EUR raises `CurrencyMismatchError`. A [`Statement`](../../src/banking/statement.py)
never has that problem: it holds one account's transactions, so one currency.

**Grouping and summing: `defaultdict`.** [`BalancesReport.totals`](../../src/banking/report.py)
sums every balance per currency. A `defaultdict(Decimal)` creates a missing key's value by
calling `Decimal()`, which is `Decimal("0")`, like Java's `map.merge(key, value, BigDecimal::add)`:

```python
sums: defaultdict[Currency, Decimal] = defaultdict(Decimal)
for entry in self.clients:          # two loops: a plain for, not a crammed comprehension
    for account in entry.accounts:
        sums[account.currency] += account.balance.amount
return {currency: Money(sums[currency], currency) for currency in Currency if currency in sums}
```

`Money` can't be the default: the factory is called with no arguments, so it wouldn't know the
currency. The result iterates `Currency`, so the order is stable whatever order the accounts were
opened in.

**DON'T** reach for `itertools.groupby` here. It groups only *consecutive* equal keys, so
unsorted input splits a currency into several groups:

```python
# DON'T: accounts in opening order USD, EUR, USD give "USD" twice
for currency, group in groupby(accounts, key=lambda a: a.currency): ...
# groupby needs sorted(accounts, key=<the same key>) first; defaultdict needs no sort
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

**Naive datetimes.** **DO** use timezone-aware times: `datetime.now(UTC)`. Comparing a naive and
an aware datetime raises `TypeError`, often far from where the naive one was made. When you need
"this is UTC", **DO** check `dt.tzinfo is UTC`, not "the offset is zero": `Europe/London` has
offset zero only in winter, so an offset check passes every test written in January and fails in
July. `Transaction.__post_init__` in [`transaction.py`](../../src/banking/transaction.py) does
exactly this.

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
**DO** use `async with` for the async form, whose setup and teardown can `await`: the Unit of
Work in this repo is one ([page 8, section 7](08-async.md#7-async-context-managers-and-iterators)).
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
# src/banking/account.py
def withdraw(
    self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
) -> Transaction:
    """Take money out and return the WITHDRAWAL transaction. The account does not store it.

    The balance may reach exactly zero, never below. ``client`` and ``clock`` work as in
    ``deposit()``.

    Raises:
        TypeError: If money is not Money or client is not a Client.
        ValueError: If client does not own this account, or the clock does not return a
            UTC datetime.
        AccountClosedError: If the account is closed.
        CurrencyMismatchError: If money is in another currency.
        InvalidAmountError: If money is zero or negative.
        InsufficientFundsError: If money is larger than the balance. The balance is unchanged.
    """
```

Add `Args:` and `Returns:` sections when the summary line and the signature don't already make
them clear. **DO** list every exception a method can raise in its own docstring, even when it
shares most of them with a sibling method: a docstring is read on its own (`help()`, IDE hover).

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
