"""Dependencies that routes receive through ``Depends``."""

from typing import Annotated

from fastapi import Depends, Request

from banking.bank import Bank


def get_bank(request: Request) -> Bank:
    """Return the Bank that the lifespan created for this app."""
    bank: Bank = request.app.state.bank  # request.app is typed Any: name the type once, here
    return bank


type BankDep = Annotated[Bank, Depends(get_bank)]
"""A route parameter ``bank: BankDep`` receives the app's Bank (tests override ``get_bank``)."""
