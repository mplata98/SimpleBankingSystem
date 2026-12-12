# Plan review

**Feature:** 001-money-and-currencies
**Reviewed:** `request.md` and `plan.md` (revision 1). Checked against `CLAUDE.md`, `docs/project/architecture.md`, `pyproject.toml`, the current `src/banking/__init__.py` and `tests/test_package.py`, and guide pages 06 and 07.
**Spot checks:** I ran the key claims in a throwaway script outside the repo, using the project venv's Python and mypy --strict. They all hold:
- the hand-written `__repr__` survives `@dataclass(frozen=True, slots=True)`
- `f"{Decimal('1E+2'):.2f}"` gives `100.00`
- `Decimal("10.500").as_tuple().exponent` is `-3`
- `hash` is equal across scales (`10.5` and `10.50`)
- `f"{Currency.USD}"` gives `USD`
- returning `NotImplemented` from `__add__` / `__lt__` passes mypy --strict

This is a strong plan:
- Every acceptance criterion is mapped to named tests.
- The domain stays synchronous with no framework imports.
- The open questions have sensible defaults and the reasons are written down.
- The Java comparisons (record, `BigDecimal.equals`, static factory) are accurate and useful for learning.

There are no blocking problems. The findings below are mostly about the tooling, which the plan does not yet allow for: **mypy also checks the tests** (`files = ["src", "tests", "scripts"]`, strict), and coverage counts branches.

---

## Must fix

None.

I checked for secrets and private information in the feature folder (paths, names, emails, keys) and found none.

---

## Should fix

### S1. Tests that pass wrong types on purpose will fail mypy --strict

**Where:** Implementation steps 3 and 6, and "Test-writing notes".

**What is wrong:** `pyproject.toml` runs mypy in strict mode on `tests/` too (07, checklist: "tests are type-checked too"). Several planned tests pass wrong types on purpose. I checked each one with mypy --strict:

| Planned test | mypy error |
| --- | --- |
| `test_money_non_decimal_amount_raises_type_error` (`Money(value, Currency.USD)` with `value: object`) | `[arg-type]` |
| `test_money_plain_string_currency_raises_type_error` (`Money(Decimal("1"), "USD")`) | `[arg-type]` |
| `test_add_or_subtract_non_money_raises_type_error` (`money + 1`) | `[operator]` |
| `test_money_is_immutable` (`money.amount = Decimal("2")`) | `Property "amount" ... is read-only [misc]` |

The plan says to run mypy at steps 3, 7 and 9, so the developer will hit these errors and has no guidance on how to handle them.

**Standard:** 06 §8 ("DON'T use `Any` to silence mypy. If you must, leave a comment saying why") and 07, checklist.

**Fix (wording to add to the test notes):**

> Tests that deliberately break the type contract silence mypy with a **narrow** ignore and a reason:
> ```python
> with pytest.raises(TypeError):
>     Money(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard against untyped callers
> ```
> Use the exact error code (`arg-type`, `operator`, `misc`), never a bare `# type: ignore`.
> For the operator tests, parametrizing over `operator.add` etc. typed as `Callable[[Any, Any], object]`
> needs no ignore at all.

