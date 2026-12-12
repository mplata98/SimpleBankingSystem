# 6. Good practices we follow

Lessons from setting up and working in this repo with Claude Code. Each one says what we do and
where you can see it.

## Repository setup

- **Keep AI files apart from the code.** `CLAUDE.md` and `.claude/` hold everything for Claude;
  `src/` and `tests/` hold the Python. Anyone can tell at a glance which is which, and
  application code never ends up in `.claude/`.
- **Write the standards once, for humans and agents.** The Python guide pages 06 to 09 are both
  learning material and the coding standard the agents follow. `CLAUDE.md` links to them instead
  of repeating them.
- **Keep `CLAUDE.md` short and update it with the code** ([page 1](01-claude-md.md)).
- **Make the tooling the referee.** pytest, ruff, mypy and the coverage threshold decide whether
  code is acceptable, locally and in CI. Agents are told to run them; nobody has to take an
  agent's word that the code works.

## Control and safety

- **Write commit messages machines can read.** Conventional Commits let release-please version
  and document releases automatically; the agents write them that way, and CI checks PR titles.
- **Work on a branch, merge through a PR.** Every feature has its own `feature/NNN-slug` branch;
  `main` only changes through a pull request you merge after CI passes.
- **A human approves the irreversible steps.** The plan before coding, and every commit. `git push`
  is denied in settings, so publishing is always your action ([page 2](02-settings-and-permissions.md)).
- **Least privilege for every agent.** The reviewer can't edit, the architect can't run code, the
  scribe only writes its records ([page 3](03-subagents.md)).
- **Deny access to secrets.** `.env` is unreadable for Claude and ignored by git.
- **Review permission changes yourself.** Settings files decide what Claude may do; treat edits
  to them like edits to a firewall.
- **Never write secrets or private info, and let a tool enforce it.** `CLAUDE.md` makes it a
  hard rule for every file an agent writes (env vars for secrets, obvious placeholders in docs).
  Rules depend on the AI following them, so a gitleaks **git pre-commit hook** blocks any commit
  that contains secrets, emails, home paths or private IPs, whoever makes it, and CI scans the
  history again. Claude is told never to bypass the hook with `--no-verify`. (This is a *git*
  hook, not a Claude Code hook; see [development](../project/development.md#secret-scanning-gitleaks).)
- **Audit dependencies.** `pip-audit` runs whenever a dependency changes and in CI every week.

## Working with agents

- **Put everything in files.** Agents start with no memory of your chat, so requests, plans,
  reviews and notes are files they can read. This also gives you a permanent record.
- **Commit the process, not just the result.** CRs, plans with their reasoning, reviews and the
  scribe log go into git with the code. Anyone can see how the AI was directed, what it got
  wrong, and how it was corrected ([page 5](05-feature-workflow.md#everything-is-committed)).
- **Give each agent one job and a fixed report format**, so the next step can rely on its output.
- **Bound the loops.** Revision and fix rounds stop after two, and then ask you.
- **Record as you go, not at the end.** The scribe logs after every step, so decisions and
  deviations are written down while they're fresh.
- **Read the reviews even when they pass.** The *Nice to know* findings are where most of the
  learning is.

## Accuracy

- **Check version-specific facts against current sources.** Library versions, GitHub Action
  versions and tool syntax change; we verified them (web search, release pages, a throwaway
  prototype) before writing them into docs or config, and the architect is allowed to do the
  same.
- **Prototype before documenting a pattern.** The FastAPI testing pattern in the Python guide was
  run as a small test first, so the documented code is known to work.

---

<sub>← [5. The feature workflow](05-feature-workflow.md) · [Guide index](README.md)</sub>
