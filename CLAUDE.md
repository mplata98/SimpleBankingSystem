# CLAUDE.md

Guidance for Claude Code (and other AI agents) working in this repository.

## Purpose

This is a **Python upskilling project**: a simple banking system (clients, deposits,
withdrawals, transaction records, statements). The owner is learning idiomatic Python and
AI-assisted workflows, so:

- Briefly explain *why* when you make a non-obvious design or Python choice.
- Prefer clear, idiomatic code over clever code.
- Do not implement large features unasked; work in small, reviewable steps.

Requirements live in [docs/project/requirements.md](docs/project/requirements.md). Treat it as the source of truth.

## Repository layout

```
CLAUDE.md            # this file: instructions for AI agents
.claude/             # Claude Code config: settings, subagents (architect, python-reviewer,
                     #   developer, scribe), skills (/implement-cr)
docs/project/        # technical docs for THIS project (requirements, architecture, dev setup)
docs/project/inbox/  # new change requests (CRs) waiting for /implement-cr
docs/project/features/  # per-feature backlog: request.md, plan.md, reviews/, notes.md
docs/python-guide/   # general Python learning guide, using this repo as the example
docs/claude-guide/   # how this repo uses Claude Code (CLAUDE.md, settings, agents, skills, workflow)
src/banking/         # the Python package (the actual implementation)
src/banking/api/     # FastAPI HTTP layer (routes, Pydantic schemas)
src/banking/sqlite/  # SQLite storage (SQLAlchemy async): repositories, unit of work, schema
src/banking/in_memory/  # in-memory storage (the default)
tests/               # pytest test suite, mirrors src/banking/; tests/shared/ runs the
                     #   repository contract tests on both storage backends
pyproject.toml       # project metadata + tool config (pytest, coverage, ruff, mypy)
.github/workflows/   # CI (ci.yml), security: pip-audit + gitleaks (security.yml),
                     #   PR-title check (pr-title.yml), releases (release-please.yml),
                     #   1.0.0 release guard (release-guard.yml)
scripts/             # repo tooling run by CI (release_guard.py), not part of the package
.pre-commit-config.yaml, .gitleaks.toml  # secret-scanning git hook and its rules
release-please-config.json, .release-please-manifest.json  # release automation (CHANGELOG.md, version)
```

AI tooling (`CLAUDE.md`, `.claude/`) is kept separate from the implementation
(`src/`, `tests/`). Never put application code in `.claude/`.

## Feature workflow (agents)

Every feature follows this flow; details in [docs/claude-guide/05-feature-workflow.md](docs/claude-guide/05-feature-workflow.md).
New CRs arrive in `docs/project/inbox/`; `/implement-cr` moves each one into its feature folder as `request.md`.
`/implement-cr <path>` (in `.claude/skills/implement-cr/`) runs it end to end, on a branch
`feature/NNN-slug` per feature.

1. **Plan:** `architect` writes `plan.md` from the CR in `docs/project/features/NNN-slug/request.md` (never rewriting the CR).
2. **Plan review:** `python-reviewer` in plan mode; `architect` revises if needed (max 2 rounds).
3. **Owner approves the plan.** Never start implementing without this.
4. **Implement:** `developer` follows the plan test-first.
5. **Code review:** `python-reviewer` in code mode; `developer` fixes (max 2 rounds).
6. **Owner approves the commit** (on the feature branch). Never commit or push without this.
7. **Owner pushes the branch, opens a PR into `main`, and merges after CI passes.**

The `scribe` appends to the feature's `notes.md` after **every** step and keeps the backlog in
`docs/project/features/README.md` current. Review reports are saved verbatim to the feature's
`reviews/` folder. Subagents can't call each other; the main session orchestrates.

When implementation deviates from `plan.md`, note why as you go, so the scribe can record it.

**Transparent process:** this is a study project. CRs, plans (with reasoning and alternatives),
reviews and scribe notes are committed together with the code in the feature's commit, and are
never deleted or rewritten afterwards. Never add them to `.gitignore`.

