# Notes for CR-011: Authentication and roles

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add authentication and roles (CR-011)` on `feature/011-authentication-and-roles`, stacked on `feature/010-api-money-and-statements` (`ca819eb`); hash not known at recording time.

Added users with logins and two roles, `ADMIN` and `CUSTOMER`: a sync `User` domain class with an
Argon2 `PasswordHash`, a `UserRepository` reached as `uow.users`, and logins created together with
clients (or the first admin at startup, from `BANKING_*` settings). The API now issues HS256 JWTs at
`POST /api/v1/auth/token` and requires a bearer token on every other route: role checks are router
dependencies (403), ownership checks are in `Bank` ("not yours" is the same 404 as "not found"),
and `Bank` methods take a keyword-only `actor: User`. New `GET /me` and `GET /me/accounts`;
`SYSTEM_USER_ID` is gone.

## What changed

| File | Change |
| --- | --- |
| `pyproject.toml` | New dependencies `pyjwt>=2.15`, `pwdlib[argon2]>=0.4`, `pydantic-settings>=2.16` (pip-audit clean). |
| `src/banking/user.py` | **New:** `User`, `Role`, `PasswordHash` (`NewType`), username length constants and `USERNAME_PATTERN`; public `normalize_username` (code review S2). |
| `src/banking/exceptions.py` | Five new exceptions, including `InvalidUsernameError`, `UsernameTakenError` and `UserNotFoundError`. |
| `src/banking/repositories.py` | New `UserRepository` Protocol. |
| `src/banking/unit_of_work.py` | `users` property on the Unit of Work Protocol. |
| `src/banking/in_memory/user_repository.py` | **New:** `InMemoryUserRepository`. |
| `src/banking/in_memory/unit_of_work.py`, `in_memory/__init__.py` | `users` store, staging, `apply`, repr; export the new class. |
| `src/banking/bank.py` | `_users_lock` around `create_client` and `create_admin`; `get_user`, `get_user_by_username`; keyword-only `actor` on account methods, `performed_by` on `open_account`; `_require_accessible` and module-level `_require_access` (ownership before locking). |
| `src/banking/transaction.py` | `SYSTEM_USER_ID` removed. |
| `src/banking/__init__.py` | Exports `User`, `Role`, `PasswordHash` and the new exceptions. |
| `src/banking/api/paths.py` | **New:** `API_PREFIX` (moved from `main.py`) and `TOKEN_URL`, avoiding a circular import. |
| `src/banking/api/settings.py` | **New:** pydantic-settings `Settings` (`BANKING_` prefix, `SecretStr` secrets, key-length and `admin_username` validators). |
| `src/banking/api/security.py` | **New:** Argon2 hashing, `warm_up`, timing-safe `authenticate` (dummy hash), JWT create/decode with a pinned algorithm. |
| `src/banking/api/dependencies.py` | `oauth2_scheme`, `get_settings`, `get_current_user` / `CurrentUserDep`, `require_admin` / `AdminDep`. |
| `src/banking/api/errors.py` | 401 / 403 mappings with `WWW-Authenticate: Bearer`; new domain exception mappings. |
| `src/banking/api/schemas/problems.py` | Four new `ErrorCode` members. |
| `src/banking/api/schemas/auth.py`, `schemas/users.py` | **New:** `TokenOut`, `UserOut`. |
| `src/banking/api/schemas/clients.py` | `ClientCreate` gains `username` and `password`, with `hide_input_in_errors`. |
| `src/banking/api/routes/auth.py`, `routes/me.py` | **New** routers: `POST /auth/token`, `GET /me`, `GET /me/accounts`. |
| `src/banking/api/routes/__init__.py`, `clients.py`, `accounts.py`, `transfers.py`, `admin.py` | Role guards, `actor=` / `performed_by=`, password hashing in a thread on client creation. |
| `src/banking/api/main.py` | Lifespan reads `Settings`, creates the first admin, runs `warm_up`; includes the new routers. |
| `tests/helpers.py` | `TEST_USER_ID`, `TEST_SECRET_KEY` (64 characters), `TEST_PASSWORD`, `TEST_PASSWORD_HASH` (one real hash, built at import), `stored_user_id()`. |
| `tests/conftest.py` | `settings`, `admin`, `customer` fixtures; logins on `opened_account` / `opened_other_account`; `api` = admin client, plus `customer_api`, `anonymous_api`; named `clean_environment` fixture. |
| `tests/test_user.py`, `tests/in_memory/test_in_memory_user_repository.py` | **New:** domain and repository tests, including `normalize_username`. |
| `tests/api/test_api_auth.py`, `test_api_me.py`, `test_api_security.py`, `test_api_settings.py` | **New:** login, `/me`, token and hashing, settings tests (including the `admin_username` validator). |
| `tests/test_bank.py` | Logins on `create_client`, uniqueness and lock race, user lookups, `actor=` everywhere, ownership tests. |
| `tests/api/test_api_dependencies.py`, `test_api_main.py`, `test_api_errors.py` | Current-user and admin dependencies, lifespan bootstrap, route table, auth on every route, 403 table, `WWW-Authenticate`. |
| `tests/api/test_api_clients.py`, `test_api_accounts.py`, `test_api_transfers.py`, `test_api_admin.py` | Login fields, ownership 404s, transfers to foreign accounts, `performed_by`. |
| `tests/test_exceptions.py`, `tests/test_package.py` | New exceptions and `__all__`. |
| `tests/test_account.py`, `test_statement.py`, `test_report.py`, `test_transaction.py`, `tests/in_memory/test_in_memory_{account_repository,transaction_repository,unit_of_work}.py` | `SYSTEM_USER_ID` replaced by `TEST_USER_ID`; users in the unit of work. |
| `docs/project/architecture.md` | Package layout, `User`, security details (Q1, Q2, Q4, Q6 to Q8, Q15), exception tree, `Bank` signatures and check order, `admin_username` validation. |
| `docs/project/api-errors.md` | `not_authenticated`, `forbidden`, `invalid_username`, `username_taken`; 401/403; check order; Q8 disclosure note. |
| `docs/project/development.md` | New Configuration section (`BANKING_*`, `.env`, key generation); gitleaks hook documented as staged-only, plus a working-tree scan (code review S1). |
| `docs/python-guide/09-fastapi.md` | New §8 Authentication and authorization (incl. the `admin_username` validator). |
| `docs/python-guide/08-async.md` | §5 user-creation lock; §6 Argon2 through `asyncio.to_thread`, arguments evaluated on the loop. |
| `docs/python-guide/07-testing.md` | Testing a cached function via `cache_info()` / `cache_clear()`; auth fixtures; `monkeypatch` for settings. |
| `docs/python-guide/06-pythonic-practices.md` | `NewType` vs `type` alias (`PasswordHash`); snippets updated. |
| `docs/python-guide/04-dev-tools.md` | `SYSTEM_USER_ID` mention; gitleaks hook scans staged changes only (code review S1). |
| `docs/python-guide/README.md`, `README.md` | Guide 09 description mentions authentication; root README points to the `BANKING_*` configuration. |
| `.pre-commit-config.yaml` | Comment only: `pre-commit run --all-files` still scans only staged changes with gitleaks. Hook and rules unchanged. |
| `docs/project/features/011-authentication-and-roles/` | `request.md` (moved from the inbox unchanged), `plan.md`, `reviews/`, `notes.md`. |
| `docs/project/features/README.md` | Backlog row 011. |

## Decisions and deviations from the plan

Design decisions (plan Q1 to Q16, pre-approved under the owner's autopilot instruction):

- **Q1, where authorization lives (flagged):** role checks are router dependencies
  (`require_admin`, 403 `forbidden`); ownership checks are in `Bank` (`_require_access`, before
  locking), so "not yours" raises the same `AccountNotFoundError` (404) as "not found". No owner
  reply recorded.
- **Q2, `Bank` API (flagged):** a required keyword-only `actor: User` replaces `performed_by` on
  `deposit` / `withdraw` / `transfer` and is added to `get_account` and `statement`;
  `open_account` gains `performed_by`. `create_client` / `rename_client` get no "who" parameter
  until CR 13's audit log (departs from the CR 05 note). No owner reply recorded.
- **Q8, receiver disclosure on transfers (flagged):** unknown receiver 404, closed 409, other
  currency 422, accepted as real banks do. No owner reply recorded.
- **Q3:** `SYSTEM_USER_ID` removed from `src/`.
- **Q4 and plan review 1 S3:** usernames 3 to 32 ASCII characters, case-insensitive;
  `get_user_by_username` treats a malformed or look-alike name as not found (same login 401).
- **Q5:** passwords 15 to 128 characters, checked at the API edge only.
- **Q6, Q7:** HS256 JWT with required `sub` / `iat` / `exp`, algorithm pinned, 30-minute default,
  no role in the token; one `401 not_authenticated` with `WWW-Authenticate: Bearer`.
- **Q9, Q10:** `Settings` read in the lifespan, not at import; first admin created at every
  startup from `BANKING_ADMIN_USERNAME` / `BANKING_ADMIN_PASSWORD`.
- **Q11 to Q13, Q16:** `/me` and `/me/accounts` shapes; `POST /clients` unchanged except the login
  fields; inactive users operate nothing; `api` fixture is the admin's client, plus `customer_api`
  and `anonymous_api`.
- **Q14:** Argon2id (pwdlib) always in `asyncio.to_thread`; `PasswordHash` is a `NewType`.
- **Q15 and plan review 1 S5:** one `_users_lock` held around the unit of work and commit in both
  `create_client` and `create_admin`.
- **Plan review 1 S6:** one real `TEST_PASSWORD_HASH` built at import of `tests/helpers.py`
  instead of a fake hash string, because pwdlib raises `UnknownHashError` (a 500) on an
  unparseable hash.
- **Plan review 1 N12:** new `src/banking/api/paths.py` for `API_PREFIX` and `TOKEN_URL`.
- **Plan review 1 N7 / plan review 2 S1:** `warm_up()` in the lifespan, tested after
  `_dummy_hash.cache_clear()` (mutation K).
- **Plan review 2 S2:** a named, non-autouse `clean_environment` fixture in `tests/conftest.py`
  (prefix match on upper-cased names, `chdir(tmp_path)`).
- **Plan revision 3** applied by the orchestrator as a binding note rather than a third review
  round, because the round-2 findings were small test-step changes.
- **Code review S2:** one public `normalize_username`, reused by the `Settings` validator, rather
  than a second copy of the pattern.
- **Branching:** stacked on the CR-010 branch, not on `main` (owner's choice).

Deviations during implementation (all judged justified in code review 1):

1. `get_user` and `get_user_by_username` moved to step 5.
2. Test constants added earlier than planned.
3. The taken-username repository test split in two.
4. An empty username at login gives 422 (FastAPI treats an empty form field as missing); pinned by a test.
5. The login test in step 9; steps 9 and 10 done together.
6. The "records the logged-in user" test split across two files.
7. The `test_user` fixture uses a placeholder `PasswordHash`.
8. Extra tests for mutations C and D (`stored_user_id()` helper, two `decode_access_token` unit tests).
9. Extra lines in the root `README.md`.
10. Not reported by the developer (code review N7): `test_expired_token_detail_says_expired` folded
    into the parametrized bad-token table, plus extra `other-scheme` and `HS512` cases.
11. Review fixes: an unrequested comment-only correction in `.pre-commit-config.yaml`.
12. No second code review round after the fixes (small, verified by the orchestrator; CR 10 precedent).

## Review outcome

- **Plan review 1 M1** (`settings` fixture failed `mypy --strict`): resolved in revision 2; every
  field passed explicitly with `SecretStr(...)`, no `_env_file`; new test that explicit settings
  ignore the environment.
- **Plan review 1 S1** (key-length warning): 64-character `TEST_SECRET_KEY`.
- **Plan review 1 S2** (missing bad tokens): `alg-none`, `tampered-signature`, `empty` cases added.
- **Plan review 1 S3** (malformed / look-alike usernames): pattern check in `get_user_by_username`, only `UserNotFoundError`.
- **Plan review 1 S4** (dummy-hash path untested): tested through `_dummy_hash.cache_info()`; mutation J.
- **Plan review 1 S5** (`create_admin` unlocked): takes `_users_lock`; race test parametrized; mutation G.
- **Plan review 1 S6** (fake hash gives a 500): one real `TEST_PASSWORD_HASH`; `UnknownHashError` documented and tested.
- **Plan review 1 S7** (environment leaks into tests): variables deleted per test (refined by plan review 2 S2).
- **Plan review 1 S8** (duplicated "not yours = not found"): one `_require_access` helper; mutation B.
- **Plan review 1 S9** (dependency notes): PyJWT floor 2.15, `pwdlib[argon2]>=0.4`.
- **Plan review 2 S1** (warm-up test could never fail): `cache_clear()` in Arrange; mutation K.
- **Plan review 2 S2** (autouse fixture too narrow, missed lower-case names): named `clean_environment` fixture in `conftest.py`, used in three files.
- **Code review 1:** verdict Ready, no Must fix.
  - **S1** (gitleaks hook scans only staged changes, so "gitleaks clean" checked almost nothing):
    `development.md` and guide 04 now say so and give a working-tree scan over `git ls-files`
    (203 files, clean).
  - **S2** (`admin_username` not validated in `Settings`): `@field_validator` using
    `normalize_username`; 7 tests; mutation L killed.
  - Nice to know N1 to N5 kept as follow-ups or noted; N6 and N7 recorded in lessons and deviations.

## Tests

- 838 tests pass (584 before this CR, +254); coverage 100% (all changed modules included).
- `ruff check .` and `ruff format --check .` clean; `mypy` clean (72 files); release guard passes;
  `pip-audit --skip-editable` clean after the new dependencies; gitleaks working-tree scan clean
  (203 files).
- Mutations A to L all killed and reverted (C and D only after the `stored_user_id()` fix); the
  reviewer also killed about 12 mutations of their own.
- Suite time rose from about 4 s to about 11 s (Argon2 hashing in tests).

## Lessons learned

- **OAuth2 password flow, JWT claims and pinning the algorithm** (`alg: none`, tampered signatures):
  [09 OAuth2 password flow](../../../python-guide/09-fastapi.md#the-oauth2-password-flow),
  [09 JWT](../../../python-guide/09-fastapi.md#jwt-what-is-in-the-token-and-the-pinned-algorithm).
- **Authentication vs authorization; role checks on the router, ownership in the service, "not
  yours" = 404:** [09 role checks](../../../python-guide/09-fastapi.md#role-checks-on-the-router),
  [09 ownership](../../../python-guide/09-fastapi.md#ownership-not-yours-is-not-found).
- **Dependencies run before body validation** (401/403 before 422):
  [09 dependencies run first](../../../python-guide/09-fastapi.md#dependencies-run-before-the-body-is-validated).
- **pydantic-settings, `SecretStr`, init-argument priority, field validators that reuse a domain
  rule (only `ValueError` becomes a `ValidationError`):**
  [09 settings](../../../python-guide/09-fastapi.md#settings-from-the-environment).
- **Timing-safe login with a dummy hash:**
  [09 OAuth2 password flow](../../../python-guide/09-fastapi.md#the-oauth2-password-flow).
- **CPU-heavy work in `asyncio.to_thread`; arguments are evaluated on the loop:**
  [08 §6 never block the event loop](../../../python-guide/08-async.md#6-never-block-the-event-loop).
- **One lock per invariant, held by every writer (usernames), and `functools.cache` is not a lock
  (code review N3):** [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **`NewType` vs a `type` alias (`PasswordHash`):** [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **Truthiness can be more correct than `is None`** (`if not token`, code review N2):
  [06 §9 idioms](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony).
  Not covered for this case in the guide; see follow-ups.
- **Testing a cached function with `cache_info()` / `cache_clear()`; process-wide caches make
  tests pass whatever the code does:** [07 §8 what to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not).
- **`monkeypatch` for environment and working directory; a named, not autouse, fixture:**
  [07 §7 mocks](../../../python-guide/07-testing.md#7-mocks-and-test-doubles),
  [07 §10 API tests](../../../python-guide/07-testing.md#api-tests).
- **Each negative test should fail for exactly one reason** (`stored_user_id()`, mutations C and D,
  code review N6): [07 §8 what to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not).
  Mutation checking itself is not described in the guide; see follow-ups.
- **What a gitleaks pre-commit hook really scans** (staged only; `gitleaks dir` takes one path and
  ignores `.gitignore`): [04 git hooks](../../../python-guide/04-dev-tools.md#git-hooks-with-pre-commit).
- **AI workflow:** a "clean" check is only as good as what it scanned (code review S1); the
  reviewer's throwaway prototype verified risky claims before coding (mypy on `Settings()`, 401
  before 422, gitleaks on placeholders); small round-2 findings applied as a binding plan note;
  no second code review for small verified fixes:
  [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [the orchestration model](../../../claude-guide/05-feature-workflow.md#the-orchestration-model).

## Follow-ups

- **Faster tests:** the suite now takes about 11 s (from about 4 s) because of Argon2 hashing; use
  a cheaper test hasher (for example lower Argon2 parameters in tests) or fewer real logins.
- **Rate limiting and a hashing semaphore:** add login rate limiting or lockout after failed
  logins, plus an `asyncio.Semaphore` around hashing so login floods can't exhaust memory
  (about 64 MiB per verify); also bound the login form field lengths (code review N4).
- **CR 14, `UserNotFoundError` → 401 (code review N1, plan review 1 N9):** revisit the mapping so
  the fallback detail can't show a user ID if it ever reaches a client.
- **Code review Nice to know:** N3 (`functools.cache` can compute the dummy hash twice under a
  race; harmless, document or accept); N5 (`admin_password` stays in `app.state.settings` for the
  life of the process; consider hashing it and dropping the secret after startup).
- **Rebase:** rebase `feature/011-authentication-and-roles` onto `main` once CR 9 and CR 10 are
  merged, before opening the PR.
- **Guide update:** describe mutation checking (what it is, how we run A to L, "fail for exactly
  one reason") in `docs/python-guide/07-testing.md` §8, and the truthiness-vs-`is None` choice in
  06 §9 or §10.
- **Owner check:** give an explicit decision on the flagged defaults Q1, Q2 and Q8 (none recorded).

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator), 2026-12-13 10:39

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - `/implement-cr` ran under the owner's autopilot instruction.
  - `docs/project/inbox/11-authentication-and-roles.md` was moved unchanged to `request.md` (git shows it as a rename).
  - `plan.md` and `notes.md` were copied from `_template/`; `reviews/` was created.
  - Branch `feature/011-authentication-and-roles` was created from `feature/010-api-money-and-statements` (commit ca819eb), not from `main`, stacked as the owner asked.
  - `request.md` names only CR 10 as a dependency; it does not mention CR 16 (SQLite persistence, which the owner dropped), so nothing in the CR needed to change.
- **Decisions:** Stack the branch on the CR-010 branch instead of an up-to-date `main` (owner's choice, so CR-011 can build on CR-010's endpoints before CR-010 is merged).
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 10:58

- **Outcome:** `plan.md` revision 1 written, status Draft; Q1 to Q16 have defaults the owner pre-approved under autopilot; Q1, Q2 and Q8 flagged to the owner.
- **What happened:**
  - Domain: new sync `User` class in `src/banking/user.py` (username, Argon2 `PasswordHash` `NewType` over `str`, role `ADMIN`/`CUSTOMER`, `is_active`, `client_id` for customers only), stored through a new `UserRepository` reached as `uow.users`. Username rules (Q4): 3 to 32 ASCII characters, case-insensitive, `InvalidUsernameError` / `UsernameTakenError`.
  - Authorization (Q1, flagged): role checks are router dependencies (`require_admin`, 403 `forbidden`); ownership checks are in `Bank` (`_require_accessible`, before locking), so "not yours" is the same `AccountNotFoundError` (404) as "not found". `Bank`'s API (Q2, flagged): a required keyword-only `actor: User` replaces `performed_by` on `deposit` / `withdraw` / `transfer` and is added to `get_account` and `statement`; `open_account` gains `performed_by`; `SYSTEM_USER_ID` is removed from `src/` (Q3). `create_client` also stores the login, under a `_users_lock` held around the unit of work including its commit (Q15).
  - Security: Argon2id hashing via pwdlib, always in `asyncio.to_thread` (Q14); PyJWT HS256 tokens with `sub`/`iat`/`exp` required, algorithm pinned, 30-minute default lifetime, no role in the token (Q6); one `401 not_authenticated` code with `WWW-Authenticate: Bearer` (Q7). Passwords 15 to 128 characters, API edge only (Q5). Receiver disclosure on transfers (Q8, flagged): unknown 404, closed 409, other currency 422, accepted as real banks do.
  - Configuration: pydantic-settings `Settings` with the `BANKING_` prefix, read in the lifespan, not at import (Q9); the first admin is created from `BANKING_ADMIN_USERNAME` / `BANKING_ADMIN_PASSWORD` at every startup (Q10). New routes `POST /api/v1/auth/token`, `GET /me`, `GET /me/accounts` (Q11). The `api` test fixture becomes the admin's client; new `customer_api` and `anonymous_api` fixtures (Q16).
  - New dependencies `pyjwt>=2.15`, `pwdlib[argon2]>=0.3`, `pydantic-settings>=2.16`, each followed by `pip-audit --skip-editable` in the implementation steps. Test plan maps every acceptance criterion to named tests, plus mutation checks A to I (step 13).
- **Decisions:** The flagged defaults Q1, Q2 and Q8 are consistent with the agreed design in `docs/project/architecture.md` (OAuth2 + JWT, `ADMIN`/`CUSTOMER` roles), so they don't change it. Q2 departs from the CR 05 note: `create_client` and `rename_client` get no "who" parameter until CR 13's audit log, because they record nothing about it yet.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 11:06

- **Outcome:** Approved with changes: 1 Must fix, 9 Should fix, 13 Nice to know. The reviewer calls the security design sound.
- **What happened:**
  - The reviewer checked `plan.md` revision 1 against the CR, `architecture.md`, `CLAUDE.md`, guide pages 06 to 09, the current code and CRs 12 to 15. A throwaway prototype was built in a scratch virtualenv outside the repository (the project `.venv` was not touched).
  - Prototype confirmed: 401/403 are returned before 422 (even with a route-level user dependency declared after the path parameters); JWT decoding with the pinned algorithm rejects every bad token tried; `Settings()` needs `# type: ignore[call-arg]` under mypy strict; gitleaks passes the planned placeholders (a literal `eyJ...` JWT is blocked, as the plan expects); `pip-audit` is clean at the planned dependency floors.
  - **Must fix M1:** the planned `settings` fixture (`_env_file=None`, plain strings) fails `mypy --strict` with 3 errors. Fix: pass every field explicitly, with `SecretStr(...)` for the secrets, and drop `_env_file=None` (init arguments have the highest priority, so the environment and `.env` can't change the result).
  - **Should fix:** S1 use a 64-character test key so the HS384 test token doesn't raise `InsecureKeyLengthWarning`; S2 add `alg: none` and tampered-signature cases to the bad-token table; S3 `get_user_by_username` treats a malformed or look-alike username (e.g. the Kelvin sign) as not found, giving the same login 401; S4 test the dummy-hash path through `_dummy_hash.cache_info()` and add mutation J; S5 `create_admin` takes `_users_lock` too; S6 replace `FAKE_PASSWORD_HASH` with one real hash, because pwdlib raises `UnknownHashError` (a 500) on an unparseable hash; S7 `monkeypatch.delenv` the `BANKING_*` variables in the "missing variable" tests; S8 one `_require_access` helper for "not yours = not found"; S9 correct the dependency notes (PyJWT 2.14.0 is also affected, fixed in 2.15.0; use `pwdlib[argon2]>=0.4`).
- **Decisions:** None by the owner yet. Next: the architect revises `plan.md` to revision 2.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1 reviewed)

