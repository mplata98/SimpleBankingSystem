---
name: implement-cr
description: Runs the full feature workflow for one change request (CR) in this repo - architect plan, plan review, owner approval, developer implementation, code review, fixes, scribe log after every step, commit on approval. Use only when the user runs /implement-cr or explicitly asks to implement a CR through the workflow.
argument-hint: [CR file in docs/project/inbox/ | feature folder]
---

# Implement a change request

Run the feature workflow for: **$ARGUMENTS**

You are the **orchestrator**. You don't design, write code or review yourself; you delegate each
step to the subagent named below, save its output, and call the `scribe` after every step.
Full workflow description: `docs/claude-guide/05-feature-workflow.md`.

## Rules for the whole run

- **Scribe after every step.** After each numbered step below, invoke the `scribe` subagent with
  the feature folder, the step name, and that step's full output (or the owner's words).
- **Save reviews verbatim** to `<feature>/reviews/plan-review-<n>.md` or
  `code-review-<n>.md` before calling the scribe.
- **Two hard stops for the owner:** plan approval (step 4) and commit (step 9). Never skip them,
  never treat a subagent's verdict as the owner's approval.
- **Loop limits:** at most 2 plan revisions and 2 fix rounds. If the reviewer still says
  `revise` / `needs rework` after that, stop and ask the owner.
- If any step fails or something is unclear, stop, tell the owner, and let the scribe log it.
- **The process is part of the deliverable.** This is a study project: the CR, the plan with its
  reasoning, every review and the scribe log are committed with the code, never deleted or
  tidied up afterwards.

## Steps

### 0. Set up the feature branch and folder

Every feature gets **its own branch**, `feature/NNN-slug` (the same name as its folder), and is
merged into `main` only through a pull request on GitHub, after CI passes.

New CRs wait in the inbox, `docs/project/inbox/` (every `.md` file there except `README.md`).

- **No argument:** list the CRs in the inbox. If there is exactly one, use it. If there are
  several, ask the owner which one and stop. If there are none, tell the owner to drop a CR in
  `docs/project/inbox/` and stop.
- **A CR file** (in the inbox or anywhere else):
  1. **Branch first, before changing anything.** Check `git status --short`: apart from new CR
     files in the inbox, the working tree must be clean; otherwise stop and ask the owner. Then
     `git switch main` and `git pull --ff-only` so the branch starts from an up-to-date `main`
     (if the pull fails, e.g. offline or diverged, stop and tell the owner).
  2. Pick the next free number: higher than every folder in `docs/project/features/` and every
     `feature/NNN-*` branch (`git branch -a`), so parallel features never collide. Choose a short
     kebab-case slug from the CR title.
  3. `git switch -c feature/NNN-slug`. Untracked CR files come along to the new branch.
  4. Create `docs/project/features/NNN-slug/` and copy the template files from
     `docs/project/features/_template/` into it **except `request.md`**, then **move** the CR
     file to `NNN-slug/request.md` (`git mv` if the file is tracked, otherwise a plain move). The
     owner's CR text becomes `request.md` unchanged, and the inbox no longer shows it. Move
     only this CR: other files in the inbox belong to other features and stay where they are.
- **A feature folder** (`docs/project/features/NNN-slug/`) that already has a `request.md`:
  resume it on its branch: `git switch feature/NNN-slug` (with a clean working tree).
- Call the **scribe**: step "Feature created", with the branch name, status **Requested**.

From here on, every change for this feature happens on `feature/NNN-slug`. Never commit feature
work to `main`.

### 1. Plan (architect)

Invoke the **architect** with the feature folder, asking it to write `plan.md` from `request.md`.
→ **scribe**: step "Plan", status **Planning**.

### 2. Plan review (python-reviewer, plan mode)

Invoke the **python-reviewer** in **plan mode** on the feature folder. Save the report as
`reviews/plan-review-<n>.md`.
→ **scribe**: step "Plan review <n>", status **Plan review**.

### 3. Plan revision (architect), only if needed

If the verdict is `revise`, or `approved with changes` with any *Must fix* item: invoke the
**architect** to revise the plan using the review, then go back to step 2.
→ **scribe**: step "Plan revision <n>".

