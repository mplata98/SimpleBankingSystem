# Code review

> CR-011 Authentication and roles, code mode, round 1. Reviewed against `request.md` and
> `plan.md` revision 3 (Approved; the "Revision 3 changes" note is binding). Changes are
> uncommitted on `feature/011-authentication-and-roles` (49 modified tracked files plus 20
> untracked files, read with `git diff` and directly).

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **830 passed**, coverage **100%** (1362 statements, 208 branches, 0 missed) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 79 files already formatted |
| `mypy` and `mypy --no-incremental` | Success: no issues found in 72 source files (both) |
| `pip-audit --skip-editable` | No known vulnerabilities found |
| `pre-commit run --all-files` | Passed, **but it scanned almost nothing** (see S1) |
| `gitleaks dir` with `.gitleaks.toml` on `src/`, `tests/`, `docs/`, `README.md`, `pyproject.toml` (run by the reviewer) | no leaks found |
| grep for `eyJ…` (literal JWTs), `/home/`, `C:\Users`, e-mail addresses, private IPs, personal names in `src tests docs README.md` | nothing (the only `/home/` hit is plan step 13's instruction to grep for it) |
| grep for `SYSTEM_USER_ID`, `_require_accounts_exist`, old `create_client("…")` calls in `src`, `tests`, guide and project docs | none (the one `create_client(... password_hash=body.password)` in guide 06 is the deliberate "mypy: error" example) |

**Mutation checks, re-run by the reviewer** on a throwaway copy of `src/` and `tests/` outside the
repository (the working tree was not touched). Each mutation must make at least one test fail:

| Mutation | Killed? |
| --- | --- |
| A `can_operate` → always `True` | yes |
| B `_require_access` raises another exception | yes |
| C `algorithms=[ALGORITHM, "HS384"]` | yes |
| D drop `"exp"` from `require` (and separately `"iat"`) | yes (both) |
| E skip `is_active` in `get_current_user` | yes |
| skip `is_active` in `authenticate` | yes |
| F remove `require_admin` from the clients router (and separately the admin router) | yes (both) |
| G remove `_users_lock` from `create_client` | yes |
| H drop `headers=PROBLEM_HEADERS.get(code)` | yes |
| J no dummy verify for an unknown username | yes |
| K no `warm_up` in the lifespan | yes |
| drop `Cache-Control: no-store` on login | yes |
| `if not token` → `if token is None` (the `"Bearer "` case) | yes |
| remove `_require_access` from `statement` / from `get_account` / from the pre-lock check | yes (all three) |
| remove the `USERNAME_PATTERN` check in `get_user_by_username` (Kelvin sign) | yes |
| remove the receiver existence check before the locks | yes |

The developer's claim "mutations A to K all killed" holds, and so do the extra mutations above.

## Security focus: summary

- **JWT decode pinning and required claims:** correct. `jwt.decode(token, key,
  algorithms=["HS256"], options={"require": ["exp", "iat", "sub"]})`; `ExpiredSignatureError`
  caught before `InvalidTokenError`; a non-UUID `sub` → same 401. Tests cover HS384, HS512,
  `alg: none`, wrong key, tampered signature, each missing claim, and expiry. The bad-token cases
  name a *stored* user (`stored_user_id()`), so each one fails only for the reason it targets
  (that is what made mutations C and D die; see deviation 8).
- **Timing-safe login:** correct. An unknown *or malformed* username goes through
  `_verify_against_dummy` (dummy hash computed inside the worker thread, per the binding note);
  the password is verified before `is_active`; one message for all four failures; the dummy hash
  is warmed in the lifespan and tested through `cache_info()` with `cache_clear()` first.
- **No leaks through 401/403/404:** correct. One 401 code with `WWW-Authenticate: Bearer` and
  four fixed detail texts; 403 carries no `WWW-Authenticate`; "not yours" raises
  `AccountNotFoundError(account.id)` from one helper, so the body equals the unknown-ID body
  (tests compare whole bodies). Token and role are checked before body validation, so an admin
  endpoint's schema is never revealed to a customer or anonymous caller (pinned). Validation
  errors never echo input (allow-list in `errors.py`, plus `hide_input_in_errors` on
  `ClientCreate` and `Settings`).
- **Ownership on every account route:** correct. `GET /accounts/{id}`, deposits, withdrawals,
  statement and the transfer sender all pass `actor=user` and are checked in `Bank` before any
  lock; `/me/accounts` reads only the caller's own `client_id`; `/clients/*` (including opening an
  account) and `/admin/*` are guarded at router level. `test_every_route_except_login_requires_a_token`
  walks the OpenAPI document, so a future route without a guard fails it.
