"""Request and response schemas of the account endpoints."""

from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from banking.account import Account, AccountStatus
from banking.api.schemas.money import AmountIn, MoneyOut
from banking.money import Currency


class AccountOpen(BaseModel):
    """Request body of POST /clients/{client_id}/accounts."""

    # Unknown fields are an error: otherwise "initial_balanse" would open an account at zero.
    model_config = ConfigDict(extra="forbid")

    currency: Currency
    initial_balance: AmountIn = "0.00"


class AccountOut(BaseModel):
    """An account in responses; the balance is MoneyOut (amount as a string)."""

    id: UUID
    client_id: UUID
    currency: Currency
    status: AccountStatus
    balance: MoneyOut

    @classmethod
    def from_domain(cls, account: Account) -> Self:
        """Build the response schema from a domain Account."""
        return cls(
            id=account.id,
            client_id=account.client_id,
            currency=account.currency,
            status=account.status,
            balance=MoneyOut.from_domain(account.balance),
        )
