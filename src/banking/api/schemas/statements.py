"""Query and response schemas of the statement endpoint."""

from datetime import UTC, datetime
from typing import Annotated, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.money import MoneyOut
from banking.api.schemas.transactions import TransactionOut
from banking.statement import Statement


def _to_utc(moment: datetime) -> datetime:
    """Convert a bound to UTC here: out of range is then a 422, not an OverflowError (a 500)."""
    try:
        return moment.astimezone(UTC)
    except OverflowError:
        # Pydantic turns only ValueError / AssertionError raised in a validator into a
        # validation error; an OverflowError would escape as a bug.
        raise ValueError("must be a moment between the years 1 and 9999 in UTC") from None


# AwareDatetime runs first (it rejects naive values), then _to_utc, so _to_utc never has to
# guess a time zone.
type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""A statement bound: timezone-aware ISO 8601, converted to UTC (a field error if impossible)."""


class StatementQuery(BaseModel):
    """Query parameters of GET /accounts/{account_id}/statement: the period [from, to)."""

    # Unknown parameters are an error: a typo such as ?form= would otherwise return everything.
    model_config = ConfigDict(extra="forbid")

    # `from` is a Python keyword, so the fields have other names and the aliases are the
    # parameter names. FastAPI builds this model itself; our code never calls its __init__.
    start: UtcBound | None = Field(
        default=None, alias="from", description="Included. ISO 8601 with a time zone."
    )
    end: UtcBound | None = Field(
        default=None, alias="to", description="Excluded. ISO 8601 with a time zone."
    )

    # Public name: Pydantic treats underscore names on a model as private attributes.
    @model_validator(mode="after")
    def check_period_order(self) -> Self:
        """Reject from > to here, so Bank never raises its ValueError (a 500) for it."""
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("from must not be after to")
        return self


class StatementOut(BaseModel):
    """One account's statement for [start, end): its entries, totals and balances.

    The period fields are start / end, like the domain: a field named `from` would need an alias,
    and a keyword can't be an __init__ argument.
    """

    account: AccountOut  # the account now; closing_balance is the balance at the period's end
    start: datetime | None  # UTC; null: from the first transaction
    end: datetime | None  # UTC, excluded; null: up to the latest transaction
    opening_balance: MoneyOut
    transactions: list[TransactionOut]  # oldest first
    total_in: MoneyOut
    total_out: MoneyOut
    closing_balance: MoneyOut

    @classmethod
    def from_domain(cls, statement: Statement) -> Self:
        """Build the response schema from a domain Statement."""
        return cls(
            account=AccountOut.from_domain(statement.account),
            start=statement.start,
            end=statement.end,
            opening_balance=MoneyOut.from_domain(statement.opening_balance),
            transactions=[TransactionOut.from_domain(t) for t in statement.transactions],
            total_in=MoneyOut.from_domain(statement.total_in),
            total_out=MoneyOut.from_domain(statement.total_out),
            closing_balance=MoneyOut.from_domain(statement.closing_balance),
        )