### 4. Plan revision 2 (architect), 2026-12-13 11:11

- **Outcome:** `plan.md` revision 2, status Draft; every plan review 1 finding (M1, S1 to S9, N1 to N13) applied; design otherwise unchanged; open questions Q1 to Q16 unchanged.
- **What happened:**
  - **M1:** the `settings` fixture passes every field explicitly, with `SecretStr(...)` and no `_env_file`; the Risks section explains init-argument priority; new test `test_settings_passed_explicitly_ignore_the_environment`.
  - **S1 to S4:** `TEST_SECRET_KEY` is 64 characters; `alg-none`, `tampered-signature` and `empty` bad-token cases added; `get_user_by_username` checks `USERNAME_PATTERN` and only ever raises `UserNotFoundError` (new malformed and look-alike name tests at `Bank` and login level); the dummy-hash path is tested through `_dummy_hash.cache_info()`, with new mutation J.
  - **S5 to S9:** `create_admin` also takes `_users_lock`, the race test is parametrized over client/admin pairs and mutation G covers both methods; `TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)` in `tests/helpers.py` replaces `FAKE_PASSWORD_HASH`, and `verify_password` documents and propagates `UnknownHashError` (new test); an autouse fixture deletes the `BANKING_*` variables and runs `chdir(tmp_path)` in settings and lifespan tests; one module-level `_require_access(actor, account)` is used by `_require_accessible`, `get_account` and `statement` (mutation B targets it); dependency notes corrected (PyJWT advisories fixed in 2.15.0, `pwdlib[argon2]>=0.4`).
  - **Nice to know N1 to N13:** applied or noted, including a new `src/banking/api/paths.py` (`API_PREFIX` moved from `main.py`, plus `TOKEN_URL`, removing a duplicate and a circular import) and `warm_up()` run via `asyncio.to_thread` in the lifespan so the first unknown-username login isn't slower (with a test).
  - `git status`: only feature records changed (`request.md` rename, `plan.md`, `notes.md`, `reviews/`, backlog row); no code touched.
