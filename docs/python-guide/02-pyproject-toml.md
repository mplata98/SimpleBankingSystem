# 2. pyproject.toml

`pyproject.toml` is the standard configuration file for a modern Python project
([PEP 518](https://peps.python.org/pep-0518/), [PEP 621](https://peps.python.org/pep-0621/)).
It replaces the old mix of `setup.py`, `setup.cfg`, `requirements.txt` and separate config
files per tool. One file tells **pip how to install** the project and tells **every tool how to
check it**.

## TOML in 30 seconds

TOML is a simple key-value format:

```toml
[section]              # a table (like a dict)
key = "string"
number = 3
items = ["a", "b"]     # an array (like a list)

[section.subsection]   # a nested table: section -> subsection
```

## Walkthrough of this repo's file

Open [`pyproject.toml`](../../pyproject.toml) alongside this page.

### `[build-system]`

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

Says *which tool builds your package* into an installable form. pip reads this first, installs
`hatchling`, and asks it to build the project. Other common backends: `setuptools`,
`flit-core`, `poetry-core`. For a small project the choice barely matters.

### `[project]`: metadata

```toml
[project]
name = "simple-banking-system"
version = "0.1.0"
description = "..."
readme = "README.md"
requires-python = ">=3.12"
dependencies = ["fastapi[standard]>=0.168"]
```

- `name` is the *distribution* name (what you would `pip install`). It may differ from the
  *import* name (`banking`).
- `version` follows [semantic versioning](https://semver.org/): MAJOR.MINOR.PATCH. In this repo
  release-please bumps it; nobody edits it by hand. The code reads it back with
  `importlib.metadata.version("simple-banking-system")` (see `src/banking/__init__.py`), so the
  version lives in exactly one place.
- `requires-python` stops pip from installing on a Python that is too old.
- `dependencies` lists packages needed at **runtime**. The only one is FastAPI, which serves
  the HTTP API. `[standard]` is an *extra* of FastAPI that also pulls in the Uvicorn server and
  the `fastapi` command-line tool.

### `[project.optional-dependencies]`: the `dev` extra

```toml
[project.optional-dependencies]
dev = ["pytest>=8", "pytest-asyncio>=1.3", "pytest-cov>=5", "httpx>=0.28", "pip-audit>=2.9",
       "ruff>=0.8", "mypy>=1.13"]
```

Tools needed only while **developing**, not by users of the package. They are installed with:

```bash
pip install -e ".[dev]"
```

- `.` means "the project in the current folder".
- `[dev]` means "plus the `dev` extra".
- `-e` means **editable**: pip links to your source instead of copying it, so code changes take
  effect without reinstalling.

`>=8` is a version constraint: any version 8 or newer.

### `[tool.hatch.build.targets.wheel]`

```toml
packages = ["src/banking"]
```

Tells hatchling where the package lives, because of the src layout.

### `[tool.*]`: tool settings

Any tool can read its own `[tool.<name>]` section, so you don't need `pytest.ini`,
`.ruff.toml`, `mypy.ini` and so on.

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]              # where to look for tests
addopts = "-ra --strict-markers"   # show a summary of skips/failures; reject typo'd markers
asyncio_mode = "auto"              # pytest-asyncio: run async tests without a marker
asyncio_default_fixture_loop_scope = "function"  # fresh event loop for every test
```

The two `asyncio_*` settings belong to the pytest-asyncio plugin; see [page 8](08-async.md).

```toml
[tool.coverage.run]
source = ["banking"]
branch = true          # also check both sides of every if/else

[tool.coverage.report]
fail_under = 90        # the test run fails below 90% coverage
```

Settings for coverage.py, used by `pytest --cov`. Keeping the threshold here (not in the CI
workflow) means it is enforced the same way on your machine and on GitHub.

```toml
[tool.ruff]
line-length = 100
target-version = "py312"           # allow syntax available in Python 3.12+

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "UP", "N", "SIM", "PT"]
```

Each letter code switches on a family of lint rules: `F` finds real errors such as unused
names, `I` sorts imports, `B` flags likely bugs, `UP` suggests modern syntax, `N` checks
naming, `SIM` suggests simplifications, `PT` checks pytest style. See the
[ruff rules list](https://docs.astral.sh/ruff/rules/).

```toml
[tool.mypy]
python_version = "3.12"
strict = true
files = ["src", "tests"]
```

`strict = true` requires type hints everywhere and forbids implicit `Any`. It is demanding,
but it catches mistakes such as passing a `str` where a `Decimal` is expected before the code
ever runs.

---

<sub>← [1. Project layout](01-project-layout.md) · [Guide index](README.md) · [3. Virtual environments](03-virtual-environments.md) →</sub>
