"""Response schemas of the balances report."""

from typing import Self

from pydantic import BaseModel

from banking.api.schemas.accounts import AccountOut
from banking.api.schemas.clients import ClientOut
from banking.api.schemas.money import MoneyOut
from banking.money import Currency
from banking.report import BalancesReport, ClientBalances


class ClientBalancesOut(BaseModel):
    """One client and their accounts, in opening order."""

    client: ClientOut
    accounts: list[AccountOut]

    @classmethod
    def from_domain(cls, entry: ClientBalances) -> Self:
        """Build the response schema from a domain ClientBalances."""
        return cls(
            client=ClientOut.from_domain(entry.client),
            accounts=[AccountOut.from_domain(account) for account in entry.accounts],
        )


class BalancesReportOut(BaseModel):
    """Every client with their accounts, and the bank's total per currency held."""

    clients: list[ClientBalancesOut]  # creation order
    # A JSON object keyed by currency ({"USD": {...}}), in Currency order: a StrEnum key is
    # written as its value, and a dict keeps its insertion order. No grand total: there are no
    # exchange rates. The Java counterpart is a Map<Currency, MoneyDto>.
    totals: dict[Currency, MoneyOut]

    @classmethod
    def from_domain(cls, report: BalancesReport) -> Self:
        """Build the response schema from a domain BalancesReport."""
        return cls(
            clients=[ClientBalancesOut.from_domain(entry) for entry in report.clients],
            totals={
                currency: MoneyOut.from_domain(total) for currency, total in report.totals.items()
            },
        )
