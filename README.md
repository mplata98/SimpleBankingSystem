# Simple Banking System

[![CI](https://github.com/mplata98/SimpleBankingSystem/actions/workflows/ci.yml/badge.svg)](https://github.com/mplata98/SimpleBankingSystem/actions/workflows/ci.yml)
[![Security](https://github.com/mplata98/SimpleBankingSystem/actions/workflows/security.yml/badge.svg)](https://github.com/mplata98/SimpleBankingSystem/actions/workflows/security.yml)

A small banking system (clients, deposits, withdrawals, transaction history and statements),
built as my personal learning project.

## About this project

I'm a developer with a Java background, and I'm using this project to learn two things:

- **Python, the idiomatic way:** project structure, packaging, typing, testing with `pytest`,
  async with `asyncio`, and building web APIs with FastAPI. The goal is to write Python that
  looks like Python, not like translated Java.
- **AI-assisted development:** how to set up and work with Claude Code, agents and AI
  workflows on a real codebase. Instructions for the AI live in `CLAUDE.md` and `.claude/`,
  kept separate from the Python code so it's clear which is which.

The banking domain is deliberately simple, so the focus stays on *how* the code is written
and organised. Because of that, the [`docs/`](docs/README.md) folder doubles as a knowledge
base: the [Python guide](docs/python-guide/README.md) explains each concept using this repo
as the example, and also serves as the coding standard that I and the AI agents follow.

### The process is part of the repository

This repo shows not just the code but **how and why it was written**. For every feature you'll
find, committed next to the code:

- the **change request** I wrote ([`docs/project/inbox/`](docs/project/inbox/README.md) while
  waiting, then the feature folder),
- the **architect's plan**, including its reasoning and the alternatives it rejected,
- every **plan and code review**, with the findings and verdicts,
- the **scribe's log** of each step: decisions, deviations from the plan, lessons learned.

They live in [`docs/project/features/`](docs/project/features/README.md), one folder per feature,
so you can judge both the Python and the way the AI was used. Only local configuration
(personal settings, secrets, the virtual environment) stays out of git.

It's a work in progress, and everything here reflects what I'm learning as I go. If you're
also coming to Python from another language, feel free to read along.

## Documentation

### Project docs

How this system is specified, designed and developed.

- [Requirements](docs/project/requirements.md): user story and acceptance criteria
- [Architecture](docs/project/architecture.md): modules, async layers, API design, key decisions
- [API errors](docs/project/api-errors.md): the problem-details error format and every error code
- [Development](docs/project/development.md): setup, commands, CI, security, commit messages and releases
- [CR inbox](docs/project/inbox/README.md): drop new change requests here
- [Feature backlog](docs/project/features/README.md): how each feature was requested, planned and built

### Python guide

A learning path for new Python developers, using this repo as the example. Pages 6 to 9 are
also the coding standards that humans and AI agents follow in this repo.

| # | Page | What you'll learn |
| --- | --- | --- |
| 1 | [Project layout](docs/python-guide/01-project-layout.md) | Packages, modules, the `src/` layout |
| 2 | [pyproject.toml](docs/python-guide/02-pyproject-toml.md) | The project config file, section by section |
| 3 | [Virtual environments](docs/python-guide/03-virtual-environments.md) | What `.venv` is and why you need one |
| 4 | [Dev tools](docs/python-guide/04-dev-tools.md) | pytest, coverage, ruff, mypy, pip-audit, CI |
| 5 | [Caches and .gitignore](docs/python-guide/05-caches-and-gitignore.md) | Generated folders and what stays out of git |
| 6 | [Pythonic practices](docs/python-guide/06-pythonic-practices.md) | Idioms, patterns, Java habits to unlearn |
| 7 | [Testing with pytest](docs/python-guide/07-testing.md) | Testing conventions and practices |
| 8 | [Async with asyncio](docs/python-guide/08-async.md) | async/await, tasks, locks, pitfalls |
| 9 | [Web APIs with FastAPI](docs/python-guide/09-fastapi.md) | Routes, schemas, dependency injection, authentication, API tests |
| 10 | [Databases with SQLAlchemy](docs/python-guide/10-sqlalchemy.md) | Async ORM, sessions, custom types, SQLite transactions |

### Claude guide

How this repo is set up to work with Claude Code, based only on what we actually use.

| # | Page | What you'll learn |
| --- | --- | --- |
| 1 | [CLAUDE.md](docs/claude-guide/01-claude-md.md) | The project instructions Claude reads every session |
| 2 | [Settings and permissions](docs/claude-guide/02-settings-and-permissions.md) | What Claude may run, and what it may never do |
| 3 | [Subagents](docs/claude-guide/03-subagents.md) | The architect, reviewer, developer and scribe agents |
| 4 | [Skills](docs/claude-guide/04-skills.md) | The `/implement-cr` command |
| 5 | [The feature workflow](docs/claude-guide/05-feature-workflow.md) | From CR to commit, with two approvals |
| 6 | [Good practices](docs/claude-guide/06-good-practices.md) | Lessons from setting this up |

## Project structure

| Path | What it is |
| --- | --- |
| `src/banking/` | The Python package: the actual banking implementation |
| `tests/` | `pytest` unit tests |
| `docs/project/` | Requirements and technical documentation for this project |
| `docs/claude-guide/` | How this repo uses Claude Code: agents, skills, workflow |
| `docs/python-guide/` | A guide for new Python developers, using this repo as the example |
| `.github/workflows/` | GitHub Actions: CI (lint, types, tests + coverage), security (dependency audit, secret scan), PR-title check, 1.0.0 release guard, releases |
| `scripts/` | Repo tooling run by CI (`release_guard.py`), not part of the package |
| `.pre-commit-config.yaml`, `.gitleaks.toml` | Git hook that blocks commits containing secrets or private info, and its rules |
| `release-please-config.json`, `.release-please-manifest.json` | Release automation: version bumps, `CHANGELOG.md` and GitHub Releases from Conventional Commits |
| `pyproject.toml` | Project metadata and tool configuration (pytest, ruff, mypy) |
| `CLAUDE.md` | Instructions Claude Code reads automatically in this repo |
| `.claude/` | Claude Code settings, subagents (architect, reviewer, developer, scribe) and the `/implement-cr` workflow command |
| `.vscode/` | Shared VS Code settings (interpreter, test runner) |

## Getting started

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install    # enable the secret-scanning git hook
pytest
```

To run the API (`fastapi dev src/banking/api/main.py`, docs at `/docs`), first set the
`BANKING_*` variables described in [development.md](docs/project/development.md#configuration).

## Quality checks

```bash
ruff check .      # lint
ruff format .     # auto-format
mypy              # static type checking
pytest --cov=banking        # fails below 90% coverage
pip-audit --skip-editable   # dependency vulnerabilities
```