**Why:** mypy stops the wrong call statically, but these tests check the *runtime* guard. A narrow, commented ignore is the honest way to say "this is deliberate". A bare `# type: ignore` would also hide real mistakes on that line. See the [mypy docs on error codes](https://mypy.readthedocs.io/en/stable/error_codes.html).

### S2. No test covers the `NotImplemented` branch of the four comparison methods

**Where:** Step 6 (`test_add_or_subtract_non_money_raises_type_error`) and step 7.

**What is wrong:** The test plan checks the `isinstance(other, Money)` guard only for `+` and `-`. `__lt__`, `__le__`, `__gt__` and `__ge__` each have the same `return NotImplemented` line. No test runs those lines, and `branch = true` in coverage will report them as missing. In this small module that is four of roughly 40 statements.

**Standard:** 07 §8 (test public behaviour and boundaries), 07 §9 (aim for full coverage of `src/banking/`), 07 §6 (parametrize).

**Fix:** Widen the test to all six operators.

```python
@pytest.mark.parametrize(
    "op",
    [operator.add, operator.sub, operator.lt, operator.le, operator.gt, operator.ge],
    ids=["add", "sub", "lt", "le", "gt", "ge"],
)
def test_operations_with_non_money_raise_type_error(op: Callable[[Any, Any], object]) -> None:
    with pytest.raises(TypeError):
        op(usd("1.00"), 1)
```

**Why:** With an `int` on the right, Python first calls `Money.__lt__`, which returns `NotImplemented`. It then tries the reflected `int.__gt__`, which also declines, and finally raises `TypeError`. Pinning this for all six operators documents the protocol and closes the coverage gap. See the [Python data model: `NotImplemented`](https://docs.python.org/3/library/constants.html#NotImplemented).

### S3. The "stored exactly, never normalised" test can't detect normalisation

**Where:** Test plan, row "never rounded": "covered by `test_money_with_valid_amount_keeps_amount_and_currency` (stored amount equals the input exactly)".

**What is wrong:** `Decimal` equality ignores scale, as the plan itself explains: `Decimal("10.5") == Decimal("10.50")`. So `assert money.amount == Decimal("10.5")` still passes if a later change quantizes the amount to `10.50`. The test claims more than it checks.

**Standard:** 07 §8 (test observable behaviour); this is also the plan's own design rule ("stored exactly as given").

**Fix:** Compare the representation, not the value.

```python
assert money.amount.as_tuple() == Decimal("10.5").as_tuple()   # or: repr(money.amount) == "Decimal('10.5')"
```

**Why:** `as_tuple()` exposes `(sign, digits, exponent)`, so a change in scale makes the test fail. This is the one place where Python's value-based Decimal equality, which is friendlier than Java's here, works against you.

---

## Nice to know

### N1. `require_positive` message: the example in the plan doesn't match the code

**Where:** Design, "Example messages" (`Invalid amount 0.00: must be positive`) and the `require_positive` bullet.

`InvalidAmountError(money.amount, ...)` formats the raw Decimal with `!s`. For `Decimal("0")` the message is `Invalid amount 0: must be positive`, not `0.00`, and it never names the currency. Two options:
- Fix the example in the plan.
- Pass `str(money)` (gives `Invalid amount 0.00 USD: must be positive`). The `amount: Decimal | str` parameter already accepts it.

Either is fine; keep the tests' `match=` patterns consistent with whichever you choose. Likewise, `-0` passes construction and `__str__` shows it as `-0.00 USD`. That is harmless and needs no test.

### N2. `TypeError` for floats (Q3) and the API layer

The default is sound: a float is a programming error, and 06 §7 prefers built-ins that fit exactly. One consequence for CR 09: `api/errors.py` maps only `BankingError` subclasses, so a float reaching `Money` would come back as an HTTP 500. That won't happen if the Pydantic schemas declare money as `Decimal` parsed from a JSON *string* (as architecture.md requires). Worth a line in the CR 09 plan, not here.

### N3. The `TYPE_CHECKING` import cycle

The approach is correct and `if TYPE_CHECKING:` is already excluded from coverage. A simpler alternative would type the parameters as `str`, since a `StrEnum` *is* a `str`. That removes the cycle but loses precision. The plan's choice teaches a real-world pattern, so keep it. Ruff (target py312) will not flag the quoted `"Currency"` / `"Money"` under UP037: the quotes are needed because Python 3.12 evaluates annotations when the function is defined. Background: [PEP 563](https://peps.python.org/pep-0563/) / [PEP 649](https://peps.python.org/pep-0649/).

### N4. Learning-guide pages

The CR's learning goals include operator overloading and `NotImplemented`, and the plan introduces two more teachable patterns: `TYPE_CHECKING` cycle breaking and `@classmethod` parse constructors. Guide 06 covers only the last one. `CLAUDE.md` says to update the matching page when a convention is adopted, so consider a short "Operator overloading" subsection in 06 (or a follow-up docs task). Separately, the 06 §4 example `format_amount` uses `:,.2f` (thousands separators), while Q9 decides "no separators". That example is illustrative, so no change is required, but a reader may notice the inconsistency.

### N5. Architecture status note and links

When step 9 edits the status note at the top of `architecture.md`, also point it at `features/README.md`. CR 01 no longer lives in `inbox/` (the inbox README table still lists it, which is fine as a version-1.0.0 index). Separately, the moved `request.md` contains `[requirements.md](../requirements.md)`, which no longer resolves from its new folder. The CR must not be rewritten, so just note it in `notes.md`. Feature records are exempt from the footer rule but not from working links.

### N6. Step 5 tests pass on day one

The plan already notes that 07 §8 says "don't test that dataclass generates `__eq__`" and argues for keeping the tests. I agree: they pin the Q1 decision and the scale-insensitive equality, which differs from Java. These are not tests of the standard library.

### N7. Small typing detail

`__add__(self, other: "Money") -> "Money"` is right. Don't be tempted to use `Self` for `other`: `Self` would mean "the same subclass as `self`", which is stricter than needed. For the return type `Self` would be possible, but the method builds `Money(...)` directly, so `"Money"` is the accurate type. `Money.parse` returning `Self` via `cls(...)` is correct.

---

## Verdict

**approved with changes**

Before the owner approves, add S1 (mypy ignore guidance for the deliberately mistyped tests) and S2 (non-Money operand test for all six operators) to the plan. S3 is a one-line tweak to the test plan. The Nice-to-know items are optional.
