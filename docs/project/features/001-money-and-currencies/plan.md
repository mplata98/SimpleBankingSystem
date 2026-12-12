# Plan for CR-001: Money and currencies

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This is the first piece of domain code. It adds three things, all **synchronous** (the domain core
in [architecture.md](../../architecture.md#sync-core-async-shell)):

1. `Currency`: a `StrEnum` with exactly `USD`, `EUR` and `PLN`. All three use 2 decimal places.
2. `Money`: an immutable value object (frozen, slotted dataclass) that pairs an `amount: Decimal`
   with a `currency: Currency`. It supports `+`, `-`, `<`, `<=`, `>`, `>=` between amounts in the
   same currency. Mixing currencies raises `CurrencyMismatchError`. Construction rejects `float`,
   rejects more than 2 decimal places (never rounds) and has a readable `__str__` and a
   code-like `__repr__`. A string such as `"10.50"` can be parsed into `Money`.
3. A "positive amount" check for operations (deposits, withdrawals, transfers in later CRs). A
   `Money` itself may be zero or negative, because balances and differences can be, so "must be
   positive" is a separate check and not a construction rule.

It also starts `exceptions.py` with `BankingError`, `InvalidAmountError` and `CurrencyMismatchError`.
Later CRs add their own exceptions there.

Not in scope: exchange rates, conversion between currencies, other currencies, accounts.

## Open questions

Each question has a suggested default, which the plan uses. The owner can override any of them
when approving.

| # | Question | Suggested default |
| --- | --- | --- |
| Q1 | The CR says mixing currencies in a *comparison* raises. Does that include `==` / `!=`? | **No.** `<`, `<=`, `>`, `>=` raise `CurrencyMismatchError`. `==` returns `False` for different currencies. An `__eq__` that raises breaks `in`, `list.remove`, dict and set lookups and `x == None`, and Python expects `==` never to fail. 10 USD and 10 EUR are simply not equal. |
| Q2 | Is `Decimal("10.500")` "more than 2 decimal places"? It has three digits after the point, but its value fits in two. | **Reject it.** The check reads the Decimal's exponent: anything finer than `0.01` is rejected. It's the literal reading of the CR, needs no rounding context and can't fail on large numbers. The alternative (accept it and normalise to `10.50`) is in "Alternatives considered". |
| Q3 | Which exception should a `float` (or another wrong type) raise? | **`TypeError`**, with a message that points to `Decimal` / `Money.parse()`. Passing a float is a programming error that mypy already catches statically, and [06 §7](../../../python-guide/06-pythonic-practices.md#7-exceptions) says to use built-ins when they fit exactly. `InvalidAmountError` is for *values* a user could send (too many decimals, zero, negative, unparseable text). |
| Q4 | Are `int` amounts accepted (`Money(10, ...)`)? An `int` is exact, so it isn't dangerous like a `float`. | **No.** The CR says "only `Decimal`, or a string parsed into `Decimal`". One simple rule (`isinstance(amount, Decimal)`) is easier to explain than a list of allowed types, and it also rejects `bool` (a subclass of `int`). |
| Q5 | How is "a string parsed into `Decimal`" accepted? | A **`@classmethod Money.parse(amount: str, currency: Currency)`**. The constructor accepts only `Decimal`. See Reasoning for why this is cleaner than a constructor that accepts `Decimal \| str`. |
| Q6 | Can `Money` be zero or negative? | **Yes.** An empty balance is zero, and `a - b` can be negative (for example a check before `InsufficientFundsError` in CR 03). "Must be positive" is the separate `require_positive()` check. |
| Q7 | Is there a maximum amount? | **No limit in this CR.** `Decimal`'s default context keeps 28 significant digits, so amounts below about 10^25 with 2 decimals add up exactly. That is far beyond realistic balances; see Risks. |
| Q8 | Should the new names be re-exported from `banking/__init__.py`? | **Yes**, with `__all__`, as [06 §12](../../../python-guide/06-pythonic-practices.md#12-modules-imports-and-project-structure) asks. That way `from banking import Money, Currency` works. |
| Q9 | Format of `__str__`: thousands separators? Sign? | **`"10.50 USD"`, `"-3.00 EUR"`, `"1000000.00 PLN"`**: always 2 decimals, no separators, the currency code after the amount, as in the CR's example. Locale-aware formatting is out of scope. |

## Design

**Layer:** domain core only (sync). No repository, service or API changes. `money.py` imports only
the standard library and `banking.exceptions`, so the API layer can wrap it later with
Pydantic without the domain knowing about Pydantic.

### `src/banking/exceptions.py`

```python
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # type-only import: money.py imports this module at runtime
    from banking.money import Currency


class BankingError(Exception):
    """Base class for every error raised by the banking package."""


class InvalidAmountError(BankingError):
    """An amount is not acceptable: unparseable, not finite, >2 decimals, or not positive."""

    def __init__(self, amount: Decimal | str, reason: str) -> None:
        super().__init__(f"Invalid amount {amount!s}: {reason}")
        self.amount = amount
        self.reason = reason


class CurrencyMismatchError(BankingError):
    """Two amounts in different currencies were combined or compared."""

    def __init__(self, left: "Currency", right: "Currency") -> None:
        super().__init__(f"Currency mismatch: cannot combine {left} with {right}")
        self.left = left
        self.right = right
```

Example messages: `Invalid amount 10.001: more than 2 decimal places`,
`Invalid amount abc: not a number`, `Invalid amount 0.00 USD: must be positive`,
`Currency mismatch: cannot combine USD with EUR`.

The errors keep their inputs as attributes (`amount`, `reason`, `left`, `right`). The API layer
(CR 09) can then build structured problem responses without parsing message strings.

`amount` is whatever best describes the rejected input: the raw `Decimal` or text for
construction and parsing errors (there is no valid `Money` yet), and the formatted `Money`
string (`"0.00 USD"`) for `require_positive`, where a valid `Money` exists and its currency is
useful context. The `Decimal | str` parameter type already allows both.

**Import cycle:** `money.py` imports the exceptions at runtime, and `exceptions.py` needs
`Currency` only for a type hint. So `exceptions.py` imports it under `if TYPE_CHECKING:` (mypy
sees it, the runtime never runs that import) and writes the hint as the string `"Currency"`.
This is the standard Python way to break a type-only cycle. `if TYPE_CHECKING:` is already
excluded from coverage in `pyproject.toml`.

### `src/banking/money.py`

```python
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final, Self, override

from banking.exceptions import CurrencyMismatchError, InvalidAmountError

DECIMAL_PLACES: Final = 2
"""All supported currencies use 2 decimal places (cents / grosze)."""


class Currency(StrEnum):
    """Currencies the bank holds accounts in."""

    USD = "USD"
    EUR = "EUR"
    PLN = "PLN"


@dataclass(frozen=True, slots=True)
class Money:
    """An immutable amount of money in one currency.

    Raises (on construction):
        TypeError: If amount is not a Decimal or currency is not a Currency.
        InvalidAmountError: If amount is not finite (NaN, Infinity) or has more than 2 decimal places.
    """

    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None: ...          # validation, see below

    @classmethod
    def parse(cls, amount: str, currency: Currency) -> Self:
        """Build Money from text such as "10.50".

        Raises:
            InvalidAmountError: If the text is not a number, or has more than 2 decimal places.
        """

    def __add__(self, other: "Money") -> "Money": ...
    def __sub__(self, other: "Money") -> "Money": ...
    def __lt__(self, other: "Money") -> bool: ...
    def __le__(self, other: "Money") -> bool: ...
    def __gt__(self, other: "Money") -> bool: ...
    def __ge__(self, other: "Money") -> bool: ...

    @override
    def __repr__(self) -> str: ...                # Money(Decimal('10.50'), Currency.USD)

    @override
    def __str__(self) -> str: ...                 # 10.50 USD


def require_positive(money: Money) -> None:
    """Check that an operation amount is greater than zero.

    Raises:
        InvalidAmountError: If the amount is zero or negative.
    """
```

Use explicit string values in `Currency` (`USD = "USD"`), not `auto()`: in a `StrEnum`, `auto()`
produces the *lower-case* member name (`"usd"`).

**Behaviour, method by method:**

- `__post_init__` (the dataclass hook that runs after the generated `__init__`), in this order:
  1. `if not isinstance(self.amount, Decimal)`: `TypeError` (catches `float`, `int`, `bool`, `str`).
  2. `if not isinstance(self.currency, Currency)`: `TypeError`. This matters because a `StrEnum`
     member *equals* its string (`Currency.USD == "USD"` is `True`), so a plain `"USD"` would
     otherwise slip in silently.
  3. Read `exponent = self.amount.as_tuple().exponent`. For `NaN` / `Infinity` the exponent is a
     string (`'n'`, `'N'`, `'F'`), so `not isinstance(exponent, int)` gives `InvalidAmountError(...,
     "must be a finite number")`. This also narrows the type for mypy.
  4. `if exponent < -DECIMAL_PLACES`: `InvalidAmountError(..., "more than 2 decimal places")`.
  The amount is stored exactly as given, never rounded or normalised. `Decimal("10.5")` stays
  `Decimal('10.5')` (same digits, same exponent), and `__str__` pads it for display.
- `parse`: `Decimal(amount)` inside `try`. `decimal.InvalidOperation` (raised for text like `"abc"`,
  `""` or `"10,50"`) becomes `InvalidAmountError(amount, "not a number") from err`. Then it
  returns `cls(decimal_amount, currency)`, so the same validation runs (the decimal places check and
  the `NaN` check: `Decimal("NaN")` parses fine).
- `__add__` / `__sub__`: `if not isinstance(other, Money): return NotImplemented`. Python then
  tries the reflected operation and finally raises its own `TypeError`, which is the standard
  protocol for "I don't support this operand". Then `self._require_same_currency(other)`, then
  `Money(self.amount ± other.amount, self.currency)`. Adding two values with at most 2 decimal
  places never produces more than 2, so the re-validation in the constructor always passes.
- `__lt__`, `__le__`, `__gt__`, `__ge__`: same guard plus `_require_same_currency`, then compare the
  amounts. The four methods are written out (about 3 lines each), not generated (see Alternatives).
  Each has its own `return NotImplemented` line, so the non-`Money` operand test covers all six
  operators (S2 in review 1).
- `__eq__` / `__hash__`: **generated by the dataclass** (`eq=True` is the default, and `frozen=True`
  adds `__hash__`). It compares `(amount, currency)` tuples. Different currencies are therefore unequal (Q1),
  `Money(Decimal("10.5"), USD) == Money(Decimal("10.50"), USD)` is `True` (Decimal compares
  by value), and equal values hash equally, so `Money` works as a dict key or in a set.
- `_require_same_currency(self, other: "Money") -> None`: a private helper that raises
  `CurrencyMismatchError(self.currency, other.currency)`.
- `__repr__`: `f"Money({self.amount!r}, Currency.{self.currency.name})"`. Written by hand because
  the generated one would be `Money(amount=Decimal('10.50'), currency=<Currency.USD: 'USD'>)`,
  which doesn't match the CR. The dataclass keeps a `__repr__` that the class defines itself.
- `__str__`: `f"{self.amount:.2f} {self.currency}"`. The `.2f` format only *pads* (`10.5` becomes `10.50`,
  `1E+2` becomes `100.00`). It never has to round, because construction already guarantees at most 2
  places. A `StrEnum` member formats as its value, `USD`.
- `require_positive`: `if money.amount <= 0: raise InvalidAmountError(str(money), "must be positive")`.
  Passing `str(money)` makes the message `Invalid amount 0.00 USD: must be positive`: padded to 2
  decimals and naming the currency, which is what a user reading the error needs. It returns
  `None`: it's a guard clause, not a transformation.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | **New.** `BankingError`, `InvalidAmountError`, `CurrencyMismatchError`. |
| `src/banking/money.py` | **New.** `DECIMAL_PLACES`, `Currency`, `Money`, `require_positive`. |
| `src/banking/__init__.py` | **Modified.** Re-export `Currency`, `Money`, `require_positive`, `BankingError`, `InvalidAmountError`, `CurrencyMismatchError`; add `__all__` (keeping `__version__`); update the docstring, which says classes "will be" re-exported. |
| `tests/test_exceptions.py` | **New.** Hierarchy and message tests. |
| `tests/test_money.py` | **New.** `Currency`, `Money` construction, parsing, arithmetic, comparison, `require_positive`, `__repr__` / `__str__`. |
| `tests/test_package.py` | **Modified.** One test for the re-exports (Q8). |
| `docs/project/architecture.md` | **Modified.** In "Domain model", extend the **Money** bullet with the decisions settled here: `==` vs ordering across currencies (Q1), the exponent-based decimal places rule (Q2), `TypeError` for non-`Decimal` (Q3/Q4), `Money.parse`, and `require_positive`. Adjust the status note at the top ("not implemented yet") to say CR 01 is implemented, and link it to the backlog [features/README.md](../README.md) (from `architecture.md` the relative link is `features/README.md`) for per-CR status, since implemented CRs no longer live in `inbox/`. No new page, so no footer changes. |

## Implementation steps

Each step: write the named tests, watch them fail, implement, and run `pytest`. Run
`ruff check .`, `ruff format --check .` and `mypy` at least at steps 3, 7 and 9. mypy checks
`tests/` in strict mode too, so read the note on deliberately mistyped tests below before step 3.

1. **`Currency`.** Tests: `test_currency_has_exactly_usd_eur_pln`,
   `test_currency_is_str_enum_formatting_as_its_code`. Create `money.py` with only `Currency`.
2. **Exceptions.** Tests: `test_banking_errors_derive_from_banking_error` (parametrized over the
   two subclasses), `test_invalid_amount_error_message_names_amount_and_reason`,
   `test_currency_mismatch_error_message_names_both_currencies`. Write `exceptions.py`.
3. **`Money` construction and validation.** Tests: `test_money_with_valid_amount_keeps_amount_and_currency`
   (parametrized; checks `money.amount.as_tuple()` against the input's `as_tuple()`, so a change
   of scale is caught), `test_money_is_immutable`, `test_money_non_decimal_amount_raises_type_error`
   (parametrized: float, int, bool, str), `test_money_plain_string_currency_raises_type_error`,
   `test_money_more_than_two_decimals_raises_invalid_amount` (parametrized),
   `test_money_non_finite_amount_raises_invalid_amount` (parametrized). Implement the dataclass and `__post_init__`.
4. **`__repr__` and `__str__`.** Tests: `test_repr_looks_like_constructor_call`,
   `test_str_shows_two_decimals_and_currency_code` (parametrized).
5. **Equality and hashing (generated, but the cross-currency rule is a decision).** Tests:
   `test_money_equal_values_with_different_scale_are_equal_and_hash_equal`,
   `test_money_same_amount_different_currency_is_not_equal`. These should pass straight
   away. That's expected: they pin down Q1 so a later refactor can't change it silently.
6. **Arithmetic.** Tests: `test_add_same_currency_returns_sum`,
   `test_subtract_same_currency_returns_difference` (including a negative result),
   `test_operations_with_non_money_raise_type_error` (parametrized over `operator.add` and
   `operator.sub` for now). Implement `__add__`, `__sub__`, `_require_same_currency`.
7. **Ordering.** Tests: `test_compare_same_currency_orders_by_amount` (parametrized over
   `operator.lt/le/gt/ge` with the expected bool),
   `test_mixing_currencies_in_arithmetic_or_ordering_raises_currency_mismatch` (parametrized
   over `operator.add/sub/lt/le/gt/ge`), and extend the parameters of
   `test_operations_with_non_money_raise_type_error` with `operator.lt/le/gt/ge` so every
   `return NotImplemented` line runs. Implement the four comparison methods.
8. **`require_positive` and `Money.parse`.** Tests: `test_require_positive_accepts_positive_amount`,
   `test_require_positive_zero_or_negative_raises_invalid_amount` (parametrized; one case uses
   `match=r"0\.00 USD: must be positive"`), `test_parse_valid_string_returns_money` (parametrized),
   `test_parse_non_numeric_string_raises_invalid_amount` (parametrized),
   `test_parse_more_than_two_decimals_raises_invalid_amount`.
9. **Public API and docs.** Test: `test_public_names_are_importable_from_package` in
   `tests/test_package.py` (imports the six names via `from banking import ...` and checks they are
   in `banking.__all__`). Update `__init__.py`, then `architecture.md`. Final run:
   `pytest --cov=banking`, `ruff check .`, `ruff format --check .`, `mypy`.

Test-writing notes for the developer:

- A small helper at the top of `tests/test_money.py`, such as `def usd(amount: str) -> Money:
  return Money(Decimal(amount), Currency.USD)`, keeps the arithmetic tests readable. It builds
  through the constructor, not `parse`, so those tests don't depend on step 8.
- Build Decimals from strings (`Decimal("0.10")`), never from floats.
- Parametrizing over functions from the `operator` module (`operator.add`, `operator.lt`) avoids
  copying the same test six times. That's the idiom of [07 §6](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
  Type the parameter as `Callable[[Any, Any], object]` (from `collections.abc` and `typing`), for example:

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

  Because `op` accepts `Any`, mypy has nothing to object to, so this test needs no ignore.
- **Tests that deliberately break the type contract.** mypy runs in strict mode on `tests/`, and
  some tests pass wrong types on purpose to exercise the *runtime* guards. Silence mypy on exactly
  that line with a **narrow** ignore that names the error code, plus a short reason:

  ```python
  with pytest.raises(TypeError):
      Money(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard against untyped callers
  ```

  The expected codes are `arg-type` (non-`Decimal` amount, plain-string currency) and `misc`
  (assigning to a field of the frozen dataclass in `test_money_is_immutable`). Never write a bare
  `# type: ignore`. Strict mode turns on `warn_unused_ignores`, so an ignore that stops being
  needed is reported too.
- Use `pytest.raises(..., match=...)` where the message matters (the exception tests, one
  decimal places test and one `require_positive` test). Elsewhere the exception type is enough.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `Currency` is a `StrEnum` with exactly `USD`, `EUR`, `PLN` | `test_currency_has_exactly_usd_eur_pln`, `test_currency_is_str_enum_formatting_as_its_code` in `tests/test_money.py` |
| `Money` is immutable (frozen dataclass) with `amount: Decimal` and `currency: Currency` | `test_money_is_immutable` (assignment raises `dataclasses.FrozenInstanceError`), `test_money_with_valid_amount_keeps_amount_and_currency` |
| `Money` can be added to and subtracted from `Money` of the same currency, and compared | `test_add_same_currency_returns_sum`, `test_subtract_same_currency_returns_difference`, `test_compare_same_currency_orders_by_amount`, `test_money_equal_values_with_different_scale_are_equal_and_hash_equal`; `test_operations_with_non_money_raise_type_error` pins the `NotImplemented` protocol for all six operators |
| Mixing currencies in arithmetic or comparison raises `CurrencyMismatchError` | `test_mixing_currencies_in_arithmetic_or_ordering_raises_currency_mismatch`; `test_money_same_amount_different_currency_is_not_equal` documents the `==` decision (Q1) |
| More than 2 decimal places rejected with `InvalidAmountError`, never rounded | `test_money_more_than_two_decimals_raises_invalid_amount` (`"10.001"`, `"0.005"`, `"10.500"`), `test_parse_more_than_two_decimals_raises_invalid_amount`; "never rounded" is also covered by `test_money_with_valid_amount_keeps_amount_and_currency`, which compares `amount.as_tuple()` (sign, digits, exponent) with the input's, because plain `==` on `Decimal` ignores scale and would not detect normalisation |
| `float` amounts are rejected (only `Decimal`, or a string parsed into `Decimal`) | `test_money_non_decimal_amount_raises_type_error`, `test_parse_valid_string_returns_money`, `test_parse_non_numeric_string_raises_invalid_amount`, `test_money_non_finite_amount_raises_invalid_amount` |
| A helper validates "positive amount": zero or negative raises `InvalidAmountError` | `test_require_positive_accepts_positive_amount`, `test_require_positive_zero_or_negative_raises_invalid_amount` (`"0"`, `"-0.01"`, `"-100"`) |
| `exceptions.py` defines `BankingError`, `InvalidAmountError`, `CurrencyMismatchError`, each with a clear message | `test_banking_errors_derive_from_banking_error`, `test_invalid_amount_error_message_names_amount_and_reason`, `test_currency_mismatch_error_message_names_both_currencies` in `tests/test_exceptions.py` |
| `Money` has `__repr__` (`Money(Decimal('10.50'), Currency.USD)`) and `__str__` (`10.50 USD`) | `test_repr_looks_like_constructor_call`, `test_str_shows_two_decimals_and_currency_code` (`"10.50"`, `"10.5"`, `"1E+2"`, `"-3"`) |
| (Q8) Public names re-exported | `test_public_names_are_importable_from_package` in `tests/test_package.py` |

## Standards that apply

- [06 §3 Data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  `frozen=True, slots=True` for value objects; hand-written `__repr__` / `__str__`.
- [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  `require_positive` is a module-level function, not a static method. `Money.parse` is a
  `@classmethod` alternative constructor.
- [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): one base class,
  `...Error` names, `raise ... from err` when translating `InvalidOperation`, `Raises:` docstrings.
- [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Final`, `Self`,
  `@override` on `__repr__` / `__str__`, `Enum` for the fixed currency set; no silencing mypy
  without a reason (narrow, commented `# type: ignore[<code>]` in tests that break types on purpose).
- [06 §10 Traps](../../../python-guide/06-pythonic-practices.md#10-common-traps): floats for money,
  `Decimal` from strings.
- [07 §5–§6](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises): `pytest.raises`
  with `match=`, parametrize with `ids`, Arrange/Act/Assert, no logic in tests.
- [07 §10](../../../python-guide/07-testing.md#10-async-tests): domain tests stay synchronous.

## Reasoning: why this approach

**A frozen, slotted dataclass is Python's `record`.** In Java you would write
`record Money(BigDecimal amount, Currency currency)` and validate in the compact constructor.
In Python, `@dataclass(frozen=True, slots=True)` generates `__init__`, `__eq__` and `__hash__`,
and `__post_init__` plays the role of the compact constructor. `frozen=True` blocks assignment
after construction, so a `Money` can be shared safely: an `Account` can hand out its balance
without anyone changing it. `slots=True` removes the per-instance `__dict__`, which saves
memory and makes a typo such as `m.ammount = ...` an error instead of a silently new attribute.

**`Decimal` behaves differently from Java's `BigDecimal` in two useful ways.**
(1) `==` compares by value: `Decimal("10.5") == Decimal("10.50")` is `True` and their hashes
match. In Java, `new BigDecimal("10.5").equals(new BigDecimal("10.50"))` is `false` (scale
matters), a classic bug source. So we can rely on the dataclass-generated `__eq__` and don't
need a `compareTo`-style workaround. The flip side: a test that wants to prove the amount was
stored *unchanged* can't use `==`, because `==` can't see scale. It compares `as_tuple()`
(sign, digits, exponent) instead (S3 in review 1). (2) Arithmetic uses a context with 28
significant digits by default, instead of unlimited precision. That's irrelevant for realistic
amounts and is noted under Risks.

**Validate, don't round.** The CR and architecture forbid silent rounding. Checking the exponent
(`as_tuple().exponent < -2`) is the most direct test of "has more than 2 decimal places". It
needs no quantize/rounding context, so it can't raise surprising `InvalidOperation` errors on
very large numbers. The same call also detects `NaN` / `Infinity`: `Decimal("NaN")` is a valid
`Decimal` that `Decimal(str)` happily accepts, and it would poison every later comparison.
Strings arriving through `parse` go through the same `__post_init__`, so there's one validation path.

**Why `Money.parse()` instead of a constructor that also takes `str`.** A dataclass field has
one type. To accept `Decimal | str`, we would have to either write `__init__` by hand (losing
much of the dataclass's value) or declare `amount: Decimal | str` and convert in
`__post_init__` with `object.__setattr__` (the documented escape hatch for frozen dataclasses).
The second option leaves `money.amount` typed as `Decimal | str` for mypy forever, so every reader
would have to narrow it. A named alternative constructor keeps `amount: Decimal` precise and is
the idiom that [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class)
recommends: like `datetime.fromisoformat`, and like Java's static factory
`BigDecimal.valueOf`, but without a separate factory class. It returns `Self`, so it would also
work correctly in a subclass.

**Runtime type checks, although mypy exists.** mypy only checks code it can see. A JSON
parser, a test or a REPL session can still pass `10.5`. The CR explicitly wants floats
rejected at runtime, so `__post_init__` checks `isinstance(amount, Decimal)`. That's the only
runtime type check in the domain, and it exists because the cost of a float sneaking in (silent
binary rounding) is high. The `Currency` check is there for a subtler reason: a `StrEnum`
member equals its plain string, so without the check `Money(x, "USD") == Money(x, Currency.USD)`
would be `True` while `repr` and `.name` would break.

**Testing those runtime checks under strict mypy.** The tests for the guards must pass wrong
types on purpose, which mypy (strict, and run on `tests/` too) rejects. That's mypy doing its
job: it would stop such a call in real code. In these few tests the wrong type *is* the point,
so they say so explicitly with `# type: ignore[arg-type]` (or `[misc]`) and a one-line reason.
The error code keeps the ignore narrow: any *other* type error on that line is still reported,
which a bare `# type: ignore` would hide. For the operator tests, parametrizing over
`operator.add` etc. typed as `Callable[[Any, Any], object]` moves the dynamic call behind an
`Any`-typed function, so those need no ignore at all. In Java terms this is like reaching a
method through reflection in a test to check a defensive `null` check that the compiler would
otherwise make unreachable.

**Operator overloading and `NotImplemented`.** Java has no operator overloading. You'd write
`a.add(b)` and `a.compareTo(b) < 0`. Python lets `Money` define `__add__` and `__lt__`, so
`balance + deposit` and `amount > balance` read naturally. Returning the `NotImplemented`
*constant* (not raising `NotImplementedError`) for a non-`Money` operand is the protocol. It
tells Python "try the other operand's method". If that also declines, Python raises a clear
`TypeError: unsupported operand type(s)`. For `usd("1.00") < 1`, Python calls `Money.__lt__`
(declines), then the reflected `int.__gt__` (also declines), then raises. The parameters are
annotated as `"Money"`, so mypy rejects `money + 1` statically, and the `isinstance` guard covers
untyped callers. Each of the six methods has its own guard, so the test runs all six; with
`branch = true` coverage, testing only `+` and `-` would leave four lines unexercised.

**Why `==` doesn't raise but `<` does (Q1).** Ordering 10 USD against 10 EUR has no meaningful
answer without an exchange rate, so raising is right. Equality has a meaningful answer: they
are not the same value. Python's containers call `==` all the time (`in`, `dict` lookups,
`list.index`), and an `__eq__` that raises would make `Money` unusable in them. This matches
the stdlib: `1 == "1"` is `False`, while `1 < "1"` raises `TypeError`.

**Quoted forward references (`"Money"`) instead of `from __future__ import annotations`.** On
Python 3.12 (our minimum), a method annotation that names its own class must be quoted, because
the class doesn't exist yet when the method is defined. The `__future__` import would also work,
but [PEP 749](https://peps.python.org/pep-0749/) schedules it for deprecation once Python 3.13
reaches end of life, because 3.14 evaluates annotations lazily by default. Quoting the few
self-references is explicit and future-proof.

**`require_positive` is a function, and `Money` allows any sign.** Balances start at zero, and
`balance - amount` is a natural way to check funds, so `Money` must represent zero and negatives.
"An operation amount must be positive" is a rule about *operations*, so it's a guard that CR 03
calls at the start of `deposit` / `withdraw`. A module-level function is the Python equivalent of
a Java static helper, without the utility class. It passes `str(money)` to the error, not the
bare `money.amount`: the bare Decimal would give `Invalid amount 0: must be positive`, which
drops both the padding and the currency (N1 in review 1).

**Exceptions carry data, not only text.** `CurrencyMismatchError(left, right)` and
`InvalidAmountError(amount, reason)` build their own messages, so every raise site produces
consistent wording. Their attributes let the API layer (CR 09) map them to problem
responses without parsing strings. Python has no checked exceptions, so `Raises:` docstrings do
the documenting job that `throws` clauses do in Java.

**Proportionality.** No `Money.zero()`, `__neg__`, multiplication, `sum()` support or
per-currency metadata. Nothing in this CR needs them, and CR 03 can add `zero` if `Account`
wants it.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Store integer minor units (`cents: int`) | Exact, fast, no decimal context | Every display and input needs conversion; the architecture and CR specify `amount: Decimal` | Contradicts the CR; `Decimal` is the idiomatic Python money type |
| `typing.NamedTuple` for `Money` | Immutable, tiny | It *is* a tuple: `Money(...) == (Decimal("1"), "USD")` is `True`, it's indexable, and `+` would concatenate tuples unless overridden | Tuple semantics leak; a dataclass is the clearer value object |
| Plain class with `__slots__` and a hand-written `__init__` / `__eq__` / `__hash__` | Full control (could accept `str` in `__init__`) | Boilerplate the dataclass writes for us; easy to get `__hash__` wrong | Dataclass + `parse` gives the same result with less code |
| Constructor accepting `Decimal \| str` (convert in `__post_init__` via `object.__setattr__`) | One way to build `Money` | `amount` would be typed `Decimal \| str` for mypy; relies on an escape hatch | Weakens typing everywhere `amount` is read; see Reasoning |
| `@dataclass(order=True)` for comparisons | Zero code | Compares `(amount, currency)` tuples: 10 USD < 20 EUR would be `True`, never raising | Violates the mismatch criterion |
| `functools.total_ordering` (write `__lt__`, derive the rest) | Less code, a nice stdlib tool to learn | Derived methods are slower and less obvious when debugging; the saving is about six lines | Explicit four methods are clearer for a learning codebase |
| Accept `"10.500"` by value and normalise with `quantize` (Q2) | Friendlier to inputs with trailing zeros | `quantize` depends on the decimal context and raises on very large values; changes the stored value | Stricter, simpler rule; owner can flip Q2 |
| Round with `ROUND_HALF_EVEN` (banker's rounding) | Common in finance | Silent rounding is forbidden by the CR and architecture | Rejected by requirement |
| `InvalidAmountError` for `float` input (Q3) | All amount problems share one exception; would map to 422 in the API | Blurs "bad user value" with "programming bug" | `TypeError` fits exactly; floats can't come from validated API input |
| `CurrencyMismatchError` from `__eq__` (Q1) | Literal reading of "comparison" | Breaks `in`, dicts, sets and `== None`; unidiomatic | See Reasoning |
| `decimal_places` property on `Currency` | Ready for JPY (0) or KWD (3) | All three currencies use 2; YAGNI | A module constant is enough; easy to move later |
| Third-party library (`py-moneyed`, Pydantic money types) | Batteries included | A dependency in the domain core; hides the learning goals; Pydantic must stay in `api/` | The CR is about learning these mechanics |
| `money.is_positive` property instead of `require_positive()` | Reads well in `if` statements | Every caller must write its own `raise`, so messages drift | A guard that raises keeps one message; a property can be added later if a caller needs the bool |
| `require_positive` passes `money.amount` (raw Decimal) to the error | `InvalidAmountError.amount` is always a `Decimal` | Message reads `Invalid amount 0: must be positive`: no padding, no currency | The user-facing message matters more; the parameter already accepts `str` |
| Bare `# type: ignore` or `cast(Any, ...)` in mistyped tests | Short | Hides unrelated type errors on the same line; 06 §8 asks for a reason | Narrow `# type: ignore[<code>]` with a comment is explicit and still checks the rest of the line |

## Risks

- **Decimal context precision (28 digits).** `Decimal` addition rounds silently once a result
  exceeds 28 significant digits (about 10^25 with 2 decimals). That's unrealistic for this bank,
  and the plan doesn't add a cap (Q7). If an upper limit is ever wanted, it belongs in
  `__post_init__` as another `InvalidAmountError`.
- **`StrEnum` equals plain strings.** It's guarded by the `isinstance(currency, Currency)` check and
  `test_money_plain_string_currency_raises_type_error`.
- **`NaN` / `Infinity` slipping through `parse`.** Guarded by the exponent check and
  `test_money_non_finite_amount_raises_invalid_amount`.
- **Import cycle between `money.py` and `exceptions.py`.** Guarded by the `TYPE_CHECKING` import.
  The test suite imports both modules, so a cycle would fail immediately.
- **Hand-written `__repr__` drifting from the CR's format.** Pinned by an exact-string test.
- **A future refactor normalising the stored amount.** `Decimal` equality would not notice; pinned
  by the `as_tuple()` check in `test_money_with_valid_amount_keeps_amount_and_currency`.
- **Strict mypy on deliberately mistyped tests.** Handled with narrow, commented ignores (see the
  test-writing notes); `warn_unused_ignores` flags any that become stale.
- **Tests that pass on day one (step 5).** They test generated behaviour, which 07 §8 normally
  discourages. They're kept because they pin a design decision (Q1) and the
  equal-across-scales behaviour that differs from Java. Two small tests, clearly named.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. |
| 2 | [reviews/plan-review-1.md](reviews/plan-review-1.md) (approved with changes) | S1: test notes and Reasoning now explain narrow, commented `# type: ignore[arg-type]` / `[misc]` for tests that break types on purpose, and type operator parameters as `Callable[[Any, Any], object]` (no ignore needed). S2: `test_add_or_subtract_non_money_raises_type_error` becomes `test_operations_with_non_money_raise_type_error`, started in step 6 with `add`/`sub` and extended in step 7 to all six operators. S3: the "stored exactly" check compares `as_tuple()`, not `==`. N1: `require_positive` passes `str(money)`, so the message reads `Invalid amount 0.00 USD: must be positive`; example and `match=` aligned. N5: the `architecture.md` status note will point at `features/README.md`. Two rows added to Alternatives and two to Risks. N2, N3, N4, N6, N7 need no plan change. |