- **Decisions:** S6 resolved with the reviewer's option (a), one real hash built at import of `tests/helpers.py`, instead of a fake hash string. N12: add a small `api/paths.py` module for shared route constants. Owner approval of the flagged defaults Q1, Q2 and Q8 still pending.
- **Artifacts:** [plan.md](plan.md) (revision 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan review 2 (python-reviewer), 2026-12-13 15:00

- **Outcome:** Approved with changes: 0 Must fix, 2 Should fix, 3 Nice to know. Every round 1 finding (M1, S1 to S9, the applied Nice-to-know items) is resolved.
- **What happened:**
  - Focused round on `plan.md` revision 2, with risky claims checked in a throwaway prototype in a scratch virtualenv outside the repository (the project `.venv` was not touched).
  - **S1:** the planned `test_lifespan_warms_up_the_dummy_hash` can never fail in the normal test order, because the `functools.cache` on `_dummy_hash` is process-wide and earlier login tests already fill it. Fix: `_dummy_hash.cache_clear()` in Arrange, plus mutation K (remove `warm_up` from the lifespan). The prototype confirmed the fixed test fails without `warm_up()`.
  - **S2:** the autouse `clean_environment` fixture in `test_api_settings.py` covers only that module (the lifespan tests are in `test_api_dependencies.py` and `test_api_main.py`), and its fixed list of upper-case names misses lower-case ones, which pydantic-settings reads case-insensitively. Fix: a named, non-autouse fixture in `tests/conftest.py` that deletes every variable whose upper-cased name starts with `BANKING_` and runs `chdir(tmp_path)`, used in the three files.
  - Also checked: `api/paths.py` imports only `typing`, so there is no import cycle; gitleaks is clean on the `tests/helpers.py` constants (the hash is computed at run time, never written as a literal); the extra Argon2 work costs about +1.3 s on a 5 s suite (584 tests).
  - Nice to know: `_dummy_hash()` passed as an argument to `asyncio.to_thread` runs on the event loop when the cache is cold, so call it inside the worker thread; import-time work in `helpers.py` versus none in `security.py` is deliberate; a cheaper test hasher is the lever if the suite gets slow.
- **Decisions:** None by the owner. No design changes needed.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md) (revision 2 reviewed)

