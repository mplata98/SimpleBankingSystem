"""Column types that keep two promises SQLite can't keep on its own: UTC times, exact money.

SQLite has no time-zone type and no decimal type. A ``TypeDecorator`` wraps a plain SQLAlchemy
type and converts on the way in (``process_bind_param``) and on the way out
(``process_result_value``), like a JPA ``AttributeConverter``.

These types are a backstop, not the contract. An error raised here reaches the caller wrapped
in ``sqlalchemy.exc.StatementError`` (the original is in ``.orig``), so the repositories check
every argument the Protocols promise to check (``TypeError``, ``ValueError``) before any SQL
runs. These checks only stop a bug from writing bad data.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import override

from sqlalchemy import DateTime, Dialect, String
from sqlalchemy.types import TypeDecorator


class UtcDateTime(TypeDecorator[datetime]):
    """Aware datetimes in, ``datetime.UTC`` datetimes out; stored as naive UTC text.

    SQLAlchemy's SQLite DATETIME text has a fixed width (``2026-01-15 09:30:00.000000``), so
    comparing the text compares the instants, and ``ORDER BY`` is chronological. The bind
    processor also runs on query parameters, so a bound in +01:00 is compared as UTC.
    """

    impl = DateTime
    cache_ok = True  # no per-instance state: SQLAlchemy may cache statements that use it

    @override
    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Convert to UTC and drop the zone; refuse a naive value rather than guess its zone."""
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(f"UtcDateTime needs a datetime, not {type(value).__name__}")
        if value.utcoffset() is None:
            raise ValueError(f"UtcDateTime needs a timezone-aware datetime, got {value!r}")
        return value.astimezone(UTC).replace(tzinfo=None)

    @override
    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Attach ``datetime.UTC``: the stored text is UTC, and ``tzinfo is UTC`` then holds."""
        return None if value is None else value.replace(tzinfo=UTC)


class DecimalText(TypeDecorator[Decimal]):
    """A Decimal stored as its exact ``str()``, so SQLite never sees a float.

    A NUMERIC column would store an IEEE double: ``999999999999999.99`` (MAX_AMOUNT) has 17
    significant digits, one more than a double holds. Text also keeps the exponent:
    ``Decimal("10.5")`` comes back as ``10.5``, not ``10.50``.
    """

    impl = String
    cache_ok = True

    @override
    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> str | None:
        """Return ``str(value)``; refuse anything but a Decimal (a float is never exact)."""
        if value is None:
            return None
        if not isinstance(value, Decimal):
            raise TypeError(f"DecimalText needs a Decimal, not {type(value).__name__}")
        return str(value)

    @override
    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        """Parse the stored text back into the same Decimal (digits and exponent)."""
        return None if value is None else Decimal(value)
