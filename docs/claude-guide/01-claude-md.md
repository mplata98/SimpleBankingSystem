# 1. CLAUDE.md: project instructions

`CLAUDE.md` in the repository root is the file Claude Code reads automatically when a session
starts in this folder. Think of it as the onboarding notes you'd give a new teammate on day one:
what the project is, where things are, how to run them, and which rules to follow.

Official docs: [Manage Claude's memory](https://code.claude.com/docs/en/memory).

## What ours contains

Open [`CLAUDE.md`](../../CLAUDE.md) next to this page. Its sections, and why each is there:

| Section | Why |
| --- | --- |
| **Purpose** | Tells Claude this is a learning project, so it should explain non-obvious choices and work in small steps. |
| **Repository layout** | A short map, so Claude doesn't have to rediscover the structure every session. States that AI files and Python code are kept apart. |
| **Feature workflow (agents)** | The six-step flow and the two approval points. Claude must not implement before the plan is approved, or commit without approval. |
| **Documentation rules** | Which docs folder a new page belongs in, and the navigation-footer rule. |
| **Commands** | Exactly how to install, test, lint, type-check and audit, plus the definition of "done". |
| **Coding / Async / API / Testing conventions** | A few key rules each, and a link to the full standard in the Python guide. |
| **Git** | Never commit or push without the owner's approval. |

## How we keep it useful

- **Short and factual.** It is loaded into every session, so every line costs attention. Details
  live in the docs; `CLAUDE.md` links to them (for example, the full coding standard is
  [06-pythonic-practices.md](../python-guide/06-pythonic-practices.md), and `CLAUDE.md` only
  lists the key points).
- **Rules, not wishes.** "Never commit without approval" works better than "try to be careful
  with git".
- **Updated with the code.** When a convention or a design decision changes, `CLAUDE.md` changes
  in the same commit. This is itself one of its rules.
- **One source of truth.** The guide pages are written for both humans and agents, so the
  standard you read is the standard Claude follows.

## How it was created

We wrote it by hand during the project setup. Claude Code's `/init` command can generate a
first draft from an existing codebase; for a new, empty repo, writing it yourself is quicker.
To edit it later, open the file directly (or use `/memory` inside Claude Code).

---

<sub>[Guide index](README.md) · [2. Settings and permissions](02-settings-and-permissions.md) →</sub>