- **Secrets never in logs or responses:** correct. `SecretStr` for both settings secrets and
  `ClientCreate.password`; `User.__repr__` / `__str__` omit the hash; `UserOut` has no hash or
  `is_active`; repository and storage reprs show counts only; the token response has
  `Cache-Control: no-store`.
- **Settings and the first admin:** correct, with one gap (S2). Read in the lifespan, never at
  import; the fixture passes every field (immune to the environment); `clean_environment` is the
  named, non-autouse, prefix-and-case-insensitive fixture the binding note asks for.
- **No real secrets or literal JWTs:** confirmed by `gitleaks dir` and grep. Test values are
  low-entropy placeholders (`"test-secret-key-" + "0" * 48`, `"test-password-0000"`); tokens are
  minted at run time; docs use `<your-generated-key>`.
- **Private-data rule:** no names, e-mails, local paths or hosts in any changed or new file.
  Exception messages leave out usernames and client names.
- **Bank lock discipline:** correct. `async with self._users_lock, self._new_uow() as uow` in both
  `create_client` and `create_admin` (lock entered first, released after the commit); hashing
  happens in the route, *before* the lock, so no CPU work runs under it; account locks unchanged;
  ownership and existence are checked in a short read-only unit of work before any account lock
  (no lock entries for foreign IDs, tested).

## Must fix

None.

## Should fix

### S1. The gitleaks self-check reported "clean" without scanning the change

- **Location:** plan step 13 / notes log entry 8 ("gitleaks clean");
  `docs/project/development.md`, Commands table row for `pre-commit run --all-files`
  ("Run the git hooks (gitleaks secret scan) by hand").
- **What is wrong:** the hook in `.pre-commit-config.yaml` runs
  `gitleaks git --pre-commit --redact --staged --verbose` with `pass_filenames: false`. It scans
  the **staged diff only**; `--all-files` does not change that. At review time only the
  `request.md` rename was staged, so the 20 new files (`security.py`, `settings.py`, the new
  tests, `plan.md`…) and 49 modified files were never scanned by that command. The reviewer ran
  `gitleaks dir --config .gitleaks.toml` over `src/`, `tests/`, `docs/`, `README.md` and
  `pyproject.toml`: **no leaks**, so nothing in the code needs to change. The gap is in the
  process and in the doc that describes it.
- **Standard:** `CLAUDE.md` Git, "Hard rule: never put secrets or private information in the
  repository" and "The gitleaks pre-commit hook enforces this"; plan step 13.
- **Fix:** in `development.md`, say what the hook really scans and give a command that scans the
  working tree, for example:

  ```markdown
  | `pre-commit run --all-files` | Run the git hooks by hand. The gitleaks hook scans **staged** changes only: `git add` first, or scan the working tree as below |
  | `pre-commit run gitleaks --hook-stage manual` / `gitleaks dir .` | Scan every file in the working tree, staged or not |
  ```

  (Or stage the feature, `git add -A`, then run `pre-commit run --all-files` before the commit
  approval.) Record in the notes that the scan was redone over the working tree.
