"""Tests for banking.sqlite.types: the column types that keep datetimes UTC and money exact.

They call the bind processor (Python value to database value) and the result processor
(database value to Python value) directly. Inside a query, an error raised here would reach the
caller wrapped in sqlalchemy.exc.StatementError, which is why the repositories check their
arguments before any SQL runs: these types are a backstop, not the contract.
"""

import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Final

import pytest
from sqlalchemy.dialects import sqlite
from sqlalchemy.engine import Dialect

from banking.sqlite.types import DecimalText, UtcDateTime
from helpers import FIXED_TIME

DIALECT: Final[Dialect] = sqlite.dialect()


def test_utc_datetime_stores_utc_and_returns_datetime_utc() -> None:
    column_type = UtcDateTime()

    stored = column_type.process_bind_param(FIXED_TIME, DIALECT)
    loaded = column_type.process_result_value(stored, DIALECT)

    assert stored == datetime(2026, 1, 15, 9, 30)  # naive: the zone is implied, always UTC
    assert loaded == FIXED_TIME
    assert loaded is not None
    assert loaded.tzinfo is UTC  # the very object Transaction checks with `is`


def test_utc_datetime_converts_other_zones_to_utc() -> None:
    in_cet = datetime(2026, 1, 15, 10, 30, tzinfo=timezone(timedelta(hours=1)))

    stored = UtcDateTime().process_bind_param(in_cet, DIALECT)

    assert stored == datetime(2026, 1, 15, 9, 30)


def test_utc_datetime_rejects_naive_value() -> None:
    with pytest.raises(ValueError, match=re.escape("needs a timezone-aware datetime")):
        UtcDateTime().process_bind_param(datetime(2026, 1, 15, 9, 30), DIALECT)


def test_utc_datetime_rejects_non_datetime() -> None:
    with pytest.raises(TypeError, match=re.escape("needs a datetime, not str")):
        UtcDateTime().process_bind_param("2026-01-15", DIALECT)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "amount", ["0", "0.01", "10.5", "999999999999999.99", "1E+2"], ids=lambda amount: amount
)
def test_decimal_text_round_trips_exactly(amount: str) -> None:
    column_type = DecimalText()

    stored = column_type.process_bind_param(Decimal(amount), DIALECT)
    loaded = column_type.process_result_value(stored, DIALECT)

    assert stored == amount
    assert loaded is not None
    assert loaded.as_tuple() == Decimal(amount).as_tuple()  # sign, digits and exponent


def test_decimal_text_rejects_float() -> None:
    with pytest.raises(TypeError, match=re.escape("needs a Decimal, not float")):
        DecimalText().process_bind_param(0.1, DIALECT)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "column_type", [UtcDateTime(), DecimalText()], ids=["UtcDateTime", "DecimalText"]
)
def test_null_passes_through_both_ways(column_type: UtcDateTime | DecimalText) -> None:
    assert column_type.process_bind_param(None, DIALECT) is None
    assert column_type.process_result_value(None, DIALECT) is None