### 6. Plan revision 3 (orchestrator), 2026-12-13 15:00

- **Outcome:** `plan.md` revision 3; plan review 2 findings applied as a binding note; no third review round.
- **What happened:**
  - A "Revision 3 changes (plan review 2), binding over the steps below where they differ" note was added at the top of Implementation steps, covering S1 (`cache_clear()` and mutation K), S2 (named `clean_environment` fixture in `tests/conftest.py`, prefix match on upper-cased names, used in `test_api_settings.py`, `test_api_dependencies.py` and `test_api_main.py`, with `chdir(tmp_path)`) and Nice to know 1 (the dummy hash is computed in the worker thread through a small helper).
  - Revision history row 3 added.
  - The detailed step 4 and step 10 text was not rewritten; the binding note overrides it where they differ.
  - `git status`: only feature records changed; no code touched.
- **Decisions:** Apply round 2 as an orchestrator edit rather than an architect revision plus a third review, because the findings are small test-step changes with no design impact (the review loop is capped at 2 rounds).
- **Artifacts:** [plan.md](plan.md) (revision 3), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 7. Plan approved (owner), 2026-12-13 15:00

- **Outcome:** Plan revision 3 approved; status moves to In progress.
- **What happened:**
  - Approval was given in advance under the owner's autopilot instruction, not as a separate decision on revision 3.
  - The defaults for Q1 (role checks in router dependencies, ownership checks in `Bank` with "not yours" = 404), Q2 (keyword-only `actor: User` on `Bank` methods) and Q8 (receiver disclosure on transfers: 404 / 409 / 422) are flagged to the owner in the conversation for an explicit look.
