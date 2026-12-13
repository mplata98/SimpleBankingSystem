"""BalancesReport: every client's accounts and balances, with totals per currency."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import override

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money


@dataclass(frozen=True, slots=True, kw_only=True)
class ClientBalances:
    """One client and their accounts (snapshots), in the order the accounts were opened.

    Raises (on construction):
        ValueError: If an account belongs to another client.
    """

    client: Client
    accounts: tuple[Account, ...]  # a tuple: frozen only goes one level deep

    def __post_init__(self) -> None:
        """Reject another client's account: a bug in the caller (only Bank builds these)."""
        for account in self.accounts:
            if account.client_id != self.client.id:
                raise ValueError(
                    f"Account {account.id} belongs to client {account.client_id}, "
                    f"not {self.client.id}"
                )

    @override
    def __str__(self) -> str:
        """Return the client's line, then one indented line per account."""
        lines = [f"  {account}" for account in self.accounts] or ["  No accounts"]
        return "\n".join([str(self.client), *lines])


@dataclass(frozen=True, slots=True, kw_only=True)
class BalancesReport:
    """Every client with their accounts and balances, and the bank's total per currency.

    A read model, built by ``Bank.balances_report()``. There is no grand total: amounts in
    different currencies are never added (no exchange rates).
    """

    clients: tuple[ClientBalances, ...]  # in the order the clients were created

    @property
    def totals(self) -> dict[Currency, Money]:
        """The sum of all balances per currency held, in Currency order (a new dict per call)."""
        # Like Java's map.merge(key, value, BigDecimal::add): a missing currency starts at
        # Decimal(), which is 0. Money can't be the default: the factory gets no key, so it
        # wouldn't know the currency.
        sums: defaultdict[Currency, Decimal] = defaultdict(Decimal)
        for entry in self.clients:
            for account in entry.accounts:
                sums[account.currency] += account.balance.amount
        # Iterate Currency, not sums: a stable order whatever order the accounts were opened in.
        return {
            currency: Money(sums[currency], currency) for currency in Currency if currency in sums
        }

    @override
    def __str__(self) -> str:
        """Return a readable report: each client with their accounts, then the totals."""
        clients = [str(entry) for entry in self.clients] or ["No clients"]
        totals = ", ".join(str(total) for total in self.totals.values()) or "none"
        return "\n".join(["Balances report", *clients, f"Totals: {totals}"])