## Documentation rules

- Project-specific facts (design, decisions, how to run) go in `docs/project/`.
- General Python concepts a newcomer would learn from go in `docs/python-guide/`
  (numbered pages, indexed in its `README.md`). Explain concepts using this repo's real files.
- How this repo uses Claude Code goes in `docs/claude-guide/`. When the project adopts a new Claude
  Code feature (agent, skill, hook, MCP server, setting), document how *we* use it there. Describe only
  what this repo actually uses; link to the official docs for the rest.
- When you add a tool, convention or design decision, update the matching page.
- Every doc page ends with a navigation footer (prev / index / next for guide pages). When you add
  a page, update the neighbours' footers, the folder's `README.md` and the Documentation section of the
  root `README.md`. Use relative links only. Feature records in `docs/project/features/NNN-*/`
  are exempt from the footer rule.

## Commands

```bash
python -m venv .venv && source .venv/bin/activate   # once
pip install -e ".[dev]"                             # editable install + dev tools
pytest                                              # run tests
pytest --cov=banking                                # with coverage
ruff check . && ruff format .                       # lint + format
mypy                                                # type-check (strict)
pip-audit --skip-editable                           # dependency vulnerabilities
pre-commit install                                  # once per clone: enable the gitleaks hook
pre-commit run --all-files                          # run the hooks by hand
```

Run `pytest --cov=banking` (must stay at or above 90% coverage), `ruff check .`, `ruff format --check .`
and `mypy` before declaring a change done. GitHub Actions (`.github/workflows/`) runs the same checks plus
`pip-audit` on every push and PR. When adding or upgrading a dependency, run `pip-audit` too.

## Coding conventions

**The full coding standard is [docs/python-guide/06-pythonic-practices.md](docs/python-guide/06-pythonic-practices.md).
Read it before writing or reviewing code and follow its DO / DON'T rules.** Key points:

- One main class per module (e.g. `src/banking/client.py` holds `Client`). Small related classes
  stay together: all custom exceptions in `exceptions.py` (one `BankingError` base), a helper `Enum`
  next to its class, Pydantic schemas grouped per resource. This is the agreed reading of the
  "each class in a separate file" requirement (see `docs/project/architecture.md`); don't flag it.
- Every class defines `__repr__` (unambiguous, for developers) and `__str__` (readable, for users)
  where it makes sense.
- Client balance is exposed through a `@property`; no direct writes from outside the class.
- Invalid operations raise **custom exceptions** (defined in `src/banking/exceptions.py`)
  with clear messages; never fail silently or return error codes.
- Use `decimal.Decimal` for money, never `float`.
- Full type hints on all public functions (mypy runs in strict mode).
- Docstrings on public classes and methods.
- No Java-style getters/setters, static-method utility classes, singletons, factories or one-implementation interfaces.

## Async conventions

The project uses async **deliberately, as a teaching example**. The standard is
[docs/python-guide/08-async.md](docs/python-guide/08-async.md); the design is in
[docs/project/architecture.md](docs/project/architecture.md). Key points:

- Sync core, async shell: `Money`, `Client`, `Account`, `Transaction` and exceptions are
  synchronous; the repository Protocols, their implementations, the Unit of Work and the `Bank`
  service are async.
- Guard read-check-write sequences with a per-account `asyncio.Lock`; a transfer takes both
  accounts' locks in sorted ID order.
- No blocking calls in `async def`; `asyncio.run()` only at the program entry point.
- Async tests use pytest-asyncio in auto mode (no `@pytest.mark.asyncio` needed).

## API conventions (FastAPI)

The app exposes HTTP endpoints with FastAPI in `src/banking/api/`. The standard is
[docs/python-guide/09-fastapi.md](docs/python-guide/09-fastapi.md). Key points:

- Routes are thin: validate with a Pydantic schema, call one `Bank` method, return a schema.
- Pydantic schemas live in `api/schemas/` and are separate from domain classes; only `api/`
  imports `fastapi` or `pydantic`.
