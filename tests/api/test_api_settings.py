"""Tests for Settings (api/settings.py): configuration from BANKING_* environment variables."""

from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from banking.api.settings import Settings
from helpers import TEST_PASSWORD, TEST_SECRET_KEY

# Every test starts from an environment without BANKING_* variables, in an empty directory (so
# no developer .env is read), and sets what it needs with monkeypatch.setenv.
pytestmark = pytest.mark.usefixtures("clean_environment")


def load_settings() -> Settings:
    """Read Settings from the environment, as the lifespan does."""
    # mypy sees required fields without arguments; pydantic-settings fills them from the
    # environment (the same justified ignore as in the lifespan).
    return Settings()  # type: ignore[call-arg]


@pytest.fixture
def required_environment(clean_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The two variables without a default, set to the test placeholders.

    Depends on clean_environment by name, so the cleaning surely runs first: otherwise a
    function-level usefixtures could run this fixture before the module-level one.
    """
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)


def test_settings_read_banking_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_USERNAME", "root")
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)
    monkeypatch.setenv("BANKING_ACCESS_TOKEN_MINUTES", "15")

    settings = load_settings()

    assert settings.jwt_secret_key.get_secret_value() == TEST_SECRET_KEY
    assert settings.admin_username == "root"
    assert settings.admin_password.get_secret_value() == TEST_PASSWORD
    assert settings.access_token_minutes == 15
    assert settings.access_token_lifetime == timedelta(minutes=15)


def test_settings_read_a_dot_env_file(tmp_path: Path) -> None:
    # clean_environment changed the working directory to tmp_path, where Settings looks.
    (tmp_path / ".env").write_text(
        f"BANKING_JWT_SECRET_KEY={TEST_SECRET_KEY}\nBANKING_ADMIN_PASSWORD={TEST_PASSWORD}\n",
        encoding="utf-8",
    )

    settings = load_settings()

    assert settings.jwt_secret_key.get_secret_value() == TEST_SECRET_KEY


@pytest.mark.usefixtures("required_environment")
def test_settings_default_admin_and_token_lifetime_is_30_minutes() -> None:
    settings = load_settings()

    assert settings.admin_username == "admin"
    assert settings.access_token_minutes == 30
    assert settings.access_token_lifetime == timedelta(minutes=30)


def test_settings_require_the_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)

    with pytest.raises(ValidationError) as caught:
        load_settings()

    assert [error["loc"] for error in caught.value.errors()] == [("jwt_secret_key",)]
    assert caught.value.errors()[0]["type"] == "missing"


def test_settings_require_the_admin_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)

    with pytest.raises(ValidationError) as caught:
        load_settings()

    assert [error["loc"] for error in caught.value.errors()] == [("admin_password",)]


@pytest.mark.usefixtures("required_environment")
def test_settings_reject_a_short_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", "x" * 31)

    with pytest.raises(ValidationError, match="must be at least 32 characters"):
        load_settings()


@pytest.mark.usefixtures("required_environment")
def test_settings_reject_a_short_admin_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", "x" * 14)

    with pytest.raises(ValidationError, match="must be 15 to 128 characters"):
        load_settings()


@pytest.mark.usefixtures("required_environment")
@pytest.mark.parametrize(
    "username",
    ["bad name", "ab", "a" * 33, ".admin", "Kelvin"],
    ids=["space", "too-short", "too-long", "leading-dot", "kelvin-sign"],
)
def test_settings_reject_an_invalid_admin_username(
    monkeypatch: pytest.MonkeyPatch, username: str
) -> None:
    # The domain's username rule, checked here so startup fails with a ValidationError that
    # names the variable, not later with an InvalidUsernameError from create_admin.
    monkeypatch.setenv("BANKING_ADMIN_USERNAME", username)

    with pytest.raises(ValidationError, match="must be 3 to 32 characters") as caught:
        load_settings()

    assert [error["loc"] for error in caught.value.errors()] == [("admin_username",)]


@pytest.mark.usefixtures("required_environment")
def test_settings_lowercase_the_admin_username(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_ADMIN_USERNAME", "Root.Admin")

    assert load_settings().admin_username == "root.admin"


@pytest.mark.usefixtures("required_environment")
@pytest.mark.parametrize("minutes", ["0", "1441"])
def test_settings_reject_a_token_lifetime_out_of_range(
    monkeypatch: pytest.MonkeyPatch, minutes: str
) -> None:
    monkeypatch.setenv("BANKING_ACCESS_TOKEN_MINUTES", minutes)

    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.usefixtures("required_environment")
def test_settings_repr_does_not_show_secrets() -> None:
    settings = load_settings()

    assert TEST_SECRET_KEY not in repr(settings)
    assert TEST_PASSWORD not in repr(settings)
    assert TEST_SECRET_KEY not in str(settings)
    assert TEST_PASSWORD not in str(settings)


@pytest.mark.usefixtures("required_environment")
def test_settings_validation_error_does_not_show_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rejected = "short-secret-1234"  # under 32 characters: rejected, so it is in the error
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", rejected)

    with pytest.raises(ValidationError) as caught:
        load_settings()

    # hide_input_in_errors=True: the text a startup traceback prints holds no input.
    assert rejected not in str(caught.value)


def test_settings_passed_explicitly_ignore_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BANKING_ACCESS_TOKEN_MINUTES", "5")

    # Init arguments are pydantic-settings' highest-priority source (the test fixture's pattern).
    settings = Settings(
        jwt_secret_key=SecretStr(TEST_SECRET_KEY),
        admin_username="admin",
        admin_password=SecretStr(TEST_PASSWORD),
        access_token_minutes=30,
    )

    assert settings.access_token_minutes == 30
