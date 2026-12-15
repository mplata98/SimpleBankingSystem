# 5. Caches and .gitignore

After running the tools you'll see new folders appear. They are all generated and safe to
delete; the tools recreate them.

| Folder / file | Created by | Purpose |
| --- | --- | --- |
| `__pycache__/` (with `.pyc` files) | Python itself | Compiled bytecode, so imports are faster next time |
| `.pytest_cache/` | pytest | Remembers last failures, so `pytest --lf` re-runs only those |
| `.ruff_cache/` | ruff | Skips re-checking unchanged files |
| `.mypy_cache/` | mypy | Stores type information to speed up later runs |
| `.coverage`, `htmlcov/` | pytest-cov | Coverage data and HTML report |
| `*.egg-info/`, `build/`, `dist/` | packaging | Build metadata and output |
| `.venv/` | `python -m venv` | Your virtual environment |

## .gitignore

[`.gitignore`](../../.gitignore) lists patterns git should never track. A good rule: **commit
source, not things generated from source.** Generated files are machine-specific, often large,
and cause pointless merge conflicts.

Also ignored:

- `.env`: local secrets and environment variables. Never commit credentials.
- `*.db` with `*.db-wal`, `*.db-shm` and `*.db-journal`: local SQLite databases and their
  companion files (CR 16). They hold personal data, so they never belong in git.
- `.claude/settings.local.json`: personal Claude Code settings (the shared
  `.claude/settings.json` *is* committed).
- Editor/OS clutter such as `.idea/` and `.DS_Store`.

Check what git sees with `git status`; ignored files don't show up there.

---

<sub>← [4. Dev tools](04-dev-tools.md) · [Guide index](README.md) · [6. Pythonic practices](06-pythonic-practices.md) →</sub>
