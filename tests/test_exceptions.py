"""Tests for banking.exceptions: the hierarchy and the messages."""

import pytest

from banking.exceptions import (
    BankingError,
    CurrencyMismatchError,
    InvalidAmountError,
    InvalidClientNameError,
)
from banking.money import Currency


@pytest.mark.parametrize(
    "error_type",
    [InvalidAmountError, CurrencyMismatchError, InvalidClientNameError],
    ids=["invalid_amount", "currency_mismatch", "invalid_client_name"],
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
