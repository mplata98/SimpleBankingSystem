"""URL paths that several API modules need.

A module of its own, with no imports from the package: main.py imports the routes, which import
dependencies.py, so dependencies.py can't import a constant from main.py without a cycle.
"""

from typing import Final

API_PREFIX: Final = "/api/v1"
"""Every API route starts with this; /docs and /openapi.json stay at the root."""

TOKEN_URL: Final = f"{API_PREFIX}/auth/token"
"""The login route; OAuth2PasswordBearer tells /docs to log in here."""