- **Decisions:** Proceed with all defaults Q1 to Q16 as written in the plan. Not recorded: an explicit owner reply on Q1, Q2 and Q8.
- **Artifacts:** [plan.md](plan.md) (revision 3)

### 8. Implementation (developer), 2026-12-13 15:30

- **Outcome:** Plan steps 1 to 13 done, test-first. 830 tests pass with 100% coverage; ruff, mypy (72 files), release guard, pip-audit and gitleaks clean. Ready for code review.
- **What happened:**
  - Domain and storage: custom exceptions, `User` / `Role` / `PasswordHash` in `src/banking/user.py`, the `UserRepository` Protocol and `src/banking/in_memory/user_repository.py`, reached as `uow.users`.
  - Security and service: `src/banking/api/paths.py` and `settings.py`; dependencies `pyjwt`, `pydantic-settings` and `pwdlib[argon2]` added to `pyproject.toml` (pip-audit clean); `src/banking/api/security.py`; `Bank` gains the users lock, the keyword-only `actor` and `_require_access`; `SYSTEM_USER_ID` removed.
  - HTTP layer: fixtures; dependencies and errors (401 / 403 with `WWW-Authenticate`); routes `POST /auth/token`, `GET /me`, `GET /me/accounts` (`routes/auth.py`, `routes/me.py`, `schemas/auth.py`, `schemas/users.py`); router guards; lifespan creates the first admin and runs `warm_up`.
  - Tests and docs: API tests; docs updated (`architecture.md`, `development.md` Configuration section, `api-errors.md`, guide pages 04, 06, 07, 08 and 09 with a new 09 §8, guide `README.md`, root `README.md`).
  - Mutations A to K all killed. C and D first survived, because the bad-token cases used a user that was never stored; fixed with a `stored_user_id()` helper plus two `decode_access_token` unit tests.
  - Suite time rose from about 4 s to about 11 s (Argon2 hashing). No literal JWT in the repository.
  - `git diff --stat HEAD`: 50 tracked files changed (3129 insertions, 637 deletions), plus 15 new files under `src/` and `tests/` (1504 lines).
