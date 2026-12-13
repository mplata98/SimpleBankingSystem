"""Request schema of the transfer endpoint."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from banking.api.schemas.money import AmountIn
from banking.money import Currency


class TransferCreate(BaseModel):
    """Request body of POST /transfers. Named fields, so sender and receiver can't be swapped."""

    model_config = ConfigDict(extra="forbid")

    from_account_id: UUID
    to_account_id: UUID
    amount: AmountIn
    currency: Currency
    # The title rules (1 to 140 characters after stripping) live in the domain only: Pydantic's
    # max_length would count before stripping, like the client name. Leave it out or send null
    # for no title; "" or only spaces is invalid_transfer_title, not quietly "no title".
    title: str | None = Field(
        default=None,
        description="Optional; 1 to 140 characters after stripping surrounding whitespace.",
        examples=["Rent for January"],
    )
