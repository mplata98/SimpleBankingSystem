# 2. Settings and permissions

Claude Code asks before it runs a command or edits a file, unless a permission rule says
otherwise. Rules live in JSON settings files.

Official docs: [Settings](https://code.claude.com/docs/en/settings) ·
[Permissions](https://code.claude.com/docs/en/permissions).

## The two project files

| File | In git? | Who it's for |
| --- | --- | --- |
| [`.claude/settings.json`](../../.claude/settings.json) | Yes | Everyone working on the repo: the shared rules |
| `.claude/settings.local.json` | No (listed in `.gitignore`) | Just you on this machine: personal overrides and experiments |

There is also a user-level `~/.claude/settings.json` that applies to all your projects. When the
same setting appears in several files, the more specific one wins:
`settings.local.json` > `settings.json` > your user settings. Permission lists (`allow`, `deny`)
are **combined** across all the files rather than replaced.

## Our rules

```json
{
  "attribution": {
    "commit": "",
    "pr": "",
    "sessionUrl": false
  },
  "permissions": {
    "allow": [
      "Bash(pytest:*)", "Bash(python -m pytest:*)",
      "Bash(ruff check:*)", "Bash(ruff format:*)", "Bash(mypy:*)",
      "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)"
    ],
    "deny": [
      "Read(./.env)",
      "Bash(git push:*)"
    ]
  }
}
```

- **allow:** commands Claude can run without asking. We allow only *safe, read-only or local*
  commands: the test, lint and type-check tools, and git commands that just look.
- **deny:** things Claude may never do, even if asked. Reading `.env` (where secrets would live)
  and `git push` (publishing is always the owner's job).
- **attribution:** by default Claude Code adds a `Co-Authored-By: Claude` trailer to commits, a
  "Generated with Claude Code" line to PR descriptions, and (in remote sessions) a session link.
  Empty strings and `sessionUrl: false` turn all of that off. The whole repo already documents
  how Claude was used, so a trailer on every commit adds nothing; `CLAUDE.md` makes it a hard rule
  too, so it also covers messages Claude writes by hand. (`attribution` replaced the older,
  deprecated `includeCoAuthoredBy` setting.)

How rules are evaluated: **deny first, then ask, then allow**; the first match wins. An allow rule
can never override a deny rule.

### Rule syntax

`Tool(specifier)`. For Bash, `Bash(pytest:*)` means "any command starting with `pytest`". The
newer, equivalent spelling is `Bash(pytest *)`; the docs use it and the permission prompt writes
it when you pick "don't ask again". Both work. Ours use the older `:*` form; new rules can use
either.

## Good practices we follow

- **Allow the boring, deny the irreversible.** Every allowed command is local and undoable;
  everything that publishes or touches secrets is denied.
- **Shared rules in `settings.json`, personal ones in `settings.local.json`.** If you click
  "Yes, and don't ask again" for something only you need, it belongs in the local file.
- **Change permissions deliberately.** Permission files decide what an AI may do on your machine.
  Edit them yourself, and review any change an agent proposes to them.
- **Agents get even less.** Subagents can be limited further with their `tools` list
  ([page 3](03-subagents.md)).

---

<sub>← [1. CLAUDE.md](01-claude-md.md) · [Guide index](README.md) · [3. Subagents](03-subagents.md) →</sub>