- **Decisions:** Deviations from the plan, as reported by the developer:
  1. `get_user` and `get_user_by_username` were moved to step 5.
  2. Test constants were added earlier than planned.
  3. The taken-username repository test is split in two.
  4. An empty username at login gives 422 (FastAPI treats an empty form field as missing); a test pins this.
  5. The login test is in step 9; steps 9 and 10 were done together.
  6. The "records the logged-in user" test is split across two files.
  7. The `test_user` fixture uses a placeholder `PasswordHash`.
  8. Extra tests for mutations C and D (see above).
  9. Extra lines in the root `README.md`.
- **Artifacts:** [plan.md](plan.md). New: `src/banking/user.py`, `src/banking/in_memory/user_repository.py`, `src/banking/api/{paths,settings,security}.py`, `src/banking/api/routes/{auth,me}.py`, `src/banking/api/schemas/{auth,users}.py`, `tests/test_user.py`, `tests/in_memory/test_in_memory_user_repository.py`, `tests/api/test_api_{auth,me,security,settings}.py`. Changed: `pyproject.toml`; `src/banking/{__init__,bank,exceptions,repositories,transaction,unit_of_work}.py`; `src/banking/in_memory/{__init__,unit_of_work}.py`; `src/banking/api/{dependencies,errors,main}.py`; `src/banking/api/routes/{__init__,accounts,admin,clients,transfers}.py`; `src/banking/api/schemas/{clients,problems}.py`; `tests/conftest.py`, `tests/helpers.py` and 18 existing test files; `README.md`, `docs/project/{architecture,development,api-errors}.md`, `docs/python-guide/{04,06,07,08,09}-*.md`, `docs/python-guide/README.md`.

