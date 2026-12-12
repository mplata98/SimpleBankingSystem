# 5. The feature workflow

Every feature in this repo goes through the same flow, from a change request (CR) to a commit.
`/implement-cr` ([page 4](04-skills.md)) runs it; the agents ([page 3](03-subagents.md)) do the
work; you approve twice.

## Where things live

```
docs/project/
├── inbox/                     # 1. you drop new CRs here
│   └── transfers.md
└── features/
    ├── README.md              # the backlog: every feature and its status
    ├── _template/             # starting files for a new feature
    └── 002-transfers/         # 2. /implement-cr moves the CR here
        ├── request.md         #    your CR, unchanged
        ├── plan.md            #    architect
        ├── reviews/           #    python-reviewer reports, saved verbatim
        │   ├── plan-review-1.md
        │   └── code-review-1.md
        └── notes.md           #    scribe: a log entry per step + final summary
```

The [inbox](../project/inbox/README.md) only ever holds work that hasn't started; the
[backlog](../project/features/README.md) shows everything else.

## The flow

```
CR in inbox/
    │  /implement-cr creates branch feature/NNN-slug from main,
    │  and moves the CR to features/NNN-slug/request.md
    ▼
architect ──▶ plan.md ──▶ reviewer (plan mode) ──revise?──▶ architect (max 2 rounds)
                                 │ approved
                                 ▼
                     ⏸  YOU approve the plan
                                 │
                                 ▼
             developer ──▶ code + tests ──▶ reviewer (code mode) ──rework?──▶ developer (max 2 rounds)
                                                   │ ready
                                                   ▼
                                       ⏸  YOU approve the commit
                                                   │
                                                   ▼
                                     commit on feature/NNN-slug
                                                   │
                                                   ▼
                          YOU push the branch, open a PR, CI runs, YOU squash-merge into main
                                                   │
                                                   ▼
                       release-please adds it to the Release PR; YOU merge that to release

scribe ✎ logs to notes.md after every box above
```

| Step | Who | Output | Backlog status |
| --- | --- | --- | --- |
| 0. Feature created | orchestrator | branch `feature/NNN-slug` from `main`; `features/NNN-slug/`, CR moved in as `request.md` | Requested |
| 1. Plan | architect | `plan.md` (Draft) | Planning |
| 2. Plan review | python-reviewer (plan) | `reviews/plan-review-N.md` | Plan review |
| 3. Plan revision (if needed) | architect | updated `plan.md` | Plan review |
| 4. **Plan approval** | **you** | plan marked Approved | In progress |
| 5. Implementation | developer | code, tests, developer report | In progress |
| 6. Code review | python-reviewer (code) | `reviews/code-review-N.md` | Code review |
| 7. Fixes (if needed) | developer | fixed code | Code review |
| 8. Final checks | orchestrator | pytest, ruff, mypy all green | Code review |
| 9. **Commit approval** | **you** | commit on the feature branch | Done |
| 10. Pull request | **you** | push the branch, open a PR into `main`, merge after CI passes | Done |

After every step, the scribe appends an entry to `notes.md`: what happened, decisions, and links
to what was produced. When you approve the commit (or drop the feature) it also writes the
summary: what changed, deviations from the plan, review outcome, tests, lessons learned and
follow-ups.

## Everything is committed

This is a study project, so the record of *how* a feature was built is as much a deliverable as
the code. The commit for a feature contains, together:

- the code and tests,
- the CR (`request.md`, and its removal from the inbox),
- the plan, including the architect's **reasoning and rejected alternatives**,
- every review report in `reviews/`,
- the scribe's complete `notes.md` and the updated backlog.

That's why the scribe writes its final summary *before* the commit, not after. Nothing in the
record is deleted or tidied up later; a dropped feature is committed too. Only local
configuration (`.claude/settings.local.json`, `.env`, `.venv/`) is git-ignored.

## Branches and pull requests

Each feature lives on its own branch, `feature/NNN-slug`, named after its folder.
`/implement-cr` creates it from an up-to-date `main` *before* touching anything, and every
change for the feature, including the process record, is committed there. Nothing goes
straight to `main`.

When the commit is done, the rest is yours:

1. Publish the branch (VS Code *Publish Branch* / *Sync Changes*, or
   `git push -u origin feature/NNN-slug`).
2. Open a pull request into `main` on GitHub.
3. CI and the security scan run on the PR. If something fails, ask Claude to fix it on the
   same branch and push again.
4. Squash-merge on GitHub, then `git switch main` and `git pull` locally.

Commit messages and PR titles follow **Conventional Commits** (`feat: add transfers (CR-003)`):
`/implement-cr` writes them that way, a CI check enforces the PR title, and release-please uses
them to bump the version and write `CHANGELOG.md`. See
[development: commit messages and releases](../project/development.md#commit-messages-conventional-commits).

Why: `main` always holds reviewed, CI-tested work; the PR page becomes one more readable record
of the feature (diff, checks, discussion); and separate branches let features be developed in
parallel later. Feature numbers are picked higher than every existing folder *and* every
`feature/*` branch, so parallel features never collide.

## The orchestration model

Subagents can't call each other, so the **main session is the orchestrator**. It never designs,
codes or reviews itself; it passes each step's output to the next agent and to the scribe, and
it is the only one that talks to you. The `/implement-cr` skill is simply that orchestration
written down.

## Running it

**One command:** drop a CR into `docs/project/inbox/` and run `/implement-cr`. Reply in the chat
at the two pauses: approve, ask for changes, or drop the feature.

**By hand:** you can drive each step yourself, e.g. "use the architect agent to plan feature
002", "use the python-reviewer in plan mode on feature 002", "use the scribe to log the plan
review". Remember to call the scribe after each step.

For a tiny change (a typo, a one-line fix), skip the workflow but still run the python-reviewer
in code mode.

---

<sub>← [4. Skills](04-skills.md) · [Guide index](README.md) · [6. Good practices](06-good-practices.md) →</sub>
