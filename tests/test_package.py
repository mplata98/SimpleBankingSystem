"""Smoke test: proves the package is installed and importable.

Replace or extend this once the real classes exist.
"""

from importlib.metadata import version

import banking


def test_package_version_matches_installed_metadata() -> None:
    assert banking.__version__ == version("simple-banking-system")
