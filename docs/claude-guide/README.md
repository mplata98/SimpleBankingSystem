# Claude guide

How this repository is set up to work with [Claude Code](https://code.claude.com/docs), written
from what we actually use here. It is not a full Claude Code reference: each page covers one
feature as this repo uses it, with links to the official docs for the rest.

| Path | What it is | Page |
| --- | --- | --- |
| `CLAUDE.md` | Project instructions Claude reads at the start of every session | [1](01-claude-md.md) |
| `.claude/settings.json` | Shared permission rules (committed) | [2](02-settings-and-permissions.md) |
| `.claude/settings.local.json` | Your personal overrides (git-ignored) | [2](02-settings-and-permissions.md) |
| `.claude/agents/` | Subagents: architect, python-reviewer, developer, scribe | [3](03-subagents.md) |
| `.claude/skills/implement-cr/` | The `/implement-cr` command that runs the feature workflow | [4](04-skills.md) |
| `docs/project/inbox/`, `docs/project/features/` | Where CRs arrive and where each feature's record lives | [5](05-feature-workflow.md) |

## Pages

1. [CLAUDE.md: project instructions](01-claude-md.md)
2. [Settings and permissions](02-settings-and-permissions.md)
3. [Subagents](03-subagents.md)
4. [Skills: the /implement-cr command](04-skills.md)
5. [The feature workflow](05-feature-workflow.md): inbox, agents, approvals, scribe log
6. [Good practices we follow](06-good-practices.md)

**Rule for this folder:** when the project adopts a new Claude Code feature (a hook, an MCP
server, a new agent or skill, ...), add or update a page here describing how *we* use it.

---

<sub>[All docs](../README.md) · [Back to README](../../README.md)</sub>
