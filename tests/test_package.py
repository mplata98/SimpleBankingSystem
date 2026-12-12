"""Smoke test: proves the package is installed and importable.

Replace or extend this once the real classes exist.
"""

import banking


def test_package_has_version() -> None:
    assert banking.__version__ == "0.1.0"
