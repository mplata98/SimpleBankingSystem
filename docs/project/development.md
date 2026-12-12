# Development

## First-time setup

```bash
python -m venv .venv          # create an isolated environment
source .venv/bin/activate     # activate it (Windows: .venv\Scripts\activate)
pip install -e ".[dev]"       # install the package (editable) plus dev tools
pre-commit install            # enable the gitleaks secret-scanning git hook
```

VS Code picks up `.venv` automatically through `.vscode/settings.json`; install the
recommended extensions when prompted.

## Everyday commands

| Command | What it does |
| --- | --- |
| `pytest` | Run the test suite |
| `pytest --cov=banking` | Run tests with coverage; fails below 90% (set in `pyproject.toml`) |
| `ruff check .` | Lint: find bugs and style problems |
| `ruff format .` | Auto-format the code |
| `mypy` | Static type checking (strict mode) |
| `pip-audit --skip-editable` | Check installed dependencies for known vulnerabilities |
| `pre-commit run --all-files` | Run the git hooks (gitleaks secret scan) by hand |
| `fastapi dev src/banking/api/main.py` | Run the API with auto-reload (once it exists); docs at `/docs` |

`pytest --cov=banking`, `ruff check .`, `ruff format .` and `mypy` must all pass before a change is
considered done. CI runs the same commands, so if they pass locally they should pass on GitHub.

## Continuous integration (GitHub Actions)

Two workflows in [`.github/workflows/`](../../.github/workflows/) run on GitHub:

| Workflow | When | Jobs | Fails when |
| --- | --- | --- | --- |
| [CI](../../.github/workflows/ci.yml) | Every push to `main` and every pull request into `main` | **Lint and type-check:** `ruff check`, `ruff format --check`, `mypy` (Python 3.14). **Tests:** `pytest` with coverage on Python 3.12, 3.13 and 3.14 | Any lint, format or type error; any failing test; total coverage below **90%** |
| [Security](../../.github/workflows/security.yml) | Every push to `main`, every pull request into `main`, every Monday 06:00 UTC, and on demand | **Dependency audit:** `pip-audit` over every installed package (runtime and dev). **Secret scan:** gitleaks over the full git history | Any dependency with a known vulnerability; any secret or private information in any commit |

Results show up on the commit or pull request, and in the **Actions** tab. Each run's summary
page shows the coverage table, and the audit table when vulnerabilities are found.

### Coverage threshold

`fail_under = 90` in `[tool.coverage.report]` in `pyproject.toml`. It lives there rather than
in the workflow so the local `pytest --cov=banking` enforces exactly the same rule. Branch
coverage is on, so both sides of every `if` count. 90% is strict enough to notice untested code
in a small project without forcing tests for trivial lines; raise it if it stays comfortably
above.

### Dependency audit

`pip-audit` (from the Python Packaging Authority) is Python's equivalent of OWASP
Dependency-Check. It looks up every installed package and version in the PyPI advisory database
and OSV, and prints a table like:

```
Name   Version ID              Fix Versions
------ ------- --------------- ------------
jinja2 2.10    PYSEC-2021-66   2.11.3
```

When it fails: find the package in the table, raise its minimum version in `pyproject.toml` to
a version listed under *Fix Versions* (or upgrade the tool that pulls it in), reinstall with
`pip install -e ".[dev]"`, and re-run `pip-audit --skip-editable` locally. If no fix exists yet,
look up the vulnerability ID to judge whether it affects this project, and consider removing or
replacing the package.

The weekly scheduled run matters because new vulnerabilities are published for old versions
all the time, even when nobody touches the code.

### Secret scanning (gitleaks)

The repo must never contain secrets (API keys, tokens, passwords, private keys) or private
information (email addresses, personal names, local paths, internal IPs). Two layers enforce it:

1. **A git pre-commit hook** ([`.pre-commit-config.yaml`](../../.pre-commit-config.yaml)), managed
   by the [pre-commit](https://pre-commit.com) framework, runs
   [gitleaks](https://github.com/gitleaks/gitleaks) on the staged changes and **blocks the commit**
   if it finds anything. It runs for every commit made on a machine where `pre-commit install`
   was run, including commits Claude makes.
2. **The Security workflow** runs gitleaks on the whole history in CI, as a backstop for commits
   made without the hook.

Both use [`.gitleaks.toml`](../../.gitleaks.toml): gitleaks' built-in rules for hundreds of
secret formats, plus our own rules for email addresses, home-directory paths and private IPs.
Clearly fake examples (`user@example.com`, `127.0.0.1`) are allowed.

Why *pre*-commit and not *post*-commit: a post-commit hook runs after the commit exists, so it
could only warn while the secret is already in history (and one push away from GitHub). A
pre-commit hook stops it before it is recorded. Removing a secret from history later means
rewriting history *and* rotating the secret, so blocking early is far cheaper.

If the hook blocks a commit: remove the value from the file (use an environment variable or a
placeholder), `git add` it again and commit. Don't bypass it with `--no-verify`. If it's a false
positive, adjust `.gitleaks.toml` deliberately, in its own reviewed change.

### Planned: automatic dependency updates

A bot such as [Dependabot](https://docs.github.com/en/code-security/dependabot) will later open
pull requests that bump outdated dependencies and GitHub Actions versions. CI and the audit run
on those pull requests, so a green check means the update is safe to merge.

## Workflow

Features go through `/implement-cr`, described in the
[Claude guide, page 5](../claude-guide/05-feature-workflow.md). In short:

1. Each CR gets its own branch, `feature/NNN-slug`, created from an up-to-date `main`.
2. Work happens test-first on that branch: a failing test in `tests/`, then the smallest change
   in `src/banking/` that makes it pass, with the checks above passing.
3. The code and the feature's process record are committed together on the branch, with a short
   imperative message ("Add client management (CR-001)").
4. You push the branch and open a pull request into `main`. CI and the security scan run on the
   PR; merge when they pass. Nothing is committed straight to `main`.

---

<sub>[Project docs index](README.md) · [Back to README](../../README.md)</sub>
