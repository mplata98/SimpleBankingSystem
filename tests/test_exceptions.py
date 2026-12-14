"""Tests for banking.exceptions: the hierarchy and the messages."""

from decimal import Decimal
from uuid import uuid4

import pytest

from banking.exceptions import (
    AccountClosedError,
    AccountNotEmptyError,
    AccountNotFoundError,
    AuthenticationError,
    BankingError,
    ClientAnonymisedError,
    ClientClosedError,
    ClientNotClosedError,
    ClientNotFoundError,
    CurrencyMismatchError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    InvalidUsernameError,
    PermissionDeniedError,
    SameAccountTransferError,
    TransactionNotFoundError,
    UsernameTakenError,
    UserNotFoundError,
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
        InvalidUsernameError,
        UsernameTakenError,
        UserNotFoundError,
        AuthenticationError,
        PermissionDeniedError,
        IdempotencyKeyReusedError,
        IdempotencyKeyInUseError,
        TransactionNotFoundError,
        AccountNotEmptyError,
        ClientClosedError,
        ClientNotClosedError,
        ClientAnonymisedError,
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
        "invalid_username",
        "username_taken",
        "user_not_found",
        "authentication",
        "permission_denied",
        "idempotency_key_reused",
        "idempotency_key_in_use",
        "transaction_not_found",
        "account_not_empty",
        "client_closed",
        "client_not_closed",
        "client_anonymised",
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


# CR 11: users and logins. No message holds a username: usernames are personal data.


def test_invalid_username_error_message_names_reason_only() -> None:
    error = InvalidUsernameError("must be 3 to 32 characters")

    assert str(error) == "Invalid username: must be 3 to 32 characters"
    assert error.reason == "must be 3 to 32 characters"


def test_username_taken_error_message_does_not_name_the_username() -> None:
    error = UsernameTakenError()

    assert str(error) == "Username is already taken"


def test_user_not_found_error_message_names_user_id() -> None:
    user_id = uuid4()

    error = UserNotFoundError(user_id)

    assert str(error) == f"User {user_id} not found"
    assert error.user_id == user_id


def test_user_not_found_error_without_id_names_nothing() -> None:
    # A lookup by username: the username is left out of the message on purpose.
    error = UserNotFoundError()

    assert str(error) == "User not found"
    assert error.user_id is None


def test_authentication_error_message_is_its_detail() -> None:
    error = AuthenticationError("Token has expired")

    assert str(error) == "Token has expired"
    assert error.detail == "Token has expired"


def test_permission_denied_error_message_names_the_required_role() -> None:
    error = PermissionDeniedError()

    assert str(error) == "This action requires the ADMIN role"


def test_permission_denied_error_does_not_shadow_the_builtin() -> None:
    # The builtin PermissionError is an OSError for file permissions: a different thing.
    assert not issubclass(PermissionDeniedError, OSError)


# CR 12: idempotency keys. No message holds the key: it is client input, not echoed back.


def test_idempotency_key_reused_error_message_does_not_name_the_key() -> None:
    error = IdempotencyKeyReusedError()

    assert str(error) == "This idempotency key was already used for a different request"


def test_idempotency_key_in_use_error_message_asks_for_a_retry() -> None:
    error = IdempotencyKeyInUseError()

    assert str(error) == "A request with this idempotency key is still in progress; retry later"


def test_transaction_not_found_error_message_names_transaction_id() -> None:
    transaction_id = uuid4()

    error = TransactionNotFoundError(transaction_id)

    assert str(error) == f"Transaction {transaction_id} not found"
    assert error.transaction_id == transaction_id


def test_account_not_empty_error_message_names_account_id_and_balance() -> None:
    account_id = uuid4()
    balance = Money(Decimal("12.50"), Currency.USD)

    error = AccountNotEmptyError(account_id, balance)

    assert str(error) == (
        f"Account {account_id} still holds 12.50 USD; only an empty account can be closed"
    )
    assert error.account_id == account_id
    assert error.balance == balance


def test_client_closed_error_message_names_client_id() -> None:
    client_id = uuid4()

    error = ClientClosedError(client_id)

    assert str(error) == f"Client {client_id} is closed"
    assert error.client_id == client_id


# CR 15: hard close. The messages hold the ID only, never the name being erased.


def test_client_not_closed_error_message_asks_to_close_first() -> None:
    client_id = uuid4()

    error = ClientNotClosedError(client_id)

    assert str(error) == f"Client {client_id} is not closed; close it before anonymising"
    assert error.client_id == client_id


def test_client_anonymised_error_message_names_client_id() -> None:
    client_id = uuid4()

    error = ClientAnonymisedError(client_id)

    assert str(error) == f"Client {client_id} is already anonymised"
    assert error.client_id == client_id
