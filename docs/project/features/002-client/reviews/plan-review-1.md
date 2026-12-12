# Plan review

**Feature:** `docs/project/features/002-client/` (CR-002 Client), plan revision 1
**Reviewed against:** `request.md`, `docs/project/architecture.md`, `CLAUDE.md`, `docs/python-guide/06-pythonic-practices.md`, `07-testing.md`, and the current code on `feature/002-client` (`src/banking/exceptions.py`, `money.py`, `__init__.py`, `tests/test_package.py`, `tests/test_exceptions.py`, `pyproject.toml`).

## Summary

This is a strong plan. Every acceptance criterion maps to at least one named test. The layering is correct: `client.py` is synchronous and uses only the standard library plus `banking.exceptions`. The design choices are each argued against alternatives: a plain class rather than a dataclass (entity vs value object), no class-level counter, a read-only `name` property, a `rename()` verb instead of a setter, a plain `status` attribute, and `Final` for `id`. Two things need changing, and neither is a blocker. The python-guide examples now contradict the real `Client`. And one forward-looking claim (Q11, a CR 16 classmethod) does not work with `Final`. I checked this with mypy.

## Verification of the architect's flagged risk: `self.id: Final[UUID] = uuid4()` with `__slots__`

**Result: it works under mypy --strict and at runtime. The risk can be closed.**

I wrote a throwaway copy of the planned `Client` in the session scratchpad, outside the repo. I ran it with the project's `.venv` (Python 3.14.10, mypy 2.4.1, `--strict --python-version 3.12`):

| Check | Result |
| --- | --- |
| mypy --strict on the planned class (`__slots__ = ("_name", "id", "status")`, `self.id: Final[UUID] = uuid4()` in `__init__`, `@override` on `__repr__`/`__str__`, `isinstance` guard on a `str`-typed param) | `Success: no issues found` |
| `client.id = uuid4()` from outside | `error: Cannot assign to final attribute "id"  [misc]` (enforced as the plan says) |
| `client.name = "Bob"` | `error: Property "name" defined in "Client" is read-only  [misc]`. So the planned `# type: ignore[misc]` code is correct. |
| `Client(value)` with `value: object` | Needs `# type: ignore[arg-type]`. With that code, mypy reports no "unused ignore", so the planned code is correct. |
| `client.status = ClientStatus.CLOSED` | Accepted: mypy infers `status: ClientStatus`, not a `Literal`, so CR 14 can write it |
| Runtime: construction, `repr`, `str` | `Client(id=UUID('…'), name='Ann Smith', status=ClientStatus.ACTIVE)` and `Ann Smith (ACTIVE, id …)`, exactly as in Q9 |
| Runtime: `hasattr(c, "__dict__")` | `False`, so the slots are active |
| Runtime: typo `c.stauts = …` | `AttributeError: 'Client' object has no attribute 'stauts' and no __dict__ for setting new attributes` (the `__slots__` reasoning holds) |
| Runtime: `c.name = "Bob"` | `AttributeError: property 'name' of 'Client' object has no setter` |
| pytest on the two "deliberately wrong type" tests with their narrow ignores | 4 passed; mypy clean |

Why this works: `Final` is purely a type-checker concept. At runtime, `self.id: Final[UUID] = …` is an ordinary assignment into the `id` slot. On 3.12 the annotation on an attribute target is evaluated and then discarded (PEP 526). `Final[UUID]` is a valid runtime expression, so nothing fails. mypy allows a `Final` declaration in `__init__` as long as the class body does not declare `id` too. With `__slots__` it doesn't: the tuple holds strings, not annotations.

The local interpreter is 3.14, and no 3.12 binary is available, so the runtime check ran on 3.14. mypy ran with `--python-version 3.12`. CI covers the 3.12 runtime.

**Suggested plan change:** in Risks, replace the "mypy and `Final` with `__slots__`" bullet with "Verified in plan review 1: works under mypy strict and at runtime."

---

## Must fix

None.

## Should fix