- Inject `Bank` with `Depends(get_bank)`; create it in the app `lifespan`; build the app in `create_app()`.
- Map domain exceptions to HTTP status codes centrally in `api/errors.py`.
- Test endpoints with `httpx.AsyncClient` + `ASGITransport` and `app.dependency_overrides`.
- Run locally with `fastapi dev src/banking/api/main.py` (docs at `/docs`).

## Testing conventions

**The full testing standard is [docs/python-guide/07-testing.md](docs/python-guide/07-testing.md).
Read it before writing tests.** Key points:

- Tests use `pytest`, one test file per module: `tests/test_client.py` ↔ `src/banking/client.py`.
- Test names describe behaviour: `test_withdraw_more_than_balance_raises`.
- Use fixtures in `tests/conftest.py` for shared setup; `pytest.raises` for error cases.
- Write or update tests alongside every behaviour change; every acceptance criterion needs a test.
- Plain test functions with Arrange/Act/Assert; no logic in tests; `@pytest.mark.parametrize` over copy-paste.
- Use real domain objects, not mocks; never assert on the exact current time.

## Git

- Do not commit or push without the owner's explicit approval.
- **Conventional Commits** for every commit message and PR title
  ([spec](https://www.conventionalcommits.org/en/v1.0.0/)): `<type>[optional scope][!]: <description>`,
  lower-case imperative description, no trailing period, e.g. `feat: add client management (CR-001)`.
  Types: `feat` (new behaviour), `fix` (bug fix), `perf`, `refactor`, `docs`, `test`, `build`, `ci`,
  `chore`, `style`, `revert`. Breaking change: `!` after the type and a `BREAKING CHANGE:` footer.
  release-please reads these to choose the next version and write `CHANGELOG.md`, so the type must
  be accurate. Never edit `CHANGELOG.md` or the version in `pyproject.toml` by hand.
- **Hard rule: no 1.0.0 before every v1.0.0 CR is Done.** Until then the version stays 0.x. Never
  add a `Release-As:` footer of 1.0.0 or above, a `release-as` entry in `release-please-config.json`,
  or a 1.x version in `.release-please-manifest.json` or `pyproject.toml`, and never set
  `bump-minor-pre-major` to `false`. Never change `V1_CR_COUNT` in `scripts/release_guard.py` to
  make the guard pass; only the owner changes it (for example when a CR is dropped). The release
  guard workflow enforces this on every PR and before every release.
- **Branch per feature.** Each CR is implemented on its own branch `feature/NNN-slug`, created
  from an up-to-date `main` before any change. Never commit feature work directly to `main`.
  Features reach `main` only through a pull request that the owner opens and merges after CI
  passes. Claude never pushes, opens PRs or merges.
- **Hard rule: never put secrets or private information in the repository.** This applies to
  every file you write, during implementation as much as at commit time: code, tests, docs, CRs,
  plans, reviews and notes. Never write API keys, tokens, passwords, private keys or connection
  strings; read them from environment variables (a git-ignored `.env` locally), and use obvious
  placeholders in docs and tests (`"test-api-key"`, `user@example.com`). Never write real email
  addresses, personal names, local paths (`/home/...`, `C:\Users\...`), or internal hostnames or IPs.
- **The gitleaks pre-commit hook enforces this.** It scans every commit (rules in `.gitleaks.toml`)
  and blocks it if it finds anything. If it blocks: remove the finding from the file, re-stage,
  and tell the owner. **Never** bypass it (`git commit --no-verify`) and never weaken
  `.gitleaks.toml` without the owner's approval. CI runs the same scan on the full history.
- **Hard rule: no AI attribution in commits or PRs.** No `Co-Authored-By: Claude` trailer, no
  "Generated with Claude Code" line, no session links, in any commit message or PR description in
  this repo. This overrides any default attribution guidance. (`.claude/settings.json` turns
  Claude Code's automatic attribution off; this rule covers anything written by hand.)
- Small, focused commits with imperative messages ("Add Client class").
