# 3. Subagents

A **subagent** is a specialised assistant that the main Claude session hands a task to. It runs
in its **own context** (a fresh conversation), with its own instructions and only the tools you
give it, and returns a report when done.

Official docs: [Subagents](https://code.claude.com/docs/en/sub-agents).

## Why we use them

- **Focus:** each agent has one job and one set of instructions, instead of one long session
  juggling design, coding, reviewing and note-taking.
- **Independence:** the reviewer didn't write the code, so it reviews with fresh eyes.
- **Least privilege:** each agent gets only the tools its role needs (see the table below).
- **Clean context:** an agent can read many files without filling up the main conversation;
  only its report comes back.

## How one is defined

A Markdown file in `.claude/agents/`: a YAML header, then the system prompt.

```markdown
---
name: python-reviewer
description: Reviews either a feature plan (plan mode) or the implementation (code mode) ...
tools: Read, Grep, Glob, Bash
---

You are a senior Python developer and reviewer. ...
```

| Field | Meaning |
| --- | --- |
| `name` | How you and Claude refer to it ("use the python-reviewer agent") |
| `description` | When to use it. Claude reads this to decide which agent fits a task, so make it specific. |
| `tools` | The only tools the agent can use. Leave it out and the agent inherits everything; we never do. |
| *body* | The agent's instructions: role, what to read, how to work, what to return, limits. |

## Our four agents

| Agent | Job | Can write | Tools |
| --- | --- | --- | --- |
| [`architect`](../../.claude/agents/architect.md) | Turns the CR into `plan.md`; revises it after review | `plan.md` only | Read, Grep, Glob, Write, WebSearch, WebFetch |
| [`python-reviewer`](../../.claude/agents/python-reviewer.md) | Reviews the plan (plan mode) or the code (code mode) | nothing | Read, Grep, Glob, Bash (to run tests and linters) |
| [`developer`](../../.claude/agents/developer.md) | Implements the approved plan test-first; fixes findings | `src/`, `tests/`, listed docs | Read, Grep, Glob, Edit, Write, Bash |
| [`scribe`](../../.claude/agents/scribe.md) | Logs every step in `notes.md`; keeps the backlog | `docs/project/features/` only | Read, Grep, Glob, Bash, Write, Edit |

Tool lists are a hard limit; "can write" boundaries are instructions in the prompt. Both matter:
the reviewer *cannot* edit, while the scribe *is told* to stay in its folder.

## How we wrote the prompts

Every agent file follows the same shape, which keeps them predictable:

1. **Role and audience:** who it is, and that the owner is a Java developer learning Python.
2. **What to read first:** `CLAUDE.md`, the relevant docs and guide pages, the feature folder.
3. **How to work:** concrete steps (for example, the developer writes the failing test first).
4. **Output:** a fixed report format (the reviewer's *Must fix / Should fix / Nice to know* and a
   verdict) so the next step can use it.
5. **Limits:** what it must never do (commit, push, edit outside its area).

## Things to know

- **Subagents can't call other subagents.** The main session does the orchestration; see
  [page 4](04-skills.md) and [page 5](05-feature-workflow.md).
- **They start with no memory of your conversation.** Anything they need must be in the files
  they read or in the message that invokes them. That's why plans, reviews and notes are files.
- **Invoke them by name** in plain language: "use the architect agent to plan feature 002".
  `/agents` inside Claude Code lists them.

---

<sub>← [2. Settings and permissions](02-settings-and-permissions.md) · [Guide index](README.md) · [4. Skills](04-skills.md) →</sub>