### S1. The python-guide examples contradict the `Client` this CR introduces
**Location:** plan "Changes by file" (only `architecture.md` is listed). The stale examples are in `docs/python-guide/06-pythonic-practices.md`, lines ~64–82 (§2), ~127 (§3 `__repr__` example) and line 126 area (§3 "`Client` with its guarded balance"). Also `07-testing.md` lines 66–140, `08-async.md` line 158 and `09-fastapi.md` lines 69–74.
**What's wrong:** the guide teaches with a `Client` that holds a `_balance`, has `deposit()`, and has an int ID: `Client(id=1, name='Ann', …)`, `_next_id()`. After this CR the real `Client` has a UUID, holds no money, and must not use a counter. CLAUDE.md says the guide explains concepts "using this repo's real files" and that a new design decision means updating "the matching page". `id=1` in the §3 `repr` example quietly suggests the counter pattern this CR forbids. The CR's learning goals (classes vs dataclasses, `uuid`, avoiding class-level counters, when *not* to use a property) are guide material. The plan only records them in `architecture.md`.
**Standard:** CLAUDE.md "Documentation rules".
**Fix (add to Changes by file and to step 7):**

| File | Change |
| --- | --- |
| `docs/python-guide/06-pythonic-practices.md` | §2: use the real `Client.name` (read-only property + `rename()`) as the "read-only property" example, and add `status` as the "plain attribute, no property yet" example. Move the balance example to `Account` or mark it "(CR 03)". §3: add a short "value object vs entity" note (`Money` is a dataclass, `Client` a plain class) and update the `repr` example to a UUID. §10: add "a class-level ID counter is hidden global state; use `uuid4()`" next to the existing class-attribute trap. |
| (follow-up for CR 03) | Move the remaining `client.balance` examples in `07-testing.md`, `08-async.md` and `09-fastapi.md` to `Account`. Record this in notes.md Follow-ups. |

**Why:** the owner learns from the guide. If it contradicts the code it is supposed to explain, it teaches the Java habits this CR removes.

### S2. Q11 / Reasoning: "CR 16 can add a `@classmethod` alternative constructor" doesn't work with `Final`
**Location:** plan Q11 and "Proportionality".
**What's wrong:** a classmethod that rebuilds a stored client has to set `id` after construction, and mypy rejects that. I checked:

```python
@classmethod
def restore(cls, id_: UUID, name: str) -> Self:
    client = cls(name)
    client.id = id_          # mypy: Cannot assign to final attribute "id"  [misc]
    return client
```

`Final` attributes may only be assigned in `__init__`. That is the whole point of `Final`, and it is also what makes it the closest thing to Java's `final` field. Java has the same rule: a `final` field can only be set in a constructor.
**Standard:** 06 §8 Typing (`Final`).
**Fix (wording in Q11):**
> **No.** The CR says the ID is generated automatically. Because `id` is `Final`, it can only be set in `__init__`, so CR 16 (SQLite) will add a keyword-only `id: UUID | None = None` parameter to `__init__` (default: `uuid4()`), possibly wrapped by a `@classmethod` that calls it. It cannot use a classmethod that assigns `id` afterwards.

**Why:** the decision (no ID parameter now) is right. But the plan is the record future CRs read, and it should not promise a route that the type checker will refuse.

### S3. Make the `match=` patterns in the `TypeError` and rename tests specific
**Location:** step 4 `test_client_non_string_name_raises_type_error` (`match="str"`) and step 5 `test_rename_invalid_name_raises_invalid_client_name` / `test_rename_non_string_raises_type_error` (no `match` given).
**What's wrong:** `match="str"` is a regex *search*, so it passes for any message that contains "str" anywhere, including an unrelated `TypeError` from inside `str.strip`. The rename tests don't say what they match on, so they could pass on the wrong error message.
**Standard:** 07 §5 (`pytest.raises` with a precise `match`, using `re.escape` for literal text).
**Fix:**

```python
with pytest.raises(TypeError, match=re.escape("Client name must be a str")):
    Client(value)  # type: ignore[arg-type]  # runtime guard against untyped callers
```

Use the same pattern for rename: `match=re.escape("Invalid client name:")` for the parametrized invalid names (the reasons differ per case), and the `TypeError` text above for non-str.
**Why:** `match` is how a test shows it failed for the *intended* reason. A loose pattern is close to having no assertion at all.

