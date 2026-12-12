"""Release guard: block version 1.0.0 until every v1.0.0 CR is done.

release-please would happily release 1.0.0 as soon as someone asks for it (a ``Release-As``
footer, a ``release-as`` config entry or a hand-edited version). This script runs in CI, on every
pull request into ``main`` and before release-please on ``main``, and fails if anything would take
the project to 1.0.0 or above while the v1.0.0 CRs are not all done.

It only guards the way *up to* 1.0.0: once a ``v1.*`` (or later) tag exists, it passes at once.

Run it locally with ``python scripts/release_guard.py``. In a pull request, CI also passes the PR
title and description in the ``PR_TITLE`` and ``PR_BODY`` environment variables.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Number of CRs that make up version 1.0.0 (the "Planned CRs for version 1.0.0" table in
# docs/project/inbox/README.md). Change it only on purpose, for example when a CR is dropped
# (the owner dropped CR 16 SQLite persistence on 2026-12-13: 16 -> 15).
V1_CR_COUNT = 15

INBOX = ROOT / "docs" / "project" / "inbox"
BACKLOG = ROOT / "docs" / "project" / "features" / "README.md"
CONFIG = ROOT / "release-please-config.json"
MANIFEST = ROOT / ".release-please-manifest.json"
PYPROJECT = ROOT / "pyproject.toml"

RELEASE_AS = re.compile(r"^\s*release-as:\s*v?(\d+)\.\d+\.\d+", re.IGNORECASE | re.MULTILINE)
DONE_STATUSES = {"Done", "Dropped"}


def major(version: str) -> int:
    """Return the major part of a version string such as ``0.3.0`` or ``v1.0.0``."""
    return int(version.lstrip("v").split(".")[0])


def git(*args: str) -> str:
    """Run a git command in the repository and return its output."""
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def latest_release_tag() -> str | None:
    """Return the newest ``vX.Y.Z`` tag reachable from HEAD, or None before the first release."""
    try:
        return git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    except subprocess.CalledProcessError:
        return None


def requested_versions(config: dict[str, object]) -> list[str]:
    """Find every place that asks for a specific next version, as ``"where: version"`` strings."""
    found: list[str] = []

    packages = config.get("packages", {})
    for name, settings in packages.items() if isinstance(packages, dict) else []:
        if isinstance(settings, dict) and "release-as" in settings:
            found.append(f"release-please-config.json ({name}): {settings['release-as']}")
    if "release-as" in config:
        found.append(f"release-please-config.json: {config['release-as']}")

    manifest = json.loads(MANIFEST.read_text())
    found += [f".release-please-manifest.json ({name}): {v}" for name, v in manifest.items()]

    pyproject = tomllib.loads(PYPROJECT.read_text())
    found.append(f"pyproject.toml: {pyproject['project']['version']}")

    since = latest_release_tag() or str(config.get("bootstrap-sha", ""))
    log = git("log", "--format=%B", f"{since}..HEAD" if since else "HEAD")
    texts = {
        "commit messages": log,
        "PR title": os.environ.get("PR_TITLE", ""),
        "PR description": os.environ.get("PR_BODY", ""),
    }
    for where, text in texts.items():
        found += [
            f"Release-As in {where}: {m.group(0).split(':', 1)[1].strip()}"
            for m in RELEASE_AS.finditer(text)
        ]
    return found


def v1_unfinished() -> list[str]:
    """Explain why the v1.0.0 CRs are not all done yet; an empty list means they are."""
    reasons: list[str] = []

    waiting = sorted(p.name for p in INBOX.glob("*.md") if p.name != "README.md")
    if waiting:
        reasons.append(f"{len(waiting)} CR(s) still in the inbox: {', '.join(waiting)}")

    # Backlog rows look like: | 001 | Feature | Status | ... |
    rows = [
        line.split("|")[1:-1]
        for line in BACKLOG.read_text().splitlines()
        if re.match(r"^\|\s*\d+\s*\|", line)
    ]
    statuses = [cells[2].strip().strip("*") for cells in rows if len(cells) > 2]
    open_rows = [s for s in statuses if s not in DONE_STATUSES]
    if open_rows:
        reasons.append(f"{len(open_rows)} feature(s) in the backlog are not Done: {open_rows}")
    done = statuses.count("Done")
    if done < V1_CR_COUNT:
        reasons.append(f"only {done} of {V1_CR_COUNT} v1.0.0 features are Done in the backlog")
    return reasons


def main() -> int:
    """Check the guard and print the result; return the process exit code."""
    tag = latest_release_tag()
    if tag is not None and major(tag) >= 1:
        print(f"Release guard: {tag} is already released, nothing to guard.")
        return 0

    config = json.loads(CONFIG.read_text())
    problems: list[str] = []
    if config.get("bump-minor-pre-major") is not True:
        problems.append(
            'release-please-config.json must keep "bump-minor-pre-major": true before 1.0.0, '
            "otherwise a breaking change (feat!) would release 1.0.0"
        )

    too_high = [r for r in requested_versions(config) if major(r.rsplit(": ", 1)[1]) >= 1]
    unfinished = v1_unfinished() if too_high else []
    if too_high and unfinished:
        problems.append("version 1.0.0 or above is requested here:")
        problems += [f"  - {r}" for r in too_high]
        problems.append("but the v1.0.0 CRs are not all done:")
        problems += [f"  - {r}" for r in unfinished]

    if problems:
        print("Release guard FAILED: 1.0.0 is released only after all v1.0.0 CRs are done.")
        print("\n".join(problems))
        return 1
    print("Release guard passed: nothing asks for 1.0.0 before the v1.0.0 CRs are done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