When the verdict is `approved` (or `approved with changes` with only Should-fix/Nice-to-know
items you've passed on), set the plan status to **Reviewed**.

### 4. Owner approval (STOP)

Show the owner: the plan's design in a few bullets, open questions with the suggested defaults,
the files to be touched, and the final plan-review verdict. Ask them to approve, change or drop
the plan. **End your turn and wait.**

- Approved: set the plan status to **Approved**. → **scribe**: step "Plan approved", with the
  owner's exact words, status **In progress**.
- Changes requested: pass them to the **architect** (step 3), then review again (step 2).
- Dropped: → **scribe**: step "Dropped" with the owner's reason; finish.

### 5. Implementation (developer)

Invoke the **developer** with the feature folder. Keep its final report.
→ **scribe**: step "Implementation", with the developer's report.

### 6. Code review (python-reviewer, code mode)

Invoke the **python-reviewer** in **code mode** on the feature folder. Save the report as
`reviews/code-review-<n>.md`.
→ **scribe**: step "Code review <n>", status **Code review**.

### 7. Fixes (developer), only if needed

If the verdict is not `ready`: invoke the **developer** to fix the findings, passing the review
file path. → **scribe**: step "Fixes <n>". Then go back to step 6.

### 8. Final checks

Run `pytest`, `ruff check .`, `ruff format --check .` and `mypy` yourself and confirm all pass.

### 9. Commit approval (STOP)

Show the owner: what was built, `git status --short`, the final review verdict, any open
Should-fix items or deviations from the plan, and a proposed commit message
("Add <feature> (CR-NNN)"). Ask whether to commit. **End your turn and wait.**

- Approved:
  1. → **scribe**: step "Commit approved", with the owner's words and the commit message,
     status **Done**. This is the final step, so the scribe also writes the summary. Doing this
     *before* the commit means the record goes into the same commit as the code.
  2. Stage the code **and the whole process record** together: `src/`, `tests/`, changed docs,
     the entire feature folder (`request.md`, `plan.md`, `reviews/`, `notes.md`), the backlog
     `docs/project/features/README.md`, and the CR's removal from `docs/project/inbox/`.
  3. If `pyproject.toml` changed, run `pip-audit --skip-editable`; on any finding, stop and
     report it to the owner.
  4. Commit with a **Conventional Commit** message (rules in `CLAUDE.md`, Git section): usually
     `feat: add <feature> (CR-NNN)`; `fix: ...` for a bug-fix CR; `feat!: ...` plus a
     `BREAKING CHANGE:` footer if it breaks existing behaviour or the API. Add a short body. **No**
     `Co-Authored-By` trailer, "Generated with Claude Code" line or session link: see the hard
     rule in `CLAUDE.md`. The gitleaks pre-commit hook scans the commit; if it blocks, fix the
     file, log it with the scribe, tell the owner, and never use `--no-verify`. Then check
     `git status --short`: nothing from this feature may be left unstaged.
  5. Confirm with `git branch --show-current` that the commit is on `feature/NNN-slug`.
  6. Don't push, open the PR or merge: `.claude/settings.json` denies `git push`, and merging is
     the owner's decision after CI. Hand over with the steps in "Finish".
- Not approved: do what the owner asks instead, and log it with the scribe.
- Dropped at any point: the scribe writes the "Dropped" entry and summary, and (with the owner's
  approval) the feature folder is still committed. Dropped ideas are part of the record too.

## Finish

Tell the owner in a few lines: the feature status, the commit and branch, where the record is
(`<feature>/notes.md`), and the next steps, which are theirs:

1. **Publish the branch:** VS Code Source Control → *Publish Branch* / *Sync Changes*
   (or `git push -u origin feature/NNN-slug`).
2. **Open a pull request** from `feature/NNN-slug` into `main` on GitHub (VS Code and GitHub
   both offer a button after the push). Suggest a **Conventional Commit title**, the same as the
   commit subject (`feat: add <feature> (CR-NNN)`), and a short description linking
   `docs/project/features/NNN-slug/`, with no AI attribution. The PR-title check enforces the
   format.
3. **Wait for CI and the security scan** on the PR. If something fails, the owner can ask Claude
   to fix it on the same branch.
4. **Squash-merge on GitHub** (the PR title becomes the commit on `main`), then locally
   `git switch main` and `git pull`. release-please then adds the change to the open Release PR.
