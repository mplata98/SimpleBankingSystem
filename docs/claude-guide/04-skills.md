# 4. Skills: the /implement-cr command

A **skill** is a packaged set of instructions that becomes a slash command. Type `/implement-cr`
and Claude loads [`.claude/skills/implement-cr/SKILL.md`](../../.claude/skills/implement-cr/SKILL.md)
and follows it.

Official docs: [Skills](https://code.claude.com/docs/en/skills). (Older Claude Code versions used
`.claude/commands/<name>.md` for custom slash commands; those still work, and skills are the
current form.)

## Skill vs. subagent

| | Skill | Subagent |
| --- | --- | --- |
| Runs in | The **main** session, in your conversation | Its **own** context |
| Can call subagents | Yes | No |
| Talks to you | Yes, can stop and ask | No, only returns a report |
| Good for | Orchestrating a multi-step process with approvals | One focused job |

That's why `/implement-cr` is a skill: it has to call four different agents in order and stop
twice for your approval. A subagent couldn't do either.

## How ours is defined

```markdown
---
name: implement-cr
description: Runs the full feature workflow for one change request (CR) ... Use only when the
  user runs /implement-cr or explicitly asks to implement a CR through the workflow.
argument-hint: [CR file in docs/project/inbox/ | feature folder]
---

# Implement a change request

Run the feature workflow for: **$ARGUMENTS**
...
```

| Field | Meaning |
| --- | --- |
| `name` | The command name: `/implement-cr` |
| `description` | What it does and when to use it. Claude can also pick a skill on its own based on this, so ours says "only when the user asks". |
| `argument-hint` | Shown in autocomplete after you type the command |
| `$ARGUMENTS` | Replaced with whatever you typed after the command |

## What the skill tells Claude to do

The body is a numbered procedure (steps 0 to 9) plus rules for the whole run:

- delegate each step to the named agent instead of doing it itself;
- call the scribe after every step;
- save review reports verbatim to the feature's `reviews/` folder;
- **stop and wait for you** at plan approval and commit approval;
- give up after two revision or fix rounds and ask you, instead of looping forever.

The full flow is on the next page.

## Using it

```
/implement-cr                                  # pick a CR from docs/project/inbox/
/implement-cr docs/project/inbox/transfers.md  # a specific CR
/implement-cr docs/project/features/002-transfers/   # resume a feature
```

---

<sub>← [3. Subagents](03-subagents.md) · [Guide index](README.md) · [5. The feature workflow](05-feature-workflow.md) →</sub>