### 9. Code review 1 (python-reviewer), 2026-12-13 15:35

- **Outcome:** Ready. 0 Must fix, 2 Should fix, 7 Nice to know.
- **What happened:**
  - Checks re-run by the reviewer: 830 tests pass with 100% coverage (1362 statements, 208 branches); ruff check and format, mypy (72 files) and pip-audit are clean. A direct `gitleaks dir --config .gitleaks.toml` scan over `src/`, `tests/`, `docs/`, `README.md` and `pyproject.toml` found no leaks. Greps for literal JWTs, local paths, e-mail addresses and leftover `SYSTEM_USER_ID` found nothing.
  - Mutations A to K re-run on a throwaway copy outside the repository: all killed. About 12 more of the reviewer's own were also killed (for example no `Cache-Control: no-store`, `if token is None`, `_require_access` removed from each call site, no receiver existence check).
  - The security focus items all check out: JWT algorithm pinning and required claims, timing-safe login, no information leaks through 401/403/404, ownership checks on every account route, secrets kept out of logs and responses, and the `Bank` lock discipline.
  - **S1:** the gitleaks pre-commit hook runs `gitleaks git --pre-commit --staged`, so it scans only the staged diff, even with `pre-commit run --all-files`. The developer's "gitleaks clean" result therefore covered almost nothing. The code needs no change; the fix is to the process and to the `pre-commit run --all-files` row in `docs/project/development.md`, which should say what the hook scans and give a working-tree scan command.
  - **S2:** `admin_username` in `src/banking/api/settings.py` accepts any string. A bad `BANKING_ADMIN_USERNAME` fails later, in `bank.create_admin`, with `InvalidUsernameError` instead of the `ValidationError` that the `Settings` and `lifespan` docstrings and `development.md` promise. Fix: a `field_validator` that reuses `USERNAME_PATTERN`, plus `test_settings_reject_an_invalid_admin_username`.
  - Nice to know N1 to N7: the `UserNotFoundError` to 401 fallback would show a user ID if it were ever reached (relevant for CR 14); `if not token` is correctly truthiness-based; `functools.cache` is not a lock; login form fields have no length limit (fits the rate-limiting follow-up); `admin_password` stays in `app.state.settings` for the life of the process; the `stored_user_id()` lesson (each negative test should fail for exactly one reason); one deviation not reported (below).
  - All 9 reported deviations judged justified. `git status` / `git diff --stat HEAD` unchanged since entry 8 (50 tracked files, 3129 insertions, 637 deletions); the review changed no code.
