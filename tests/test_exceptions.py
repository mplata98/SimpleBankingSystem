"""Tests for banking.exceptions: the hierarchy and the messages."""

from decimal import Decimal
from uuid import uuid4

import pytest

from banking.exceptions import (
    AccountClosedError,
    AccountNotFoundError,
    BankingError,
    ClientNotFoundError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    SameAccountTransferError,
)
from banking.money import Currency, Money


@pytest.mark.parametrize(
    "error_type",
    [
        InvalidAmountError,
        CurrencyMismatchError,
        InvalidClientNameError,
        InsufficientFundsError,
        AccountClosedError,
        ClientNotFoundError,
        AccountNotFoundError,
        SameAccountTransferError,
        InvalidTransferTitleError,
    ],
    ids=[
        "invalid_amount",
        "currency_mismatch",
        "invalid_client_name",
        "insufficient_funds",
        "account_closed",
        "client_not_found",
        "account_not_found",
        "same_account_transfer",
        "invalid_transfer_title",
    ],
)
def test_banking_errors_derive_from_banking_error(error_type: type[Exception]) -> None:
    assert issubclass(error_type, BankingError)


def test_invalid_amount_error_message_names_amount_and_reason() -> None:
    error = InvalidAmountError("10.001", "more than 2 decimal places")

    assert str(error) == "Invalid amount 10.001: more than 2 decimal places"
    assert error.amount == "10.001"
    assert error.reason == "more than 2 decimal places"


def test_currency_mismatch_error_message_names_both_currencies() -> None:
    error = CurrencyMismatchError(Currency.USD, Currency.EUR)

    assert str(error) == "Currency mismatch: cannot combine USD with EUR"
    assert error.left is Currency.USD
    assert error.right is Currency.EUR


def test_invalid_client_name_error_message_names_reason() -> None:
    error = InvalidClientNameError("must not be empty")

    assert str(error) == "Invalid client name: must not be empty"
    assert error.reason == "must not be empty"


def test_insufficient_funds_error_message_names_requested_amount_and_balance() -> None:
    balance = Money(Decimal("100.00"), Currency.USD)
    requested = Money(Decimal("100.01"), Currency.USD)

    error = InsufficientFundsError(balance=balance, requested=requested)

    assert str(error) == "Insufficient funds: requested 100.01 USD, balance is 100.00 USD"
    assert error.balance == balance
    assert error.requested == requested


def test_account_closed_error_message_names_account_id() -> None:
    account_id = uuid4()

    error = AccountClosedError(account_id)

    assert str(error) == f"Account {account_id} is closed"
    assert error.account_id == account_id


def test_client_not_found_error_message_names_client_id() -> None:
    client_id = uuid4()

    error = ClientNotFoundError(client_id)

    assert str(error) == f"Client {client_id} not found"
    assert error.client_id == client_id


def test_account_not_found_error_message_names_account_id() -> None:
    account_id = uuid4()

    error = AccountNotFoundError(account_id)

    assert str(error) == f"Account {account_id} not found"
    assert error.account_id == account_id


def test_same_account_transfer_error_message_names_account_id() -> None:
    account_id = uuid4()

    error = SameAccountTransferError(account_id)

    assert str(error) == f"Cannot transfer from account {account_id} to itself"
    assert error.account_id == account_id


def test_invalid_transfer_title_error_message_names_reason() -> None:
    error = InvalidTransferTitleError("must not be empty")

    assert str(error) == "Invalid transfer title: must not be empty"
    assert error.reason == "must not be empty"
