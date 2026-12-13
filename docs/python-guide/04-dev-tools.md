# 4. Dev tools: pytest, ruff, mypy, pip-audit

Four tools, four different kinds of problems they catch.

| Tool | Question it answers | When it runs |
| --- | --- | --- |
| **pytest** | Does the code *do* the right thing? | Runs your code |
| **ruff** | Is the code clean, consistent, and free of obvious bugs? | Reads your code |
| **mypy** | Do the types fit together? | Reads your code |
| **pip-audit** | Do my dependencies have known security holes? | Reads installed packages |

## pytest: testing

```python
# tests/test_package.py
import banking

def test_package_has_version() -> None:
    assert banking.__version__ == "0.1.0"
```

- Any `test_*` function in a `test_*.py` file is a test.
- Plain `assert` is enough; pytest shows a detailed diff when it fails.
- `pytest.raises(SomeError)` checks that code raises an exception.
- **Fixtures** (in `tests/conftest.py`) provide shared setup, like a ready-made `Bank`.

Run with `pytest`, or `pytest --cov=banking` to see which lines are not tested.

## ruff: linting and formatting

- `ruff check .` reports problems: unused imports, undefined names, risky patterns.
  `ruff check . --fix` fixes the safe ones automatically.
- `ruff format .` rewrites code into one consistent style, so nobody argues about spacing.

VS Code runs the formatter on save (see `.vscode/settings.json`).

## mypy: static type checking

Python doesn't check types at runtime, but type hints let mypy check them *before* running:

```python
# src/banking/account.py
def deposit(
    self, money: Money, *, client: Client, performed_by: UUID, clock: Clock = utc_now
) -> Transaction: ...

account.deposit("100", client=client, performed_by=user.id)
# mypy: Argument 1 to "deposit" of "Account" has incompatible type "str"; expected "Money"
```

Run with `mypy`. Hints also make code self-documenting and power editor autocomplete.

## Coverage

`pytest --cov=banking` (from the pytest-cov plugin) measures which lines and branches the tests
executed. `pyproject.toml` sets `fail_under = 90`, so the run **fails** if coverage drops below
90%. Treat the "Missing" column as a to-do list, not the percentage as a score
(see [page 7, coverage](07-testing.md#9-coverage)).

## pip-audit: dependency vulnerabilities

Your code may be fine while a library it uses has a published security hole. `pip-audit` checks
every installed package against vulnerability databases and tells you which version fixes it:

```bash
pip-audit --skip-editable    # --skip-editable: don't look up our own package on PyPI
```

If you know OWASP Dependency-Check or `mvn dependency-check:check` from Java, it's the same idea.

## Git hooks with pre-commit

A **git hook** is a script git runs at certain moments; a *pre-commit* hook runs before each
commit and can stop it. The [pre-commit](https://pre-commit.com) framework manages hooks from a
config file ([`.pre-commit-config.yaml`](../../.pre-commit-config.yaml)), installing each tool in
its own isolated environment. Enable it once per clone:

```bash
pre-commit install            # from now on, hooks run on every `git commit`
pre-commit run --all-files    # run them by hand
```

This repo uses it to run **gitleaks**, which blocks commits containing secrets or private
information. Note what a hook sees: `--all-files` hands every file to hooks that take file
names, but our gitleaks hook doesn't take any (`pass_filenames: false`). It scans the **staged
changes** (`gitleaks git --staged`), so with nothing staged `pre-commit run --all-files` passes
without checking anything. To scan unstaged work, see
[development.md](../project/development.md#secret-scanning-gitleaks). Python projects often add ruff to pre-commit as well; here the editor and CI cover it.

## Running it all automatically: CI

**Continuous integration (CI)** means a server runs these checks on every push, so a broken
change is caught before it lands. This repo uses **GitHub Actions**: workflows are YAML files in
`.github/workflows/` that say *when* to run (`on:`), *where* (`runs-on:`) and *what* (`steps:`).

```yaml
on: [push, pull_request]          # when
jobs:
  test:
    runs-on: ubuntu-latest        # where: a fresh Linux VM for every run
    steps:                        # what
      - uses: actions/checkout@v7         # a ready-made action: get the code
      - uses: actions/setup-python@v7     # install Python
        with: { python-version: "3.14" }
      - run: python -m pip install -e ".[dev]"   # a shell command
      - run: pytest --cov=banking
```

A **matrix** runs the same job on several Python versions, which is how the project proves its
`requires-python = ">=3.12"` promise. Details of this repo's workflows:
[development, CI section](../project/development.md#continuous-integration-github-actions).

## Order of use

While coding: let the editor format on save. Before committing: `ruff check .`, `mypy`,
`pytest --cov=banking`. All must pass; CI runs the same commands and also `pip-audit`.

---

<sub>← [3. Virtual environments](03-virtual-environments.md) · [Guide index](README.md) · [5. Caches and .gitignore](05-caches-and-gitignore.md) →</sub>
