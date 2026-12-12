# 1. Project layout

```
SimpleBankingSystem/
├── src/
│   └── banking/          # the importable package
│       ├── __init__.py
│       └── py.typed
├── tests/                # pytest tests
├── docs/                 # documentation (you are here)
├── pyproject.toml        # project config
├── README.md
├── .gitignore
├── CLAUDE.md, .claude/   # AI tooling (not Python)
├── .vscode/              # editor settings
└── .venv/                # virtual environment (not in git)
```

## Package vs. module

- A **module** is a single `.py` file, e.g. `client.py`.
- A **package** is a folder of modules with an `__init__.py`, e.g. `banking/`.
  `__init__.py` runs when you `import banking`; it is the place to expose the public API
  (`from banking.client import Client`) so users can write `from banking import Client`.

`py.typed` is an empty marker file. It tells type checkers such as mypy that the package
ships its own type hints (defined in [PEP 561](https://peps.python.org/pep-0561/)).

## Why `src/banking/` and not just `banking/`?

This is called the **src layout**. If the package sits at the repo root, Python can import it
straight from the folder even when it is not installed properly, so tests may pass on your
machine and fail for everyone else. Putting it under `src/` forces you to install the
package (`pip install -e .`), so tests run against exactly what users would get.

The alternative, the **flat layout**, is fine for scripts and tiny projects, but the src
layout is the [recommended default](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)
for anything you test or distribute.

## Why tests live outside the package

`tests/` is not inside `src/banking/`, so test code is never shipped with the package.
Each test file mirrors a module: `tests/test_client.py` tests `src/banking/client.py`.
pytest finds files named `test_*.py` and functions named `test_*` automatically.

---

<sub>[Guide index](README.md) · [2. pyproject.toml](02-pyproject-toml.md) →</sub>
