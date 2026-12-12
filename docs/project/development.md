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
| `python scripts/release_guard.py` | Check nothing asks for 1.0.0 before all v1.0.0 CRs are done ([guard](#the-100-guard)) |
| `fastapi dev src/banking/api/main.py` | Run the API with auto-reload (once it exists); docs at `/docs` |

`pytest --cov=banking`, `ruff check .`, `ruff format .` and `mypy` must all pass before a change is
considered done. CI runs the same commands, so if they pass locally they should pass on GitHub.

## Continuous integration (GitHub Actions)

Two workflows in [`.github/workflows/`](../../.github/workflows/) run on GitHub:

| Workflow | When | Jobs | Fails when |
| --- | --- | --- | --- |
| [CI](../../.github/workflows/ci.yml) | Every push to `main` and every pull request into `main` | **Lint and type-check:** `ruff check`, `ruff format --check`, `mypy` (Python 3.14). **Tests:** `pytest` with coverage on Python 3.12, 3.13 and 3.14 | Any lint, format or type error; any failing test; total coverage below **90%** |
| [PR title](../../.github/workflows/pr-title.yml) | Every pull request into `main` (opened, edited, new commits) | Checks the PR title is a Conventional Commit | Title like "Add transfers" instead of `feat: add transfers` |
| [Release guard](../../.github/workflows/release-guard.yml) | Every pull request into `main` (opened, edited, new commits) | Runs `scripts/release_guard.py` (see [Version plan](#version-plan)) | Something asks for 1.0.0 or above while v1.0.0 CRs are still open |
| [Release](../../.github/workflows/release-please.yml) | Every push to `main` | Runs the release guard first, then release-please updates the Release PR, or tags and publishes a release when that PR is merged | The release guard fails; then nothing is released |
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

## Commit messages: Conventional Commits

Every commit message and PR title follows [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/):

```
<type>[optional scope][!]: <description>

[optional body]

[optional footer(s)]
```

| Type | Use for | Version bump (before 1.0.0) | Version bump (from 1.0.0) |
| --- | --- | --- | --- |
| `feat` | New behaviour (most CRs) | minor: 0.**2**.0 | minor: 1.**1**.0 |
| `fix` | A bug fix | patch: 0.1.**1** | patch: 1.0.**1** |
| `feat!` / `fix!` + `BREAKING CHANGE:` footer | Breaks existing behaviour or the API | minor | **major**: **2**.0.0 |
| `perf`, `refactor`, `docs`, `test`, `build`, `ci` | No behaviour change | patch | patch |
| `chore`, `style` | Housekeeping; hidden from the changelog | none | none |

Examples: `feat: add client management (CR-001)`, `fix: reject zero-amount deposits`,
`docs: explain asyncio locks in the guide`, `ci: run tests on Python 3.14`.

Rules: lower-case imperative description, no trailing period, one logical change per commit.
The **PR title** must follow the same format (checked by the PR-title workflow), because PRs are
**squash-merged** and the title becomes the commit on `main`.

## Releases: release-please

[release-please](https://github.com/googleapis/release-please) turns those commit messages into
versions and a changelog, through a pull request you control:

1. You squash-merge feature PRs into `main`.
2. The Release workflow keeps **one open "Release PR"** (`chore(main): release X.Y.Z`) that
   bumps `version` in `pyproject.toml`, updates `.release-please-manifest.json` and adds the new
   section to `CHANGELOG.md`.
3. When you want a release, **merge the Release PR**. release-please tags the commit `vX.Y.Z`
   and creates a GitHub Release with the same notes.

Configuration: [`release-please-config.json`](../../release-please-config.json) and
[`.release-please-manifest.json`](../../.release-please-manifest.json) (the current version).
Never edit the version or `CHANGELOG.md` by hand. The package reads its version from the installed
metadata (`importlib.metadata.version`), so `pyproject.toml` is the single source of truth.

### Version plan

The project starts at **0.1.0**. While the v1.0.0 requirements are being built, it stays below 1.0:
each released `feat` bumps the minor version (0.2.0, 0.3.0, ...), and a breaking change also only
bumps the minor version (`bump-minor-pre-major`), because 0.x versions promise no stability yet.
When all v1.0.0 CRs are merged, release **1.0.0** on purpose by merging a commit whose body
contains the footer `Release-As: 1.0.0`, for example a PR titled `chore: release 1.0.0` with
that line in its description, so it lands in the squash commit's body. From 1.0.0 on, versions
follow semantic versioning strictly.

### The 1.0.0 guard

1.0.0 must not happen by accident, so [`scripts/release_guard.py`](../../scripts/release_guard.py)
checks it in CI: on every pull request (the [Release guard](../../.github/workflows/release-guard.yml)
workflow) and on `main` right before release-please runs (in the
[Release](../../.github/workflows/release-please.yml) workflow, so a failure stops the release).

It **fails** if any of these asks for version 1.0.0 or above:

- a `Release-As:` line in the PR title or description, or in a commit since the last release;
- a `release-as` entry in `release-please-config.json`;
- the version in `.release-please-manifest.json` or `pyproject.toml`;

**unless all v1.0.0 CRs are done**, which means:

- no CR is left in `docs/project/inbox/`;
- every row in the [feature backlog](features/README.md) is **Done** (or **Dropped**);
- at least `V1_CR_COUNT` (16) rows are **Done**.

It also fails if `bump-minor-pre-major` is not `true`, because without it a breaking change
(`feat!`) would jump straight from 0.x to 1.0.0. Once a `v1.0.0` tag exists, the guard has done its
job and always passes. If a CR is dropped from v1.0.0, lower `V1_CR_COUNT` in the script on purpose.
Run it locally with `python scripts/release_guard.py`.

To make the PR check binding, mark **Release guard** as a required status check on `main`
(Settings → Branches). Otherwise a PR with `Release-As: 1.0.0` could still be merged, and the
Release workflow would then fail on every push until the v1.0.0 CRs are done.

### Notes

- The Release PR is created by GitHub Actions' own token, so CI does **not** run on it. That's
  fine: it only changes the version and the changelog.
- `bootstrap-sha` in the config points at the initial setup commit, so release-please only reads
  commits made after it (the setup commit predates the convention).

## Workflow

Features go through `/implement-cr`, described in the
[Claude guide, page 5](../claude-guide/05-feature-workflow.md). In short:

1. Each CR gets its own branch, `feature/NNN-slug`, created from an up-to-date `main`.
2. Work happens test-first on that branch: a failing test in `tests/`, then the smallest change
   in `src/banking/` that makes it pass, with the checks above passing.
3. The code and the feature's process record are committed together on the branch, with a
   Conventional Commit message (`feat: add client management (CR-001)`).
4. You push the branch and open a pull request into `main` with a Conventional Commit title. CI,
   the security scan and the PR-title check run on the PR; squash-merge when they pass. Nothing is
   committed straight to `main`.
5. release-please collects merged features into the Release PR; merge it to cut a release.

---

<sub>[Project docs index](README.md) · [Back to README](../../README.md)</sub>
