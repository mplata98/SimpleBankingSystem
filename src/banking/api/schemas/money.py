"""Money in JSON: amounts are strings ("100.50"), never JSON numbers, so they stay exact."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from banking.money import Currency, Money

# The schema checks the shape; Money and Account check the rules (decimal places, sign,
# maximum), so those errors keep their own code (invalid_amount) and the domain's message.
# - Anchored with ^...$: Pydantic searches for the pattern, so "abc1" would match [0-9]+.
# - [0-9], not \d: Pydantic's regex engine treats \d as any Unicode digit, and Decimal("١٠")
#   is 10.
# - Pydantic's engine matches $ only at the very end, so "10\n" is rejected.
type AmountIn = Annotated[
    str,
    StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?$", max_length=32),
    Field(
        description='Decimal amount as a string, e.g. "100.50" (at most 2 decimals).',
        examples=["100.50"],
    ),
]
"""A request amount: decimal text, parsed into Money by the route with Money.parse."""


class MoneyIn(BaseModel):
    """Request body of a deposit or withdrawal: an amount as text, and its currency."""

    model_config = ConfigDict(extra="forbid")

    amount: AmountIn  # required here; AccountOpen's initial_balance has a default
    currency: Currency


class MoneyOut(BaseModel):
    """An amount of money in JSON: the amount as a string with 2 decimals, and its currency."""

    amount: str = Field(examples=["100.50"])
    currency: Currency

    @classmethod
    def from_domain(cls, money: Money) -> Self:
        """Build the response schema from Money, always with 2 decimals ("100" -> "100.00")."""
        # .2f only pads (Money never has more than 2 decimals), so it never rounds.
        return cls(amount=f"{money.amount:.2f}", currency=money.currency)
