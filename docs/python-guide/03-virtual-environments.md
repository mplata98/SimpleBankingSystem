# 3. Virtual environments

A **virtual environment** is a private copy of Python with its own installed packages, stored
in a folder (here `.venv/`).

## Why

Without one, every project installs packages into the same system-wide Python. Project A
needs `pytest 7`, project B needs `pytest 8`, and one of them breaks. On many Linux
distributions pip even refuses to install system-wide for this reason. A virtual environment
per project keeps dependencies isolated and reproducible.

## How

```bash
python -m venv .venv            # create it (once per project)
source .venv/bin/activate       # activate it (macOS/Linux)
.venv\Scripts\activate          # activate it (Windows)
pip install -e ".[dev]"         # install into the venv, not the system
deactivate                      # leave it
```

When active, your shell prompt usually shows `(.venv)`, and `python` / `pip` refer to the
venv's copies. You can also skip activation and call them directly: `.venv/bin/pytest`.

## Rules of thumb

- One venv per project, inside the project folder, named `.venv`.
- **Never commit it.** It is large and machine-specific; it is listed in `.gitignore`.
  Anyone can recreate it from `pyproject.toml`.
- If it gets into a weird state, delete the folder and create it again.
- VS Code finds `.venv` automatically (see `.vscode/settings.json`).

Faster alternatives such as [uv](https://docs.astral.sh/uv/) do the same job with one tool;
the concepts are identical.

---

<sub>← [2. pyproject.toml](02-pyproject-toml.md) · [Guide index](README.md) · [4. Dev tools](04-dev-tools.md) →</sub>
