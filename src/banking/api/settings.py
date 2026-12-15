"""Settings: the app's configuration, read from BANKING_* environment variables."""

from datetime import timedelta
from typing import Final

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from banking.api.security import Password
from banking.exceptions import InvalidUsernameError
from banking.sqlite import require_sqlite_url
from banking.user import normalize_username

MIN_SECRET_KEY_LENGTH: Final = 32
"""Shorter HMAC keys are easier to brute-force (PyJWT warns below the hash size)."""


class Settings(BaseSettings):
    """Configuration from BANKING_* environment variables (or a git-ignored .env file).

    Read once, in the app's lifespan, never at import. A missing or invalid value stops the
    server at startup with a ValidationError that names the field and never shows the rejected
    value. The two secrets are SecretStr, so printing a Settings shows '**********' instead.

    Variables: BANKING_JWT_SECRET_KEY (required, at least 32 characters),
    BANKING_ADMIN_USERNAME (default "admin"; the username rules, stored in lower case),
    BANKING_ADMIN_PASSWORD (required, 15 to 128 characters), BANKING_ACCESS_TOKEN_MINUTES
    (default 30, from 1 to 1440), BANKING_DATABASE_URL (optional: unset keeps the data in
    memory; a ``sqlite+aiosqlite:///path/to/bank.db`` URL keeps it in that SQLite file).
    """

    model_config = SettingsConfigDict(
        env_prefix="BANKING_",
        env_file=".env",  # relative to the working directory; a missing file is fine
        env_file_encoding="utf-8",
        extra="ignore",  # other variables in .env are not ours
        frozen=True,
        # Only the *text* of a ValidationError (what a traceback prints): errors() still holds
        # the input, so never send one to a client as it is.
        hide_input_in_errors=True,
    )

    jwt_secret_key: SecretStr
    admin_username: str = "admin"
    admin_password: Password
    access_token_minutes: int = Field(default=30, ge=1, le=1440)
    # One optional setting chooses the backend: a second BANKING_STORAGE=memory|sqlite would
    # allow a contradictory pair (sqlite without a URL, memory with one).
    database_url: str | None = None

    @field_validator("jwt_secret_key")
    @classmethod
    def check_secret_key_length(cls, value: SecretStr) -> SecretStr:
        """Reject a signing key shorter than MIN_SECRET_KEY_LENGTH (32) characters."""
        if len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(f"must be at least {MIN_SECRET_KEY_LENGTH} characters")
        return value

    @field_validator("admin_username")
    @classmethod
    def check_admin_username(cls, value: str) -> str:
        """Apply the domain's username rule and return the name in lower case.

        Checked here, not only when the lifespan creates the admin, so a bad value fails as a
        ValidationError naming admin_username (BANKING_ADMIN_USERNAME), like every other field.
        """
        try:
            return normalize_username(value)
        except InvalidUsernameError as error:
            # Pydantic turns a ValueError into a field error; the reason never contains the name.
            raise ValueError(error.reason) from None

    @field_validator("database_url")
    @classmethod
    def check_database_url(cls, value: str | None) -> str | None:
        """Accept None (in memory) or a sqlite+aiosqlite URL of a database file.

        Checked here, so a bad value stops startup with a ValidationError naming database_url.
        The reason never contains the URL, which for another driver could hold a password.
        """
        # require_sqlite_url raises ValueError, which pydantic turns into a field error.
        return None if value is None else require_sqlite_url(value)

    @property
    def access_token_lifetime(self) -> timedelta:
        """How long an access token is valid."""
        return timedelta(minutes=self.access_token_minutes)
