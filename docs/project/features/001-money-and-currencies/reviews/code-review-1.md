# Code review

**Feature:** `docs/project/features/001-money-and-currencies/` (CR 01: money and currencies)
**Branch:** `feature/001-money-and-currencies`, uncommitted working tree compared with `main`
**Reviewed against:** `request.md`, `plan.md` (revision 2, Approved), `CLAUDE.md`, python-guide pages 06 and 07

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 71 passed. Coverage is 100%: 90 statements and 24 branches, none missed |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 14 files already formatted |
| `mypy` (strict) | Success: no issues found in 7 source files |
| Secrets / private info (personal names, local paths, emails, keys) in `src/`, `tests/`, `docs/` | None found |

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| `Currency` is a `StrEnum` with exactly USD, EUR, PLN | yes (`money.py:14-20`) | `test_currency_has_exactly_usd_eur_pln`, `test_currency_is_str_enum_formatting_as_its_code` |
| `Money` is a frozen dataclass with `amount: Decimal` and `currency: Currency` | yes (`money.py:23-36`, `frozen=True, slots=True`) | `test_money_is_immutable`, `test_money_with_valid_amount_keeps_amount_and_currency` |
| `+`, `-` and comparisons within one currency | yes | add, subtract and compare tests; the `NotImplemented` path is tested for all six operators |
| Mixing currencies raises `CurrencyMismatchError` | yes (`==` is the exception, plan Q1) | `test_mixing_currencies_in_arithmetic_or_ordering_raises_currency_mismatch` |
| More than 2 decimals is rejected, never rounded | yes (exponent check) | decimal-places tests, plus the `as_tuple()` check that the amount is stored unchanged |
| `float` is rejected | yes in the constructor, but **not in `Money.parse`** (see S1) | `test_money_non_decimal_amount_raises_type_error` |
| Positive-amount helper | yes (`require_positive`) | two `require_positive` tests |
| `BankingError`, `InvalidAmountError`, `CurrencyMismatchError` with clear messages | yes | `tests/test_exceptions.py` |
| `__repr__` / `__str__` in the CR's format | yes | exact-string tests |

The implementation follows the plan closely. All 9 steps are done and the code matches the design section almost line for line.

---

## Must fix

None. All checks pass, every acceptance criterion is implemented and tested, the layering is respected (only synchronous domain code, and no `fastapi`/`pydantic` imports), and no secrets or private information were found.

---

## Should fix

### S1. `Money.parse` silently accepts a `float` at runtime
**Location:** `src/banking/money.py:58-70` (`Money.parse`). Tests in `tests/test_money.py`, `Money.parse` section.

**What is wrong:** `Decimal(amount)` accepts more than `str`. It also takes `float`, `int`, `Decimal` and tuples, and for a float it raises no `InvalidOperation`. I checked this in the venv:

```text
Money.parse(10.5, Currency.USD)  -> Money(Decimal('10.5'), Currency.USD)       # accepted
Money.parse(0.1, Currency.USD)   -> InvalidAmountError: Invalid amount
    0.1000000000000000055511151231257827021181583404541015625: more than 2 decimal places
```

So an untyped caller (a JSON payload, a REPL, a future script) can get a float into `Money` through the alternative constructor. The constructor itself blocks exactly that. When the float can't be represented exactly in binary, the error message is confusing. This contradicts the plan's own reasoning ("A JSON parser, a test or a REPL session can still pass `10.5`. The CR explicitly wants floats rejected at runtime") and weakens the criterion "float amounts are rejected (only `Decimal`, or a string parsed into `Decimal`)". mypy catches it only for typed callers.

**Standard:** 06 §7 (exceptions: fail loudly with a clear error) and 06 §10 (floats for money). It is also the same runtime-guard principle the plan applies in `__post_init__`.

**Fix:**
```python
@classmethod
def parse(cls, amount: str, currency: Currency) -> Self:
    if not isinstance(amount, str):
        raise TypeError(f"Money.parse expects text, not {type(amount).__name__}")
    try:
        decimal_amount = Decimal(amount)
    ...
```
and a test:
```python
@pytest.mark.parametrize("value", [10.5, 10, Decimal("10.50")], ids=["float", "int", "decimal"])
def test_parse_non_string_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match="text"):
        Money.parse(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard for untyped callers
```

**Why:** in Python, type hints are documentation plus a static check. They are never enforced at runtime, unlike Java's compiled signatures. A public entry point that exists to accept user input should guard its type at runtime, the same way the constructor does. Otherwise the two ways of building `Money` follow different rules. If the owner prefers to leave this to Pydantic in CR 09, record that in `notes.md` as a conscious decision.

---

## Nice to know

