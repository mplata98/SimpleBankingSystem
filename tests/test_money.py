"""Tests for banking.money: Currency, Money and require_positive."""

import dataclasses
import operator
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from banking.exceptions import CurrencyMismatchError, InvalidAmountError
from banking.money import Currency, Money, require_positive


def usd(amount: str) -> Money:
    """Build a USD Money through the constructor (not parse), to keep tests short."""
    return Money(Decimal(amount), Currency.USD)


# ---------- Currency ----------


def test_currency_has_exactly_usd_eur_pln() -> None:
    assert [currency.value for currency in Currency] == ["USD", "EUR", "PLN"]


def test_currency_is_str_enum_formatting_as_its_code() -> None:
    assert isinstance(Currency.USD, str)
    assert f"{Currency.EUR}" == "EUR"
    assert str(Currency.PLN) == "PLN"


# ---------- Construction and validation ----------


@pytest.mark.parametrize(
    "amount",
    ["10.50", "10.5", "10", "0", "-3.25", "0.01", "1E+2"],
    ids=["two_places", "one_place", "integer", "zero", "negative", "one_cent", "exponent"],
)
def test_money_with_valid_amount_keeps_amount_and_currency(amount: str) -> None:
    money = Money(Decimal(amount), Currency.EUR)

    # as_tuple() compares sign, digits and exponent: plain == would ignore a change of scale.
    assert money.amount.as_tuple() == Decimal(amount).as_tuple()
    assert money.currency is Currency.EUR


def test_money_is_immutable() -> None:
    money = usd("10.00")

    with pytest.raises(dataclasses.FrozenInstanceError):
        money.amount = Decimal("20.00")  # type: ignore[misc]  # frozen: assignment is the point


@pytest.mark.parametrize(
    "value",
    [10.5, 10, True, "10.50"],
    ids=["float", "int", "bool", "str"],
)
def test_money_non_decimal_amount_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match="Decimal"):
        Money(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard for untyped callers


def test_money_plain_string_currency_raises_type_error() -> None:
    with pytest.raises(TypeError, match="Currency"):
        Money(Decimal("10.00"), "USD")  # type: ignore[arg-type]  # runtime guard: StrEnum == str


@pytest.mark.parametrize(
    "amount",
    ["10.001", "0.005", "10.500"],
    ids=["three_places", "half_cent", "trailing_zero"],
)
def test_money_more_than_two_decimals_raises_invalid_amount(amount: str) -> None:
    with pytest.raises(
        InvalidAmountError, match=re.escape(amount) + ": more than 2 decimal places"
    ):
        Money(Decimal(amount), Currency.USD)


@pytest.mark.parametrize(
    "amount",
    ["NaN", "sNaN", "Infinity", "-Infinity"],
    ids=["nan", "signalling_nan", "infinity", "minus_infinity"],
)
def test_money_non_finite_amount_raises_invalid_amount(amount: str) -> None:
    with pytest.raises(InvalidAmountError, match="must be a finite number"):
        Money(Decimal(amount), Currency.USD)


# ---------- repr and str ----------


def test_repr_looks_like_constructor_call() -> None:
    assert repr(usd("10.50")) == "Money(Decimal('10.50'), Currency.USD)"


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("10.50", "10.50 USD"),
        ("10.5", "10.50 USD"),
        ("1E+2", "100.00 USD"),
        ("-3", "-3.00 USD"),
    ],
    ids=["two_places", "padded", "exponent", "negative"],
)
def test_str_shows_two_decimals_and_currency_code(amount: str, expected: str) -> None:
    assert str(usd(amount)) == expected


# ---------- Equality and hashing ----------


def test_money_equal_values_with_different_scale_are_equal_and_hash_equal() -> None:
    assert usd("10.5") == usd("10.50")
    assert hash(usd("10.5")) == hash(usd("10.50"))


def test_money_same_amount_different_currency_is_not_equal() -> None:
    assert usd("10.00") != Money(Decimal("10.00"), Currency.EUR)


# ---------- Arithmetic ----------


def test_add_same_currency_returns_sum() -> None:
    assert usd("10.50") + usd("0.75") == usd("11.25")


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [("10.50", "0.75", "9.75"), ("1.00", "2.50", "-1.50")],
    ids=["positive_result", "negative_result"],
)
def test_subtract_same_currency_returns_difference(left: str, right: str, expected: str) -> None:
    assert usd(left) - usd(right) == usd(expected)


@pytest.mark.parametrize(
    "op",
    [operator.add, operator.sub, operator.lt, operator.le, operator.gt, operator.ge],
    ids=["add", "sub", "lt", "le", "gt", "ge"],
)
def test_operations_with_non_money_raise_type_error(op: Callable[[Any, Any], object]) -> None:
    with pytest.raises(TypeError):
        op(usd("1.00"), 1)


