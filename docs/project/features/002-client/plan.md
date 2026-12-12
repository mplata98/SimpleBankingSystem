# Plan for CR-002: Client

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the second domain class, `Client`, a bank customer. Like `Money`, it is
**synchronous** domain code (see [architecture.md](../../architecture.md#sync-core-async-shell)). A client has:

- an **`id`**: a `uuid4` generated when the object is created. There is no class-level counter or
  other shared state, so two clients never get the same ID and nothing needs coordinating;
- a **`name`**: stripped of surrounding whitespace, must not be empty after stripping, at most 100
  characters. Duplicate names are allowed because the ID identifies the client. The name changes
  only through `rename(new_name)`, which runs the same validation;
- a **`status`**: a `ClientStatus` enum with `ACTIVE` and `CLOSED`. New clients are `ACTIVE`.
  Nothing in this CR changes the status: closing comes in CR 14, and `ANONYMISED` in CR 15.

An invalid name raises the new `InvalidClientNameError` (a `BankingError`). `Client` defines
`__repr__` and `__str__`.

Not in scope: balances and accounts (CR 03), storage and lookup by ID (CR 04/05), logins (CR 11),
closing (CR 14). The client holds **no money**. The requirement "Client balances should be managed
using properties" is met by `Account.balance` in CR 03.

## Open questions

Each question has a suggested default, which the plan uses. The owner can override any of them
when approving.

| # | Question | Suggested default |
| --- | --- | --- |
| Q1 | Should `InvalidClientNameError`'s message include the rejected name, like `InvalidAmountError` includes the amount? | **No.** The message is `Invalid client name: must not be empty` or `Invalid client name: must be at most 100 characters`, and the exception has a `reason` attribute. A name is **personal data** (CR 15 exists to remove it), and error messages end up in logs. A 10,000-character name would also make a 10,000-character message. The caller already has the input if it needs it. |
| Q2 | Is the 100-character limit checked before or after stripping, and what is a "character"? | **After stripping**, on the stored value, so `" " + "a" * 100 + " "` is accepted. A character is a Python `str` element (a Unicode code point), counted by `len()`. Exactly 100 is accepted; 101 is rejected. |
| Q3 | Should inner whitespace be collapsed (`"Ann  Smith"`), or control characters (`"Ann\nSmith"`) rejected? | **No, not in this CR.** Only surrounding whitespace is stripped, as the CR says. Rejecting control characters is a reasonable input rule for the HTTP boundary; it is listed as a follow-up for CR 09. |
| Q4 | How is `id` protected against reassignment? | **`self.id: Final[UUID] = uuid4()`** in `__init__`, a plain attribute that mypy refuses to let anyone reassign. There is no runtime enforcement. See Reasoning; a read-only `@property` is the alternative. |
| Q5 | Is `status` a plain attribute or a read-only property? | **A plain attribute for now.** No rules govern it yet. CR 14 adds `close()` and can turn `status` into a read-only property then, **without changing a single reader** (`client.status` stays the same syntax). This is the "when *not* to use a property" learning goal. |
| Q6 | How are two `Client` objects compared with `==`? | **By identity** (Python's default `object.__eq__`, like Java's default `equals`). Nothing in this CR needs anything else. Repositories (CR 04) return the same object they stored. If SQLite (CR 16) loads copies, that CR can add ID-based equality. |
| Q7 | What happens if `name` isn't a `str` (`None`, `123`), for example from untyped callers? | **`TypeError`**, raised by an explicit `isinstance` check, with a clear message. Without the check, `None.strip()` would raise a confusing `AttributeError`. This is a programming error (like a `float` given to `Money`), not a user input error, so it is not `InvalidClientNameError`. |
| Q8 | `Enum` or `StrEnum` for `ClientStatus`? Which values? | **`StrEnum` with explicit upper-case values** (`ACTIVE = "ACTIVE"`), the same as `Currency`. It formats as plain text in `__str__` and in JSON later (CR 09). `ANONYMISED` is added by CR 15, not now. |
| Q9 | Formats of `__repr__` and `__str__`? | `repr`: `Client(id=UUID('…'), name='Ann Smith', status=ClientStatus.ACTIVE)`. `str`: `Ann Smith (ACTIVE, id 1b4e28ba-2fa1-4d2e-883f-0016d3cca427)`. The ID is in `str` because names can repeat. |
| Q10 | Should `Client`, `ClientStatus` and `InvalidClientNameError` be re-exported from `banking`? | **Yes**, like CR 01's names, with the exact `__all__` test in `tests/test_package.py` extended. |
| Q11 | Should `__init__` accept an existing ID (for rebuilding a stored client)? | **No.** The CR says the ID is generated automatically. Because `id` is `Final`, it can only be set in `__init__`, so CR 16 (SQLite) will add a keyword-only `id: UUID \| None = None` parameter to `__init__` (default: a fresh `uuid4()`), possibly wrapped by a `@classmethod` that calls it. It cannot use a classmethod that builds a client and assigns `id` afterwards: mypy rejects that with `Cannot assign to final attribute "id"` (verified in plan review 1, S2). Java has the same rule for `final` fields: only the constructor may set them. |

## Design

**Layer:** domain core only (sync). No repository, service or API changes. `client.py` imports
only the standard library and `banking.exceptions`.

### `src/banking/exceptions.py` (add)

```python
class InvalidClientNameError(BankingError):
    """A client name is not acceptable: empty after stripping, or too long."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Invalid client name: {reason}")
        self.reason = reason
```

### `src/banking/client.py` (new)

```python
from enum import StrEnum
from typing import Final, override
from uuid import UUID, uuid4

from banking.exceptions import InvalidClientNameError

MAX_NAME_LENGTH: Final = 100
"""Maximum length of a client name, counted after stripping surrounding whitespace."""


class ClientStatus(StrEnum):
    """Lifecycle status of a client. CR 15 adds ANONYMISED."""

    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Client:
    """A bank customer, identified by a random UUID.

    The client holds no money; its accounts do (see Account).

    Raises (on construction):
        TypeError: If name is not a str.
        InvalidClientNameError: If name is empty after stripping or longer than 100 characters.
    """

    __slots__ = ("_name", "id", "status")

    def __init__(self, name: str) -> None:
        self._name = _validated_name(name)
        self.id: Final[UUID] = uuid4()
        self.status = ClientStatus.ACTIVE

    @property
    def name(self) -> str:
        """The client's name, stripped. Changes only through ``rename()``."""
        return self._name

    def rename(self, new_name: str) -> None:
        """Change the name, with the same validation as on construction.

        Raises:
            TypeError: If new_name is not a str.
            InvalidClientNameError: If new_name is empty after stripping or longer than
                100 characters. The current name is kept.
        """
        self._name = _validated_name(new_name)

    @override
    def __repr__(self) -> str: ...   # Client(id=UUID('…'), name='Ann Smith', status=ClientStatus.ACTIVE)

    @override
    def __str__(self) -> str: ...    # Ann Smith (ACTIVE, id 1b4e28ba-…)


def _validated_name(name: str) -> str:
    """Return the name stripped of surrounding whitespace, or raise if it is not acceptable."""
```

**Behaviour:**

- `_validated_name`, in this order:
  1. `if not isinstance(name, str)`: `TypeError(f"Client name must be a str, not {type(name).__name__}")`.
     Type hints aren't enforced at runtime, and a name will come from users (API, REPL), so the
     public entry points need this guard (lesson from CR 01 code review 2, N1). Both `__init__`
     and `rename` go through it.
  2. `stripped = name.strip()`. With no argument, `str.strip()` removes all Unicode whitespace
     (spaces, tabs, newlines, non-breaking spaces).
  3. `if not stripped`: `InvalidClientNameError("must not be empty")`. An empty string is
     falsy, which is the idiomatic check ([06 §9](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony)).
  4. `if len(stripped) > MAX_NAME_LENGTH`: `InvalidClientNameError(f"must be at most {MAX_NAME_LENGTH} characters")`.
  5. Return `stripped`.
- `__init__` validates the name **first**, so a bad name fails before any state is set.
- `rename` assigns only after `_validated_name` returns, so a failed rename leaves the old name
  in place. There's no partial update to undo. Renaming to the same name is allowed and changes
  nothing.
- `_validated_name` is a **private module-level function**, not a `@staticmethod`
  ([06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class)). It
  is the one place where the name rules live, used by both entry points.
- `__repr__`: `f"Client(id={self.id!r}, name={self.name!r}, status=ClientStatus.{self.status.name})"`.
  `repr(UUID)` gives `UUID('…')` and `!r` quotes the name, so the output is unambiguous even for
  names that contain spaces or quotes.
- `__str__`: `f"{self.name} ({self.status}, id {self.id})"`. A `StrEnum` member formats as its
  value (`ACTIVE`), and a `UUID` as its canonical hyphenated form.
- `==` / `hash`: not defined, so they are inherited from `object` (identity, Q6).

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | **Modified.** Add `InvalidClientNameError(reason)`. |
| `src/banking/client.py` | **New.** `MAX_NAME_LENGTH`, `ClientStatus`, `Client`, `_validated_name`. |
| `src/banking/__init__.py` | **Modified.** Re-export `Client`, `ClientStatus`, `InvalidClientNameError`; extend `__all__` (alphabetical, as now). |
| `tests/test_exceptions.py` | **Modified.** Add `InvalidClientNameError` to the hierarchy parametrization (with an id); add a message test. |
| `tests/test_client.py` | **New.** Tests for status, ID, name validation, rename, `__repr__` / `__str__`. |
| `tests/test_package.py` | **Modified.** Import the three new names; extend the exact `__all__` set. |
| `docs/project/architecture.md` | **Modified.** Status note: CR 01 and CR 02 are implemented. **Client** bullet: add the decisions settled here: `id` is a `Final` UUID, `status` is `ACTIVE`/`CLOSED` (with `ANONYMISED` from CR 15), the error message does not echo the name (Q1), the length is counted after stripping (Q2), `TypeError` for a non-`str` (Q7), and identity equality (Q6). No new page, so no footer changes. |
| `docs/python-guide/06-pythonic-practices.md` | **Modified** (plan review 1, S1), so the guide teaches with the real `Client`. **§2:** use `Client.name` (read-only `@property` backed by `_name`, changed through `rename()`, no setter) as the read-only property example, and `Client.status` as the "plain attribute, no property yet" example (CR 14 can add a property without changing readers). Move the guarded-balance example to `Account`, marked "(CR 03)", since `Client` holds no money. **§3:** add a short "value object vs entity" note: `Money` is a frozen dataclass (equal fields mean the same value), `Client` is a plain class with identity (a dataclass's generated `__eq__` would be wrong for it); mention in one sentence that `__slots__` fixes the attribute set and that a property name must not also appear in `__slots__`. Change the bullet "`Client` with its guarded balance" to `Account` (CR 03), and replace the `repr` example `Client(id=1, …)` with the real UUID form `Client(id=UUID('…'), name='Ann Smith', status=ClientStatus.ACTIVE)`. **§1:** replace the `_next_id()` naming example with `_validated_name()`, so the guide no longer hints at a counter. **§10:** next to "Class attributes vs instance attributes", add the class-level ID counter trap: `_next_id = 1` in the class body is hidden global state (order-dependent tests, duplicate IDs across processes); use `uuid4()`. Existing page, so no footer or index changes. |
| (follow-up for CR 03, not changed here) | Move the remaining `client.balance` / `Client.deposit` examples to `Account`: in `06-pythonic-practices.md` §7 and §9, `07-testing.md`, `08-async.md` and `09-fastapi.md`. Those examples need `Account` to exist to be accurate. The scribe records this in `notes.md` under Follow-ups. |

## Implementation steps

Each step: write the named tests, watch them fail, implement, and run `pytest`. Run `ruff check .`,
`ruff format --check .` and `mypy` after steps 3, 5 and 7 at least. Read the test-writing notes
below before step 3.

1. **Exception.** Tests: extend `test_banking_errors_derive_from_banking_error` with
   `InvalidClientNameError` (id `"invalid_client_name"`); add
   `test_invalid_client_name_error_message_names_reason`. Add the class to `exceptions.py`.
2. **`ClientStatus`.** Test: `test_client_status_has_exactly_active_and_closed` (compares
   `list(ClientStatus)` with `[ClientStatus.ACTIVE, ClientStatus.CLOSED]` and checks the values are
   `"ACTIVE"` / `"CLOSED"`). Create `client.py` with the enum only.
3. **Construction: ID, status, stripped name.** Tests: `test_new_client_gets_uuid4_id`,
   `test_two_clients_get_different_ids`, `test_new_client_is_active`,
   `test_client_name_is_stripped_of_surrounding_whitespace` (parametrized:
   `"Ann Smith"`, `"  Ann Smith  "`, `"\tAnn Smith\n"`, `" Ann Smith"`, all giving `"Ann Smith"`),
   `test_client_name_keeps_inner_whitespace` (`"Ann  Smith"` stays as it is, Q3),
   `test_clients_with_same_name_get_different_ids` (both constructions succeed; asserts
   `first.name == second.name` **and** `first.id != second.id`, so it proves the duplicate-name
   criterion and doesn't just repeat `test_two_clients_get_different_ids`). Implement
   `Client.__init__`, `name` and a `_validated_name` that only strips.
4. **Name validation.** Tests: `test_client_empty_or_blank_name_raises_invalid_client_name`
   (parametrized: `""`, `" "`, `"\t\n"`; `match=re.escape("Invalid client name: must not be empty")`),
   `test_client_name_longer_than_100_characters_raises_invalid_client_name` (`"a" * 101`, and
   `" " + "a" * 101 + " "`; `match=re.escape("Invalid client name: must be at most 100 characters")`),
   `test_client_name_of_exactly_100_characters_is_accepted` (parametrized: `"a" * 100`, and
   `" " + "a" * 100 + " "`, which proves the length is counted after stripping, Q2),
   `test_client_non_string_name_raises_type_error` (parametrized: `None`, `123`, `b"Ann"`;
   `match=re.escape("Client name must be a str")`). Complete `_validated_name`.
5. **Rename.** Tests: `test_rename_changes_name`, `test_rename_strips_surrounding_whitespace`,
   `test_rename_invalid_name_raises_invalid_client_name` (parametrized: `""`, `"   "`, `"a" * 101`;
   `match=re.escape("Invalid client name:")`, because the reason differs per case and is pinned
   exactly by the step 4 tests), `test_failed_rename_leaves_name_unchanged`,
   `test_rename_non_string_raises_type_error` (`match=re.escape("Client name must be a str")`),
   `test_name_cannot_be_assigned_directly` (assigning `client.name` raises `AttributeError`, so
   writes must go through `rename`). Implement `rename`.
6. **`__repr__` and `__str__`.** Tests: `test_repr_shows_id_name_and_status`
   (`repr(client) == f"Client(id={client.id!r}, name='Ann Smith', status=ClientStatus.ACTIVE)"`),
   `test_str_shows_name_status_and_id` (`str(client) == f"Ann Smith (ACTIVE, id {client.id})"`).
   Building the expected string from `client.id` is fine: the ID is random, and the f-string is
   the expected value, not test logic.
7. **Public API and docs.** Update `test_public_names_are_importable_from_package` (import the three
   names, extend the exact set), then `__init__.py`, then `architecture.md`, then
   `docs/python-guide/06-pythonic-practices.md` (§1, §2, §3, §10 as listed in Changes by file; keep
   the code examples consistent with the real `client.py`). Tell the scribe about the CR 03 guide
   follow-up. Final run: `pytest --cov=banking`, `ruff check .`, `ruff format --check .`, `mypy`.

Test-writing notes for the developer (lessons from CR 01):

- **mypy strict checks `tests/` too.** Tests that break the type contract on purpose need a
  **narrow** ignore with the error code and a reason, never a bare `# type: ignore`:
  - non-`str` name: annotate the parametrized value as `value: object`, then
    `Client(value)  # type: ignore[arg-type]  # runtime guard against untyped callers` (the same
    for `rename`);
  - `client.name = "Bob"  # type: ignore[misc]  # read-only property: writes go through rename()`.
    Plan review 1 confirmed these are the codes mypy reports. `warn_unused_ignores` (on in strict
    mode) fails on a wrong or unused ignore, so the code gets checked automatically.
- **`match=` is a regex search.** Wrap literal text in `re.escape(...)` (CR 01 code review 1, N4),
  and make it specific enough that an unrelated error can't pass: `match="str"` would match any
  message containing "str" (plan review 1, S3). For example:

  ```python
  with pytest.raises(TypeError, match=re.escape("Client name must be a str")):
      Client(value)  # type: ignore[arg-type]  # runtime guard against untyped callers
  ```

- **Use the literal `100` in tests**, not `MAX_NAME_LENGTH`. The test pins the CR's number, so
  changing the constant by mistake makes a test fail.
- `"a" * 101` inside a `parametrize` list is a value, not logic in the test.
- No fixture is needed: `Client("Ann Smith")` inline is clearer than a fixture
  ([07 §4](../../../python-guide/07-testing.md#4-fixtures), last rule). Tests stay synchronous ([07 §10](../../../python-guide/07-testing.md#10-async-tests)).
- Don't test that `id` can't be reassigned at runtime: it can (Q4). mypy enforces it, and a test
  would have to pin behaviour we don't promise.

## Test plan

All in `tests/test_client.py` unless noted.

| Acceptance criterion | Test(s) |
| --- | --- |
| A new `Client` gets a `uuid4` ID automatically; two clients never share an ID | `test_new_client_gets_uuid4_id` (`isinstance(client.id, UUID)` and `client.id.version == 4`), `test_two_clients_get_different_ids` |
| Name stripped of surrounding whitespace | `test_client_name_is_stripped_of_surrounding_whitespace`, `test_client_name_keeps_inner_whitespace` |
| Empty name or one longer than 100 characters raises `InvalidClientNameError` | `test_client_empty_or_blank_name_raises_invalid_client_name`, `test_client_name_longer_than_100_characters_raises_invalid_client_name`, boundary `test_client_name_of_exactly_100_characters_is_accepted`; (Q7) `test_client_non_string_name_raises_type_error`; `test_invalid_client_name_error_message_names_reason` and the extended `test_banking_errors_derive_from_banking_error` in `tests/test_exceptions.py` |
| Duplicate names are allowed | `test_clients_with_same_name_get_different_ids` (equal names, different IDs) |
| `rename(new_name)` applies the same validation and changes the name | `test_rename_changes_name`, `test_rename_strips_surrounding_whitespace`, `test_rename_invalid_name_raises_invalid_client_name`, `test_failed_rename_leaves_name_unchanged`, `test_rename_non_string_raises_type_error`, `test_name_cannot_be_assigned_directly` |
| `ClientStatus` enum (`ACTIVE`, `CLOSED`); new clients are `ACTIVE` | `test_client_status_has_exactly_active_and_closed`, `test_new_client_is_active` |
| `__repr__` and `__str__` are defined | `test_repr_shows_id_name_and_status`, `test_str_shows_name_status_and_id` |
| (Q10) Public names re-exported | `test_public_names_are_importable_from_package` in `tests/test_package.py` |

## Standards that apply

- [06 §2 Getters, setters and `@property`](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  a read-only property for `name` (it has an invariant), a plain attribute for `status`, no setter.
- [06 §3 Data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  "don't use a dataclass for objects that are mostly behaviour with protected state", plus
  hand-written `__repr__` / `__str__`.
- [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  `_validated_name` is a module function; no ID generator class or singleton.
- [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): `...Error` name
  under `BankingError`, a built-in `TypeError` for wrong types, `Raises:` docstrings.
- [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Final`, `@override`,
  `Enum` for the fixed set of statuses.
- [06 §10 Traps](../../../python-guide/06-pythonic-practices.md#10-common-traps): class attributes
  are shared state. That's the reason for having no class-level counter.
- [07 §5–§6](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises):
  `pytest.raises` with a precise `re.escape` pattern in `match=`, a no-side-effect check after a
  failed rename, parametrize with ids.
- CLAUDE.md "Documentation rules": a new design decision updates the matching guide page, and the
  guide explains concepts with this repo's real files (hence the 06 changes).

## Reasoning: why this approach

**A plain class, not a dataclass.** `Money` is a *value object*: two `Money`s with the same fields
are the same value, so the dataclass-generated `__eq__` / `__hash__` were exactly right. A
`Client` is an *entity*: two clients called "Ann Smith" are different people, and a client stays
the same client after a rename. The generated `__eq__` would compare names and statuses, which is
wrong for an entity. It would also make the class unhashable, because a dataclass with `eq=True`
that isn't frozen sets `__hash__ = None`. We'd have to switch the generated parts off
(`eq=False`) and then write `__init__` with validation, a property and `__repr__` by hand anyway.
Very little of the dataclass would be left, so a plain class says it more honestly. That's also
what [06 §3](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate)
advises for "behaviour with protected state". In Java terms: `Money` is a `record`, and `Client`
is a regular class with an identity.

**`__slots__`.** It fixes the attribute set (`_name`, `id`, `status`). A typo such as
`client.stauts = ...` then raises `AttributeError` instead of quietly creating a new attribute,
which is a common Python trap that Java's compiler never lets happen. It also saves memory, which
matters little here. It's the hand-written version of the dataclass `slots=True` used for `Money`.
`name` is deliberately **not** in `__slots__`: it is a class-level `property` that reads `_name`,
and a slot with the same name would conflict with it (`ValueError` at class creation).

**IDs from `uuid4()`, no counter.** The Java reflex is `private static int nextId = 1;`. In Python,
the equivalent class attribute is **hidden global state**: every `Client` in the process shares it,
tests depend on the order they run in (the third test sees ID 3 only if two clients were created
before it), and two processes (or the SQLite database later) would hand out the same numbers.
`uuid4()` is 122 random bits from a cryptographically secure source
([Python docs, `uuid4`](https://docs.python.org/3/library/uuid.html#uuid.uuid4)), so IDs are
unique without coordination, and they can't be guessed or enumerated, which matters for the API's
"not yours == not found" rule. Time-ordered `uuid7()` would sort better in a database index, but it
was added only in Python 3.14 ([same page](https://docs.python.org/3/library/uuid.html#uuid.uuid7))
and our minimum is 3.12. The CR also asks for `uuid4`.

**Three attributes, three choices: this is the "when *not* to use a property" lesson.**

- **`name` is a read-only `@property`** backed by `_name`, because it has an **invariant**: it must
  always be stripped, non-empty and at most 100 characters. If `name` were a plain attribute,
  `client.name = ""` would bypass the rule. Writes go through `rename()`.
- **`rename()` is a method, not a `@name.setter`.** A validating setter would work
  (`client.name = "Bob"` would run the checks), and some Python code does it that way. We don't,
  because: the CR names the operation `rename`; renaming is a *domain action* that an admin
  performs (CR 05 calls it from `Bank.rename_client`, and CR 13 audits it), and an explicit verb
  makes that visible where it's called; and an assignment that can raise a domain error surprises
  readers, because `x.attr = value` looks like it can't fail. So the property here is read-only,
  as [06 §2](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property) says:
  "don't add a setter unless outside code genuinely needs to assign".
- **`id` is a plain attribute marked `Final`**, not a property. A read-only property whose only
  job is to stop reassignment is a Java getter in disguise: two extra methods' worth of code to
  protect a value that our own code never reassigns. `self.id: Final[UUID] = uuid4()` documents
  "set once, in `__init__`", and mypy (strict, in CI) rejects any reassignment
  ([mypy docs, final attributes](https://mypy.readthedocs.io/en/stable/final_attrs.html)). It's
  the closest Python gets to a Java `final` field, including the rule that only the constructor
  may set it (which is why Q11's future ID parameter has to live on `__init__`). The difference:
  Java enforces `final` at compile time *and* in the JVM, while Python's `Final` exists only for
  the type checker. That's acceptable here, because reassigning an ID is a programming error, not
  untrusted input. Untrusted input gets runtime guards (see the name's `TypeError`).
- **`status` is a plain attribute**, because no rule governs it yet. In Java you would add
  `getStatus()` now "in case". In Python, CR 14 can turn `status` into a read-only property when
  it adds `close()`, and every `client.status` read keeps working unchanged. That's exactly why
  Python doesn't need accessors up front.

**Validation in `__init__`, through one helper.** An object that exists is valid: there is no
`Client` with an empty name, ever, so no other code has to check. Java does the same in its
constructor. Both entry points (`__init__`, `rename`) call `_validated_name`, so the rules can't
drift apart. The helper *returns* the cleaned name instead of only checking it ("parse, don't
validate"), so the caller can't forget to strip. Validation runs before any assignment, so a
failed `rename` needs no rollback.

**`TypeError` for a non-`str` name.** mypy stops `Client(None)` in our code, but the name will come
from outside (JSON in CR 09, a REPL), and hints aren't checked at runtime. Without a guard, `None`
fails with `AttributeError: 'NoneType' object has no attribute 'strip'`, which says nothing about
client names. It's the same pattern as `Money`'s `Decimal` check and `Money.parse`'s `str` check.

**The error message doesn't echo the name (Q1).** This breaks symmetry with `InvalidAmountError`
on purpose. Amounts aren't personal, but names are: CR 15 exists to erase them, and an error
message is exactly the kind of text that gets copied into logs that are never anonymised. The
`reason` attribute still gives the API layer (CR 09) a structured field.

**Identity equality (Q6).** In Java you'd likely override `equals`/`hashCode` on the ID. Here
nothing needs it yet: CR 04's in-memory repositories store and return the same object, and tests
can say `is`. Defining `__eq__` would also require keeping `__hash__` consistent, which is easy to
get wrong. CR 16 can revisit this when copies loaded from SQLite appear.

**Guide update now, balance examples later (S1).** The python-guide is how the owner learns, and
it currently teaches with an imaginary `Client` that has an int ID, a `_next_id()` helper and a
balance. Leaving `id=1` in the §3 `repr` example would quietly teach the counter pattern this CR
forbids, so the parts of 06 that are about *this CR's* concepts (properties, value object vs
entity, the counter trap) change now. The balance examples in 06 §7/§9, 07, 08 and 09 are about
money moving, which belongs to `Account`; rewriting them before `Account` exists would mean
inventing its API ahead of CR 03's plan. So they move in CR 03, recorded as a follow-up.

**Proportionality.** No `close()` (CR 14), no `ANONYMISED` (CR 15), no ID parameter on `__init__`
(CR 16), no `from_dict`. Each arrives with the CR that needs it.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| `@dataclass(eq=False, slots=True)` for `Client` | Generated `__init__`, `__slots__` | Needs `field(init=False, default_factory=uuid4)` for `id`, a private `_name` field with a public property on top (awkward in a dataclass), and a hand-written `__repr__` anyway | Little generated code would survive; a plain class is clearer (06 §3) |
| Class-level counter (`_next_id = 1`) | Short, readable IDs | Hidden global state; tests depend on order; not unique across processes or after restart | Forbidden by the CR and architecture |
| `itertools.count()` at module level | Thread-safe, idiomatic counter | Still global state, with the same problems | Same as above |
| `uuid7()` | Time-ordered, good for DB indexes | Python 3.14+ only; the CR asks for `uuid4` | Minimum version is 3.12 |
| Read-only `@property` for `id` | Enforced at runtime too | Extra code that acts as a getter for a value nothing reassigns; mypy already guards it | `Final` is enough for a programming error; owner can choose this instead (Q4) |
| `@name.setter` with validation instead of `rename()` | `client.name = x` reads naturally | Hides a domain action behind assignment; an assignment that raises domain errors surprises readers; the CR says `rename` | See Reasoning |
| Plain public `name` attribute | Least code | `client.name = ""` bypasses validation | The name has an invariant, so it needs a property |
| Read-only `@property` for `status` now | Consistent with `name` | A getter for a value with no rules yet; CR 14 can add it without breaking callers | The "when not to use a property" lesson (Q5) |
| `ClientStatus(Enum)` with `auto()` | Plain enum | Doesn't format as text; inconsistent with `Currency` | `StrEnum` is consistent and JSON-friendly (Q8) |
| Validation as `@staticmethod` on `Client` | Close to the class | 06 §4: a module function is the Python equivalent | Module-level `_validated_name` |
| `InvalidClientNameError(name, reason)` echoing the name | Matches `InvalidAmountError` | Personal data and unbounded length in messages and logs | Q1 |
| `ValueError` (built-in) for a bad name | No new class | The CR asks for `InvalidClientNameError`; callers can't catch "any banking error" | Custom exception under `BankingError` |
| ID-based `__eq__` / `__hash__` | Matches the Java entity habit | Nothing needs it yet; must keep `__hash__` consistent | Identity is enough until CR 16 (Q6) |
| `@classmethod restore(id, name)` that assigns `id` after construction (for CR 16) | Keeps `__init__` simple | mypy rejects assigning a `Final` attribute outside `__init__` | Q11: CR 16 adds a keyword-only `id` parameter to `__init__` instead |
| Rewrite every `client.balance` guide example now | Guide fully consistent at once | Would invent `Account`'s API before CR 03 plans it | 06 §1/§2/§3/§10 now; the rest is a CR 03 follow-up |

## Risks

- **`Final` isn't enforced at runtime.** `client.id = ...` would work in untyped code. Guarded by
  mypy strict in CI on `src/` and `tests/`. If the owner wants runtime enforcement, a read-only
  property is a two-line change (Q4).
- **`status` is writable by anyone until CR 14.** No code in CRs 03 to 13 has a reason to write
  it; code review would catch it, and CR 14 turns it into a property.
- **UUID collisions.** In theory possible; with 122 random bits, the chance is negligible for any
  realistic number of clients. The test proves two clients differ, not that collisions are
  impossible (no test can).
- **Unicode surprises in names.** `len()` counts code points, so a name with combining characters
  or emoji may look shorter than its length. Accepted for this CR (Q2); control characters are a
  CR 09 follow-up (Q3).
- **Personal data in `repr`.** `repr(client)` shows the name, so it can appear in tracebacks and
  logs. That's needed for debugging and accepted; CR 15 anonymises stored names, and the
  exception message deliberately leaves the name out (Q1).
- **mypy and `Final` with `__slots__`: verified in plan review 1.** The combination works under
  mypy strict and at runtime (slots active, reassignment of `id` rejected by mypy, the planned
  `ignore` codes correct). Risk closed.
- **Guide temporarily mixed until CR 03.** After this CR, 06 §7/§9, 07, 08 and 09 still show
  `client.balance`. Tracked as a CR 03 follow-up.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. |
| 2 | [Plan review 1](reviews/plan-review-1.md) | S1: added `docs/python-guide/06-pythonic-practices.md` (§1 `_next_id()` example, §2 `Client.name` / `rename()` / `status` examples with balance moved to `Account` (CR 03), §3 value object vs entity note and UUID `repr`, §10 class-level ID counter trap) to Changes by file and step 7, plus a CR 03 follow-up for the remaining `client.balance` examples (06 §7/§9, 07, 08, 09); new Reasoning paragraph and alternative. S2: Q11 reworded: `Final` can only be set in `__init__`, so CR 16 adds a keyword-only `id: UUID \| None = None` to `__init__`; Reasoning and Alternatives updated. S3: precise `re.escape` patterns for the `TypeError` tests and the rename tests. N4: duplicate-names test asserts equal names and different IDs. `Final` / `__slots__` risk marked verified. N2: one sentence on `name` not being in `__slots__`. Status back to Draft. |