## Nice to know

### N1. `Final` vs read-only property is a real trade-off, and the plan argues it well
Java enforces `final` at compile time *and* in the JVM. Python's `Final` lives only in mypy (see the [mypy docs on final attributes](https://mypy.readthedocs.io/en/stable/final_attrs.html)). The plan's line is the useful one: protect against *untrusted input* at runtime (the `TypeError` guard on the name), and protect against *programming errors* with the type checker (`Final` on `id`). Since mypy strict runs on `src/` and `tests/` in CI, this is sound. The plan is also right not to write a test that `id` can't be reassigned, because it can be at runtime.

### N2. `__slots__` + `@property` + `Final`: how the pieces fit
`__slots__ = ("_name", "id", "status")` creates three descriptors on the class. `name` is a separate class-level `property` descriptor that reads `_name`. It must **not** appear in `__slots__`: a slot named `name` would conflict with the property, and Python raises `ValueError: 'name' in __slots__ conflicts with class variable` at class creation. The plan gets this right. Worth a sentence in the guide's §3 note (S1) for the owner, since Java has no equivalent of "the attribute set is declared at runtime".

### N3. `__repr__` hard-codes `ClientStatus.`
`status=ClientStatus.{self.status.name}` is fine and gives the clean format in Q9. `{self.status!r}` would print `<ClientStatus.ACTIVE: 'ACTIVE'>`, which is less readable, so the plan's choice is better. One alternative that survives a rename of the enum class is `f"{type(self.status).__name__}.{self.status.name}"`. That isn't needed here; it's mentioned only so the owner knows why the plan didn't use `!r`.

### N4. The duplicate-names test can say more
`test_clients_with_same_name_get_different_ids` could assert all three facts the criterion implies: both constructions succeed, `first.name == second.name`, and `first.id != second.id`. Without the name assertion it overlaps with `test_two_clients_get_different_ids`.

### N5. The exception's custom `__init__` and pickling (existing pattern, no action)
`InvalidClientNameError(reason)` passes a *formatted* message to `super().__init__`, so `self.args == ("Invalid client name: …",)`. Unpickling calls `cls(*args)` and would prefix the message twice. `InvalidAmountError` already has the same quirk (unpickling it raises a `TypeError` instead). Nothing in this project pickles exceptions, so ignore it for now. It is worth knowing if exceptions ever cross a process boundary.

### N6. Identity equality matches the Java default
Not defining `__eq__` keeps `object.__eq__`/`__hash__`, like Java's default `equals`/`hashCode`. Defining `__eq__` without `__hash__` would make the class unhashable, because Python sets `__hash__ = None`. That's the trap the plan avoids by deferring this to CR 16. Correct call.

---

## Checklist

- **Completeness:** all 6 acceptance criteria are mapped to tests (Test plan table). The boundary (100 accepted, 101 rejected, both counted after stripping) and the failed-rename no-side-effect check are covered. The exceptions hierarchy and package `__all__` tests are extended. OK.
- **Architecture:** sync domain only; no repository, service or API changes; `client.py` doesn't import `fastapi` or `pydantic`. Uses `uuid4` with no counter, as architecture.md requires. The architecture.md update is listed. OK.
- **Standards:** no getters or setters, a read-only property only where there is an invariant, a custom exception under `BankingError`, `TypeError` for wrong types (consistent with `Money`), a `StrEnum` consistent with `Currency`, `Final` and `@override`, a module-level private helper instead of a `@staticmethod`, and `Raises:` docstrings. No `Decimal`, Protocols or locks are needed in this CR. OK.
- **Steps:** 7 small steps, each test-first. Exports and docs are in step 7. Missing: the python-guide update (S1).
- **Risks / open questions:** realistic (Unicode length, PII in `repr`, `Final` not enforced at runtime). The defaults are sensible. Q1 (keeping the name out of error messages) is a good privacy call. Q11's wording needs S2.
- **Secrets / private info:** none found in `request.md` or `plan.md`. The UUIDs in the plan are example values.

## Verdict

**approved with changes.** Apply S1–S3. They are documentation and test-wording changes and need no design rework. Also update the `Final`/`__slots__` risk bullet to "verified".