- **Decisions:** The developer fixes S1 and S2 next. Deviation not reported by the developer, recorded here: the planned separate `test_expired_token_detail_says_expired` was folded into the parametrized bad-token table (the `expired` case asserts `"Token has expired"`), and extra `other-scheme` and `HS512` cases were added. The reviewer judged this justified (N7).
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Review fixes (developer), 2026-12-13 15:38

- **Outcome:** Code review 1 S1 and S2 fixed. 838 tests pass with 100% coverage; ruff, mypy (72 files) and the release guard clean. No second code review round.
- **What happened:**
  - **S2:** the private `_validated_username` in `src/banking/user.py` became the public `normalize_username`, one username rule used in two places (`User.__init__` and `Settings`). `src/banking/api/settings.py` gains `@field_validator("admin_username")`, which turns `InvalidUsernameError` into `ValueError`, so a bad `BANKING_ADMIN_USERNAME` is a `ValidationError` on `admin_username`. 7 tests added (in `tests/api/test_api_settings.py` and `tests/test_user.py`). Mutation L (drop the validator) was killed (6 tests failed) and reverted, checked with `cmp`.
  - **S1:** `gitleaks dir` takes one path and ignores `.gitignore` (a whole-directory scan flagged `.venv/` and `.pyc` files). `docs/project/development.md` now says the hook scans staged changes only and adds a working-tree scan, `git ls-files --cached --others --exclude-standard -z | xargs -0 -n1 gitleaks dir ...` (203 files, clean). `docs/python-guide/04-dev-tools.md` updated to match.
  - `.pre-commit-config.yaml`: comment-only correction (the `pre-commit run --all-files` line now says gitleaks still scans only staged changes). Not requested by the review; the hook and `.gitleaks.toml` are unchanged.
  - Docs: `docs/project/architecture.md` and guide 09 §8 (the `Settings` snippet shows the new validator).
  - The orchestrator checked the validator and the `.pre-commit-config.yaml` diff. `git diff --stat HEAD`: 51 tracked entries (3178 insertions, 640 deletions; up from 50 / 3129 / 637 at entry 8, `.pre-commit-config.yaml` is new in the list), plus the 15 new files under `src/` and `tests/`.
- **Decisions:** One public `normalize_username` instead of a copy of the pattern in `Settings`, so the rule can't drift. No second code review round: the fixes are small and were verified by the orchestrator, following the CR 10 precedent. The `.pre-commit-config.yaml` comment edit is a deviation (unrequested), kept because it corrects a misleading comment without changing behaviour.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md); changed `src/banking/user.py`, `src/banking/api/settings.py`, `tests/test_user.py`, `tests/api/test_api_settings.py`, `docs/project/development.md`, `docs/project/architecture.md`, `docs/python-guide/04-dev-tools.md`, `docs/python-guide/09-fastapi.md`, `.pre-commit-config.yaml`.

### 11. Commit approved (owner), 2026-12-13 15:38

- **Outcome:** Commit approved; status Done.
- **What happened:**
  - Approval was given in advance under the owner's autopilot instruction.
  - Commit message: `feat: add authentication and roles (CR-011)`, on `feature/011-authentication-and-roles`, stacked on `ca819eb` (CR 10).
  - The flagged defaults Q1, Q2 and Q8 are reported to the owner for an explicit look.
- **Decisions:** Commit with all plan defaults Q1 to Q16. Not recorded: an explicit owner reply on Q1, Q2 and Q8.
- **Artifacts:** [notes.md](notes.md) (summary written), [plan.md](plan.md), [reviews/](reviews/)