# ---------- Ordering and currency mismatch ----------


@pytest.mark.parametrize(
    ("op", "left", "right", "expected"),
    [
        (operator.lt, "1.00", "2.00", True),
        (operator.lt, "2.00", "2.00", False),
        (operator.le, "2.00", "2.00", True),
        (operator.le, "3.00", "2.00", False),
        (operator.gt, "3.00", "2.00", True),
        (operator.gt, "2.00", "2.00", False),
        (operator.ge, "2.00", "2.0", True),
        (operator.ge, "1.00", "2.00", False),
    ],
    ids=["lt_yes", "lt_no", "le_yes", "le_no", "gt_yes", "gt_no", "ge_yes", "ge_no"],
)
def test_compare_same_currency_orders_by_amount(
    op: Callable[[Any, Any], object], left: str, right: str, expected: bool
) -> None:
    assert op(usd(left), usd(right)) is expected


@pytest.mark.parametrize(
    "op",
    [operator.add, operator.sub, operator.lt, operator.le, operator.gt, operator.ge],
    ids=["add", "sub", "lt", "le", "gt", "ge"],
)
def test_mixing_currencies_in_arithmetic_or_ordering_raises_currency_mismatch(
    op: Callable[[Any, Any], object],
) -> None:
    with pytest.raises(CurrencyMismatchError, match="cannot combine USD with EUR"):
        op(usd("1.00"), Money(Decimal("1.00"), Currency.EUR))


# ---------- require_positive ----------


def test_require_positive_accepts_positive_amount() -> None:
    require_positive(usd("0.01"))  # passes without raising


@pytest.mark.parametrize(
    ("amount", "message"),
    [
        ("0", r"0\.00 USD: must be positive"),
        ("-0.01", "must be positive"),
        ("-100", "must be positive"),
    ],
    ids=["zero", "minus_one_cent", "minus_hundred"],
)
def test_require_positive_zero_or_negative_raises_invalid_amount(amount: str, message: str) -> None:
    with pytest.raises(InvalidAmountError, match=message):
        require_positive(usd(amount))


# ---------- Money.parse ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10.50", Money(Decimal("10.50"), Currency.PLN)),
        ("10", Money(Decimal("10"), Currency.PLN)),
        ("-3.5", Money(Decimal("-3.5"), Currency.PLN)),
        ("0.01", Money(Decimal("0.01"), Currency.PLN)),
    ],
    ids=["two_places", "integer", "negative", "one_cent"],
)
def test_parse_valid_string_returns_money(text: str, expected: Money) -> None:
    money = Money.parse(text, Currency.PLN)

    assert money == expected
    assert money.amount.as_tuple() == expected.amount.as_tuple()


@pytest.mark.parametrize(
    "text",
    ["abc", "", "10,50", "1.2.3"],
    ids=["letters", "empty", "comma_decimal", "two_points"],
)
def test_parse_non_numeric_string_raises_invalid_amount(text: str) -> None:
    with pytest.raises(InvalidAmountError, match="not a number"):
        Money.parse(text, Currency.USD)


def test_parse_more_than_two_decimals_raises_invalid_amount() -> None:
    with pytest.raises(InvalidAmountError, match="more than 2 decimal places"):
        Money.parse("10.001", Currency.USD)


@pytest.mark.parametrize(
    "value",
    [10.5, 10, Decimal("10.50")],
    ids=["float", "int", "decimal"],
)
def test_parse_non_string_raises_type_error(value: object) -> None:
    with pytest.raises(TypeError, match="text"):
        Money.parse(value, Currency.USD)  # type: ignore[arg-type]  # runtime guard for untyped callers


# ---------- Maximum amount ----------


@pytest.mark.parametrize(
    "amount",
    ["999999999999999.99", "-999999999999999.99"],
    ids=["positive_maximum", "negative_maximum"],
)
def test_money_at_maximum_amount_is_accepted(amount: str) -> None:
    money = Money(Decimal(amount), Currency.USD)

    assert money.amount == Decimal(amount)


@pytest.mark.parametrize(
    "amount",
    ["1000000000000000.00", "-1000000000000000", "1E+1000000"],
    ids=["one_cent_over", "negative_over", "huge_exponent"],
)
def test_money_above_maximum_amount_raises_invalid_amount(amount: str) -> None:
    with pytest.raises(
        InvalidAmountError, match=re.escape("exceeds the maximum of 999999999999999.99")
    ):
        Money(Decimal(amount), Currency.USD)


def test_add_result_above_maximum_raises_invalid_amount() -> None:
    with pytest.raises(
        InvalidAmountError, match=re.escape("exceeds the maximum of 999999999999999.99")
    ):
        usd("999999999999999.99") + usd("0.01")