- **Why:** a check that passes without looking is worse than no check, because it is trusted.
  The commit-time hook and CI's full-history scan still protect the repository, but the
  "before declaring done" promise in step 13 should mean what it says. See the gitleaks README
  on `git` vs `dir` modes (<https://github.com/gitleaks/gitleaks#usage>).

### S2. An invalid `BANKING_ADMIN_USERNAME` is not the promised `ValidationError`

- **Location:** `src/banking/api/settings.py` (`admin_username: str = "admin"`), the `Settings`
  docstring ("A missing or invalid value stops the server at startup with a ValidationError…"),
  the `lifespan` docstring in `src/banking/api/main.py` ("Raises: pydantic.ValidationError: If a
  BANKING_* variable is missing or invalid"), and `docs/project/development.md` Configuration.
- **What is wrong:** `admin_username` accepts any string. A bad value (reviewer tried
  `BANKING_ADMIN_USERNAME="bad name"`) passes `Settings()` and fails later in
  `bank.create_admin` with `InvalidUsernameError: Invalid username: must be 3 to 32 characters…`.
  The server does stop (fail-fast is kept), but the error is not a `ValidationError`, and it
  does not name the variable, which is what all three docstrings and docs promise. No test
  covers this case.
- **Standard:** 06 §7 (exceptions: clear messages); 09 §5 (the lifespan fails fast with a clear
  error); the docstrings' own contract (06 §9 docstrings must be true).
- **Fix:** validate at the settings edge with the one existing rule, so the error names the
  field:

  ```python
  from banking.user import USERNAME_PATTERN

  @field_validator("admin_username")
  @classmethod
  def check_admin_username(cls, value: str) -> str:
      """Reject a name that breaks the username rules (User would reject it at startup)."""
      if not USERNAME_PATTERN.fullmatch(value):
          raise ValueError("must be 3 to 32 ASCII letters, digits, '.', '_' or '-'")
      return value
  ```

  plus `test_settings_reject_an_invalid_admin_username` in `test_api_settings.py`. (Smaller
  alternative: correct the docstrings to say an invalid username raises `InvalidUsernameError`.)
- **Why:** configuration errors are cheapest to diagnose when the message names the variable
  (`admin_username`) instead of a domain error raised deeper down. pydantic-settings maps
  `admin_username` back to `BANKING_ADMIN_USERNAME`, so an operator sees which line of `.env`
  to fix. Reusing `USERNAME_PATTERN` keeps the rule stated once.

## Nice to know

### N1. `UserNotFoundError` → 401 fallback would show the user ID

`errors.py` maps `UserNotFoundError` to `not_authenticated` as a safety net, but the detail is
the exception's message, `"User <uuid> not found"` when raised by ID. Today it can't reach a
client (`get_current_user` and `authenticate` catch it), so this is not a defect. If CR 14 adds
`users.get_by_client` (the plan's own note), consider a fixed detail for this mapping (the
`AuthenticationError` texts) so a 401 never carries an internal ID. Java parallel: Spring
Security replaces `UsernameNotFoundException` with `BadCredentialsException` by default
(`hideUserNotFoundExceptions`) for the same reason.

### N2. `if not token` versus `if token is None`

`get_current_user` uses `if not token`, which treats both `None` (no header) and `""`
(`Authorization: Bearer ` with nothing after it) as "Not authenticated". The reviewer's mutation
to `is None` was caught by the `empty` case. A good example of when truthiness is *more* correct
than an identity check (06 §1): here both values mean "no credential".

### N3. `functools.cache` and threads

`_dummy_hash` is cached and called from worker threads. `functools.cache` is thread-safe in the
sense that it never corrupts its dict, but two threads that miss at the same moment will both
compute the hash (the cache does not lock around the call). That is harmless here (same kind of
value, and `warm_up()` fills it before the first request), and it is the reason a cache is not a
substitute for a lock when the computation has side effects.

### N4. Login form fields have no length limit

`OAuth2PasswordRequestForm.password` is unbounded, unlike `ClientCreate.password` (128). Argon2
pre-hashes the input with BLAKE2b, so a long password costs little more than a short one; the
real cost driver is the fixed memory-hard part (about 64 MiB per verify). This fits the plan's
existing "rate limiting plus a semaphore around hashing" follow-up rather than needing a fix now.

### N5. Secrets that live as long as the process

`app.state.settings` keeps `admin_password` for the whole process, although it is needed only
once at startup. `SecretStr` prevents accidental printing, which is what matters here. A
stricter design reads the password, hashes it, and lets it go (for example a separate
`BootstrapSettings`). Worth knowing; not worth the extra class in a local study app.

### N6. The `stored_user_id()` lesson

The first versions of the bad-token tests signed tokens for a user that did not exist, so every
case also failed as "unknown user", with the same detail, and mutations C and D survived. The
fix, a real stored user so the *only* remaining reason to reject is the broken part, is a
general testing rule: each negative test should fail for exactly one reason. Worth a sentence in
07 §8 if it isn't there already.

### N7. `test_expired_token_detail_says_expired` was folded into the table

The plan named a separate test; the parametrized bad-token table asserts `"Token has expired"`
for the `expired` case instead. Equivalent coverage with less duplication (07 §6); not listed
among the developer's deviations, so the scribe may want to record it. The same goes for the extra
`other-scheme` case (`Authorization: Basic …`) and the extra `HS512` case, both welcome.

## Plan deviations

| # | Deviation (as reported by the developer) | Verdict |
| --- | --- | --- |
| 1 | `get_user` and `get_user_by_username` moved to step 5 | **Justified.** `authenticate` (step 5) calls `bank.get_user_by_username`, so the plan's "Bank's user methods come in step 6" was internally inconsistent; moving them avoids temporary code. |
| 2 | Test constants added earlier than planned | **Justified.** Ordering only; the constants are needed by the step 4/5 tests. |
| 3 | Taken-username repository test split in two (committed vs staged) instead of parametrized | **Justified.** The two cases need different Arrange code (a committed block versus the same block), and parametrizing that would put logic in the test (07 §6 allows separate tests when setup differs). |
| 4 | Empty username at login gives 422, not the planned 401 | **Justified.** FastAPI treats an empty form field as missing, so the request never reaches `authenticate`. The 422 is the same for every request and reveals nothing about which usernames exist; a test pins it, and the `""` case stays covered at `Bank` level. |
| 5 | Login tests in step 9; steps 9 and 10 done together | **Justified.** Process order only; the final state matches the plan. |
| 6 | "Records the logged-in user" test split across two files | **Justified.** Deposits/withdrawals are in `test_api_accounts.py`, transfers in `test_api_transfers.py`, mirroring the route modules (one test file per module). |
| 7 | `tests/test_user.py` uses a placeholder `PasswordHash("test-password-hash")` | **Justified.** The plan's real-hash rule is for *stored* users that may log in; `test_user.py` never stores or verifies, and the comment says so. |
| 8 | Extra tests for mutations C and D (`stored_user_id()`, two `decode_access_token` unit tests) | **Justified, and an improvement** (see N6). |
| 9 | Extra lines in the root `README.md` (guide row, configuration pointer) | **Justified.** `CLAUDE.md` documentation rules ask for the root README to follow guide changes; placeholders only. |
| — | Not reported: separate `test_expired_token_detail_says_expired` folded into the table; extra `other-scheme` and `HS512` cases; extra mutations beyond K | **Justified** (N7). |

No other differences from `plan.md` were found: every file in "Changes by file" is changed as
planned, every acceptance criterion has its named tests (all present), the binding revision 3
note (S1 `cache_clear()` plus mutation K, S2 `clean_environment`, dummy hash in the thread) is
implemented, and `CLAUDE.md` is untouched.

## Verdict

**ready.** No Must-fix items. S1 (the gitleaks scan that did not scan) and S2 (the admin
username error that is not the promised `ValidationError`) are small and worth doing before the
commit approval; neither blocks.