### N1. `is not` for the enum comparison (deviation) is correct and idiomatic
`money.py:145`: `self.currency is not other.currency`. Enum members are singletons, and `__post_init__` guarantees that both values are real `Currency` members, so identity comparison is exact. It is the form the [enum HOWTO](https://docs.python.org/3/howto/enum.html#comparisons) recommends. It is also slightly stricter than `!=`, which for a `StrEnum` would treat `"USD"` as equal to `Currency.USD`. In Java this is like comparing enum constants with `==` instead of `.equals()`.

### N2. The 28-digit rounding risk can be shown concretely
The plan lists this under Risks (Q7), and plan review 2 deferred the upper bound to CR 09. This snippet shows that the "never rounded" rule really can break today:
```text
Money(Decimal('1E+30'), USD) + Money(Decimal('0.01'), USD)
  -> Money(Decimal('1.000000000000000000000000000E+30'), USD)   # the cent is lost, == a
```
The `Decimal` context rounds the *result* of the arithmetic, and the constructor accepts that result because its exponent is positive. When CR 09 (or CR 03) adds an upper bound on amounts, use this as the regression test. No action now.

### N3. Custom exception `__init__` breaks `copy` and `pickle`
`InvalidAmountError("x", "y")` cannot be copied. `copy.copy(err)` raises `TypeError: __init__() missing 1 required positional argument: 'reason'`. This happens because `BaseException` rebuilds itself from `self.args`, which here is only the formatted message. It doesn't matter in this project (no multiprocessing, no pickled errors). If it ever does, the usual fix is to pass the original arguments to `super().__init__(amount, reason)` and build the message in `__str__`. This is a typical Python surprise for Java developers, since Java exceptions are not rebuilt from constructor arguments.

### N4. The regex in the decimal-places test is a little loose
`tests/test_money.py:278`: `match=f"{amount}: more than 2 decimal places"`. In a regex, `.` matches any character, so `"10.001"` would also match `"10X001"`. It works, but `match=re.escape(amount) + ": more than 2 decimal places"` says exactly what is meant. The `require_positive` test already escapes by hand (`r"0\.00 USD"`), so the two tests are currently inconsistent.

### N5. Pinning the exact `__all__` in `test_package.py` (deviation)
The plan said "checks they are in `banking.__all__`". The developer pins *set equality* instead. That is stricter, and I think better: a name that is exported by accident, or dropped, fails the test. The cost is that every later CR that adds a public name must update this test, which is a small and visible step. Writing `Money.__name__` instead of `"Money"` doesn't make the test more robust, because the `from banking import Money` at the top already fails on a rename. Plain string literals would read a bit more directly. Either way is fine.

### N6. `test_require_positive_accepts_positive_amount` has no `assert`
This is correct. Writing `assert require_positive(...) is None` would be rejected by strict mypy ("does not return a value"), and the comment `# passes without raising` documents the intent. pytest counts a test as passed when it raises nothing, so this is the idiomatic way to test a guard clause that succeeds.

### N7. How the `StrEnum` test pins the criterion
`test_currency_is_str_enum_formatting_as_its_code` tests behaviour, not the base class. That is right per 07 §8, and it still tells the two designs apart: since Python 3.12, `f"{member}"` on an old-style `class Currency(str, Enum)` gives `"Currency.EUR"`, so the test would fail if someone changed it to that. Worth knowing as the reason `StrEnum` exists (3.11+).

### N8. Known `parse` input leniency, for the record
`Money.parse(" 1_000.5 ", USD)` gives `Money(Decimal('1000.5'), USD)`, because `Decimal(str)` accepts surrounding whitespace and underscores. Plan review 2 (N2) already raised this, the owner did not turn it into a plan change, and `notes.md` defers it to CR 09. Mentioned here only so this report is complete.

---

## Plan deviations

| # | Deviation | Assessment |
| --- | --- | --- |
| 1 | `test_package.py` asserts that `banking.__all__` *equals* the expected set, instead of only containing the names | **Justified.** Stricter and catches accidental exports; the cost is one test update per CR that adds public names (N5). |
| 2 | `is not` instead of `!=` in `_require_same_currency` | **Justified.** Idiomatic for enum members, and stricter for a `StrEnum` (N1). |
| 3 | Extra test cases: `sNaN` in the non-finite test (from plan review 2, N2), extra parametrize rows (`one_cent`, `exponent`, `negative` and others), and a `parse` "one_cent" case | **Justified.** They cover real edge cases, without logic in the tests. |
| 4 | Shorter parametrize `ids` | **Justified.** Readable ids such as `lt_yes` and `minus_one_cent`, consistent with 07 §6. |
| 5 | `value: object` annotation in `test_money_non_decimal_amount_raises_type_error` (plan review 2, N1) | **Justified.** It keeps the narrow `# type: ignore[arg-type]` meaningful under `warn_unused_ignores`. |

No undocumented deviations found. `architecture.md` was updated as the plan asked (status note, link to the backlog, and the Money details for Q1 to Q4 and Q6).

## Verdict

**ready.** There are no Must-fix items. I recommend fixing S1 (a runtime `str` guard in `Money.parse` plus one test) before the commit, because it closes the only gap against the "float is rejected" criterion. If the owner prefers to defer it to CR 09, record that decision in `notes.md`. The Nice to know items are optional.
