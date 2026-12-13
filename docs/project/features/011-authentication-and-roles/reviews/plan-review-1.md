# Plan review

> Reviewer: python-reviewer (plan mode). Reviewed: `request.md` and `plan.md` revision 1.
> The branch is stacked on CRs 01 to 10. CR 16 (SQLite) was dropped by the owner.
> I checked the plan against the CR, `architecture.md` (Security and the HTTP API "Who" table),
> `CLAUDE.md` (including the secrets rule), guide pages 06 to 09, the current code
> (`bank.py`, `api/`, `tests/conftest.py`, `tests/helpers.py`, `tests/test_bank.py` fakes) and
> CRs 12 to 15 in the inbox.

## Summary

This is a strong plan. Every acceptance criterion has an owner and named tests. The security
design is sound:

- the JWT algorithm is pinned;
- `exp`, `iat` and `sub` are required;
- the role is not in the token, and the user is re-read on every request;
- a dummy hash is verified for unknown usernames;
- the password is verified before `is_active` is checked;
- "not yours" gives the same `AccountNotFoundError` as "not found", raised before the lock.

Splitting role checks (router dependencies) from ownership checks (`Bank`) is well argued, and
it fits the layering. I built a throwaway prototype outside the repository, in a scratch
virtualenv (the project `.venv` was not touched), and checked the risky claims. Most of them
hold. One planned test fixture does not pass `mypy --strict`, and a few smaller gaps are listed
below.

### What the prototype verified

Versions: FastAPI 0.168.0, pydantic 2.14.4, pydantic-settings 2.16.4, PyJWT 2.15.1,
pwdlib 0.4.2, argon2-cffi 25.1.0, mypy 2.4.1, ruff 0.17.7. These are the project's pins plus the
newest versions of the new libraries.

| Claim in the plan | Result |
| --- | --- |
| 401/403 come before 422 | **Confirmed.** Anonymous `POST /clients` with an invalid body → 401; customer → 403; admin → 422. Invalid path UUID with no token → 401, with a customer token → 403 on an admin router and 422 on `/accounts`. A route-level `user: CurrentUserDep` declared *after* the path and query parameters still runs first. |
| Malformed JSON is a 422 even without a token | **Confirmed** (`json_invalid` comes before any dependency). |
| `OAuth2PasswordBearer(auto_error=False)` still documents security | **Confirmed.** Every guarded operation has `security: [{"OAuth2PasswordBearer": []}]`, the login route has none, and `tokenUrl` is `/api/v1/auth/token`. |
| PEP 695 `type CurrentUserDep = Annotated[...]` and `type Password = Annotated[SecretStr, AfterValidator]` work in FastAPI, pydantic and pydantic-settings | **Confirmed**, including the validator running on a `SecretStr` passed directly. |
| `Settings()` needs `# type: ignore[call-arg]` | **Confirmed** (mypy strict, no pydantic plugin). The ignore is used, so `warn_unused_ignores` stays quiet. |
| The `settings` fixture as planned (`_env_file=None`, plain strings) | **Fails mypy strict** with 3 errors. See Must fix 1. |
| JWT decode rejects bad tokens | **Confirmed** (all 401, with the expiry message only for an expired token): wrong key, HS384, `alg: none`, no `exp`, no `iat`, no `sub`, integer `sub`, non-UUID `sub`, `iat` in the future, `nbf` in the future, an unexpected `aud`, garbage, an empty string, a tampered signature (`!!!!` appended). |
| HS384 test token signed with a 32-character key | Emits `InsecureKeyLengthWarning` (HS384 wants at least 48 bytes). See Should fix 1. |
| Argon2 cost | Hashing and verifying take about 33 ms each (pwdlib's `recommended()`: `m=65536,t=3,p=4`). A 1 MB password takes about 35 ms, so long passwords are no DoS risk. |
| pwdlib on a hash it can't identify | `verify()` raises `pwdlib.exceptions.UnknownHashError`; it does **not** return `False`. See Should fix 6. |
| Dependency floors | `pip-audit`: no known vulnerabilities in PyJWT 2.15.1, pwdlib 0.4.2/0.3.0, or pydantic-settings 2.16.4. PyJWT **2.14.0** is still affected (PYSEC-2026-4141, PYSEC-2026-4183, fixed in 2.15.0), and pydantic-settings 2.14.1 is affected (CVE-2026-58203, fixed in 2.14.2). So the floors `pyjwt>=2.15` and `pydantic-settings>=2.16` are right. pwdlib's current version is 0.4.2, not 0.3.x. All three packages ship `py.typed`, so no mypy overrides are needed. `python-multipart` 0.0.34 is already installed through `fastapi[standard]`. |
| ruff and mypy strict on the planned `security.py`, `settings.py` and dependency code | **Clean**, apart from the fixture in Must fix 1. Importing `pwdlib` and writing `pwdlib.PasswordHash.recommended()` type-checks. |
| Gitleaks (repo `.gitleaks.toml`) on the planned placeholders | **No findings** for `TEST_SECRET_KEY = "test-secret-key-" + "0" * 16` (and a 48-character variant), `TEST_PASSWORD = "test-password-0000"`, `password = "..."` / `jwt_secret_key = "..."` assignments, `<your-generated-key>` and `Bearer <token>` in Markdown, or a literal `$argon2id$...` string. A literal JWT (`eyJ...`) **is** blocked by the default `jwt` rule, as the plan expects. The current feature folder scans clean. |

## Must fix

### 1. The planned `settings` fixture fails `mypy --strict`

**Location:** plan, Risks ("Lifespan tests read the real environment": "The `settings` fixture
passes every field explicitly (including `access_token_minutes=30`) and `_env_file=None`") and
Changes by file (`tests/conftest.py`).

**What is wrong:** without the pydantic mypy plugin, mypy builds `Settings.__init__` from the
field annotations (pydantic's `dataclass_transform`). So the planned call fails three times:

```
error: Unexpected keyword argument "_env_file" for "Settings"  [call-arg]
error: Argument "jwt_secret_key" to "Settings" has incompatible type "str"; expected "SecretStr"  [arg-type]
error: Argument "admin_password" to "Settings" has incompatible type "str"; expected "SecretStr"  [arg-type]
```

`Settings.model_validate({...})` does not help: pydantic-settings still reads environment
variables there. I set `BANKING_ACCESS_TOKEN_MINUTES=5`, and `model_validate` returned 5.

**Standard:** CLAUDE.md "Run ... `mypy` before declaring a change done"; 06 §8 Typing.

**Fix (verified: mypy-clean, and immune to exported `BANKING_*` variables):**

```python
@pytest.fixture
def settings() -> Settings:
    """Test settings: every field explicit, so no environment variable or .env can change them."""
    return Settings(
        jwt_secret_key=SecretStr(TEST_SECRET_KEY),
        admin_username="admin",
        admin_password=SecretStr(TEST_PASSWORD),
        access_token_minutes=30,
    )
```

Drop `_env_file=None`. Arguments passed to `__init__` are pydantic-settings' highest-priority
source, so when every field is given, neither the environment nor `.env` can change the result.
I checked this with `BANKING_ACCESS_TOKEN_MINUTES` and `BANKING_ADMIN_USERNAME` exported.
Correct the Risks bullet to say this.

**Why:** a plan step that can't pass the checks would make the developer improvise a
`# type: ignore` in tests. `SecretStr(...)` at the call site also shows the reader which values
are secret. The alternative, the `pydantic.mypy` plugin, is under Nice to know 1.

## Should fix

### 1. The HS384 test token triggers PyJWT's key-length warning

**Location:** step 7 / Test plan, the `HS384` case of
`test_request_with_bad_token_returns_401_not_authenticated`; mutation C; `tests/helpers.py`
`TEST_SECRET_KEY`.

**What is wrong:** for mutation C (`algorithms=[ALGORITHM, "HS384"]`) to turn the test red, the
HS384 token must be signed with the **right** key. With a 32-character `TEST_SECRET_KEY`,
`jwt.encode(..., algorithm="HS384")` emits `InsecureKeyLengthWarning: The HMAC key is 32 bytes
long, which is below the minimum recommended length of 48 bytes`. The test passes, but every run
prints a warning, and a later `filterwarnings = ["error"]` would break it.

**Standard:** 07 (tests are deterministic and quiet).

**Fix:** make the placeholder long enough for every HMAC size. It stays low-entropy, and the
48-character form also passed gitleaks:

```python
TEST_SECRET_KEY: Final = "test-secret-key-" + "0" * 48  # 64 chars: no PyJWT key-length warning even for HS512
```

**Why:** PyJWT 2.11+ warns when an HMAC key is shorter than the hash output (RFC 7518 §3.2). The
32-character minimum in `Settings` stays correct for HS256.

### 2. Add `alg: none` and a tampered signature to the bad-token table

**Location:** Test plan, last row; step 7.

**What is wrong:** the plan names "alg: none" as the attack that pinning prevents (Design,
`api/security.py`), but the parametrized list has no `none` case. The `HS384` case tests
algorithm confusion; `none` is the classic one and costs one line.

**Fix:** add these cases:

```python
pytest.param(jwt.encode(claims, None, algorithm="none"), id="alg-none"),
pytest.param(valid_token + "!!!!", id="tampered-signature"),  # PYSEC-2026-4147 class of bug
```

Both return 401 with the planned `decode_access_token` (verified).

**Why:** a security test should name the attacks the design claims to stop, so a reader can see
each one is covered.

### 3. Login with a malformed or look-alike username must give the same 401

**Location:** Design, `Bank.get_user_by_username` ("lower-cases; UserNotFoundError"); Test plan,
login row.

**What is wrong:** two things are not specified.

1. The form's `username` is any string (empty, 10,000 characters, spaces). If
   `get_user_by_username` ever validated through `User`'s rules, a malformed username would give
   `422 invalid_username` instead of the login 401. That is a different response for a different
   input, and it skips the dummy-hash timing path.
2. `User` checks `USERNAME_PATTERN` **before** lower-casing to reject the Kelvin sign, but the
   lookup only lower-cases. `"Ken.jones".lower() == "ken.jones"` (verified), so a
   look-alike spelling logs in as `ken.jones` if the password matches. That is not a bypass,
   because the password is still needed, but creation and lookup now follow different rules.

**Fix:** state in the plan that `get_user_by_username` never raises anything but
`UserNotFoundError` (and the `TypeError` guard), and that a name that doesn't match
`USERNAME_PATTERN` is simply "not found":

```python
async def get_user_by_username(self, username: str) -> User:
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise UserNotFoundError()          # same as an unknown name: login gives the generic 401
    async with self._new_uow() as uow:
        return await uow.users.get_by_username(username.lower())
```

Add `test_login_with_malformed_username_returns_the_same_401_as_a_wrong_password`
(parametrized: `""`, `"a" * 200`, `"ann smith"`, the Kelvin-sign spelling).

**Why:** one normalisation rule in one place means the identity that logs in is exactly the
identity that was created (the same reason Unicode identifier handling matters in
[PEP 3131](https://peps.python.org/pep-3131/)).

### 4. The timing equaliser can be tested without mocks or clocks

**Location:** Notes on the tests ("The timing equaliser ... can't be tested without patching or
measuring time").

**What is wrong:** it can. `functools.cache` gives the function a `cache_info()`, so a test can
check, on the real object, that an unknown-username login went through `_dummy_hash()`:

```python
async def test_authenticate_unknown_username_verifies_against_the_dummy_hash(bank: Bank) -> None:
    before = _dummy_hash.cache_info()
    with pytest.raises(AuthenticationError):
        await authenticate(bank, "nobody", TEST_PASSWORD)
    after = _dummy_hash.cache_info()
    assert after.hits + after.misses == before.hits + before.misses + 1
```

Add mutation **J**: "`authenticate` returns early for an unknown username" → this test fails.

**Standard:** 07 §8 (test the behaviour that matters); "every acceptance criterion needs a
test". This is the security property behind "wrong credentials → the same 401".

**Why:** the function is module-private, but testing it through its cache counter needs no
patching and no timing, so the test is deterministic. Without a test, a later refactor that
"simplifies" the unknown-user branch would pass the whole suite.

### 5. `create_admin` must take the user-creation lock too

**Location:** Design, `Bank` (`create_admin` has only `...`); Q15; mutation G.

**What is wrong:** Q15's rule is that username uniqueness is a read-check-write guarded by
`_users_lock`. The plan only shows the lock in `create_client`. `create_admin` writes to the
same store, so it needs the same lock, or the rule has an exception that CR 14/15 may copy.

**Fix:** one sentence in Design ("`create_admin` uses the same `async with (self._users_lock,
self._new_uow() as uow)` block"), and parametrize the race test over `create_client` /
`create_admin`, or add `test_concurrent_create_admin_and_client_with_same_username_creates_one`.

**Why:** a lock protects an invariant (08 §5), not one method. Every path that writes to the
guarded data must hold it.

### 6. `FAKE_PASSWORD_HASH` turns a login attempt into a 500

**Location:** Changes by file, `tests/helpers.py` (`FAKE_PASSWORD_HASH` "for users that never
log in"); Design, `verify_password`.

**What is wrong:** `pwdlib`'s `verify()` raises `UnknownHashError` (a `PwdlibError`, not a
`BankingError`) for any string it can't identify, such as `"not-a-real-hash"` or
`"$argon2id$garbage"`. If a test, now or in CR 14/15, logs in as a user created by `add_client`
with the fake hash, it gets `500 internal_error`, which looks like a production bug.

**Fix (choose one and write it in the plan):**

- (a) Drop `FAKE_PASSWORD_HASH` and give `helpers.py` one real hash built at import:
  `TEST_PASSWORD_HASH: Final = hash_password(TEST_PASSWORD)` (about 33 ms per test run, once).
  This also replaces the session fixture, and every stored user can log in.
- (b) Keep it, but document in its docstring that `verify_password` raises `UnknownHashError` for
  it, and let `verify_password` deliberately propagate that error: a stored hash that can't be
  parsed is a data bug, not a wrong password.

Do **not** catch `PwdlibError` and return `False`: that would hide corrupt data as "wrong
password".

**Why:** test data should fail like real data does, or say clearly why it doesn't.

### 7. "Missing variable" tests must remove exported variables

**Location:** step 4 (`test_settings_require_the_secret_key`), step 10
(`test_lifespan_without_secret_key_fails_to_start`), Risks ("`monkeypatch.setenv` sets every
required variable").

**What is wrong:** `monkeypatch.chdir(tmp_path)` keeps a developer's `.env` out, but not an
exported shell variable. A developer who exports `BANKING_JWT_SECRET_KEY` to run
`fastapi dev` would see both "missing" tests fail.

**Fix:** in the "missing" tests (or in a small autouse fixture in `test_api_settings.py`):

```python
for name in ("JWT_SECRET_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD", "ACCESS_TOKEN_MINUTES"):
    monkeypatch.delenv(f"BANKING_{name}", raising=False)
```

**Standard:** 07 (tests don't depend on the machine they run on).

**Why:** `delenv(raising=False)` is the opposite of `setenv`, and `monkeypatch` restores both
afterwards.

### 8. Put "not yours = not found" in one helper

**Location:** Design, `Bank`: the ownership check is written in `_require_accessible`, then again
"right after the lookup" in `get_account` and in `statement`.

**What is wrong:** the Reasoning says "not yours" and "not found" are "one code path and can't
drift apart", but the plan writes `if not actor.can_operate(account): raise
AccountNotFoundError(account_id)` in three places.

**Fix:** a tiny module-level helper used by all three:

```python
def _require_access(actor: User, account: Account) -> None:
    """Raise AccountNotFoundError unless actor may operate the account ("not yours" is "not found")."""
    if not actor.can_operate(account):
        raise AccountNotFoundError(account.id)
```

**Standard:** 06 §4 (a plain function, not a method or a class); DRY for a security rule.

**Why:** this is the rule an attacker would probe. With one function there is one line to read
in review and one target for mutation A/B.

### 9. Correct the dependency notes

**Location:** Design, Dependencies table; Revision history.

**What is wrong:**

- PyJWT: the stated reason for the floor ("stays clear of 2.13.x ... fixed in 2.14.0") suggests
  2.14.0 would be fine. `pip-audit` shows that 2.14.0 is still affected by PYSEC-2026-4141 and
  PYSEC-2026-4183, both fixed in **2.15.0**. The floor `>=2.15` is right; the reason is not
  complete.
- pwdlib: the plan says "0.3.x"; the current release is **0.4.2** (no known vulnerabilities in
  0.3.0 or 0.4.2). The other two floors follow "current minor", so `pwdlib[argon2]>=0.4` would be
  consistent.

**Fix (wording):**

> `pyjwt>=2.15`: 2.15.1 is current; 2.13.x and 2.14.0 have advisories fixed in 2.15.0
> (e.g. PYSEC-2026-4141, PYSEC-2026-4183; `pip-audit` lists them).
> `pwdlib[argon2]>=0.4`: 0.4.2 is current.

**Why:** the notes are committed as the reasoning trail (CLAUDE.md "Transparent process"), so
they should match what `pip-audit` reports.

## Nice to know

1. **The pydantic mypy plugin** (`[tool.mypy] plugins = ["pydantic.mypy"]`) makes all
   `BaseSettings` fields optional in `__init__` and accepts `_env_file`. With it, `Settings()`
   needs no ignore (I verified mypy then reports the ignore as unused). The cost: the plugin's
   default `init_typed = false` also loosens type checks on every Pydantic schema's constructor.
   One justified `# type: ignore[call-arg]` is the smaller change, so the plan's choice is fine.
   The trade-off is worth one sentence in guide 09 §8.
2. **`hide_input_in_errors=True` does not keep the password out of responses.** It only changes
   `str(ValidationError)`. `exc.errors()` still has `"input": "short-secret"`; I checked, and
   FastAPI's *default* 422 body includes it. The password never reaches clients here because
   `errors.py` copies only `loc`, `msg` and `type` into `FieldError`. That allow-list is the real
   guarantee, and `test_create_client_with_short_password_returns_422_without_echoing_it` pins it.
   Keep `hide_input_in_errors` (it protects logs that print the exception), but say in the plan
   which mechanism does what.
3. **`Field(min_length=15, max_length=128)` on `SecretStr`** works too, and it puts
   `minLength`/`maxLength` into the OpenAPI schema (the `AfterValidator` version shows only a
   `$ref`). Its message is pydantic's odd "Value should have at least 15 items", though. The
   plan's `AfterValidator` gives a clearer message. Either is fine; `json_schema_extra` can add
   the limits to `/docs` if wanted.
4. **RFC 6750 §3.1** lets a 401 for a bad token say `WWW-Authenticate: Bearer
   error="invalid_token"`. Plain `Bearer` (the plan) is valid and matches FastAPI's tutorial; the
   error attribute is an optional refinement.
5. **Unverified decode in tests.** `test_login_token_expires_after_the_configured_minutes` can
   decode with `TEST_SECRET_KEY` and `algorithms=["HS256"]` instead of `verify_signature=False`.
   That shows the pattern to copy, and avoids `options` dicts with `verify_signature=False`, the
   code path behind PYSEC-2026-4146 in older PyJWT versions.
6. **`UUID(claims["sub"])` also accepts `{...}`, upper-case and `urn:uuid:` forms.** This is
   harmless, because the token is signed and only we mint it. It is a reminder that `UUID()` is
   a parser, not a format check.
7. **Warm `_dummy_hash()` at startup.** Computed lazily, the first unknown-username login pays
   for a hash *and* a verify (about 66 ms instead of 33 ms). That is a one-off, so it hardly
   matters, but calling it once in the lifespan (in a thread) removes the asymmetry and keeps the
   import side-effect-free.
8. **Login floods.** Each Argon2 call holds about 64 MiB and one worker thread of the default
   executor (`min(32, cpu + 4)` threads). Many parallel logins therefore use memory and threads
   that other `to_thread` work also needs. An `asyncio.Semaphore` around hashing is the cheap
   fix. Add it to the "rate limiting" follow-up that is already listed.
9. **`UserNotFoundError` → 401** is right for `get_current_user`, but as a general mapping it
   will surprise later CRs. If CR 14/15 admin code ever raises it ("this client has no login"),
   an authenticated admin would get `401 not_authenticated`. Revisit the mapping when CR 14
   adds `get_by_client`.
10. **`_require_accessible(actor, account_id, *other_account_ids)`** uses varargs for at most one
    extra ID, the receiver. `receiver_id: UUID | None = None` says what it is (06 §1, explicit
    over clever).
11. **`MAX_USERNAME_LENGTH = 32` and `{2,31}` in the pattern state the same rule twice.** Build
    one from the other, e.g.
    `re.compile(rf"[A-Za-z0-9][A-Za-z0-9._-]{{{MIN_USERNAME_LENGTH - 1},{MAX_USERNAME_LENGTH - 1}}}")`,
    or drop the constant if nothing else uses it.
12. **`TOKEN_URL` duplicated in `dependencies.py`.** The test that keeps it equal to
    `f"{API_PREFIX}/auth/token"` is fine. Another option is a tiny `api/paths.py` holding
    `API_PREFIX`, imported by both `main.py` and `dependencies.py`, which removes both the
    duplicate and the circular-import concern.
13. **Java parallel for the 401/403 order:** FastAPI resolves dependencies before validating
    path, query and body parameters. This is like Spring Security's filter chain running before
    `@Valid` on the controller argument. The prototype confirms it on FastAPI 0.168.0, and the
    plan's test that pins it is the right safeguard against an upgrade changing it.

## Checklist results

- **Completeness:** every acceptance criterion maps to named tests (Test plan table). The only
  gap is the timing equaliser test, now possible (Should fix 4).
- **Architecture:** the sync core is kept (`User` has no crypto). Repository and `Bank` stay
  async, and the API stays thin. Role checks are router dependencies, and ownership is checked
  in `Bank` before the lock. `Bank`'s API changes (`actor: User`, `performed_by` on
  `open_account`) are flagged (Q2) and justified. Consistent with `architecture.md`'s Security
  section and its "Who" table.
- **Standards:**
  - no getters or setters (`is_active` is a plain attribute);
  - `NewType` for `PasswordHash`;
  - custom exceptions under `BankingError`, with no builtin shadowing (`PermissionDeniedError`);
  - `Protocol` for `UserRepository`;
  - a lock for username uniqueness;
  - module-level functions for security, with no service class;
  - `asyncio.to_thread` for Argon2;
  - no `float`;
  - `__repr__` without the hash.
- **Steps:** small, ordered, test-first, each ending green, with no temporary code. The renames
  are kept apart from behaviour changes. Docs, `__init__.py` exports, the error mapping and
  `api-errors.md` are all included.
- **Later CRs:**
  - CR 12: keys under `(user.id, key)`.
  - CR 13: `performed_by` on the admin methods.
  - CR 14: `update` and `get_by_client`; `close_account` needs `AdminDep` on the otherwise open
    `/accounts` router, and the 403 table must grow.
  - CR 15: the delete/tombstone question.

  All are noted correctly, and nothing in this plan blocks them.
- **Secrets:** placeholders only, tokens built at runtime, `<your-generated-key>` in docs, and
  `.env` already in `.gitignore`. Gitleaks passes on the planned values and on the current
  feature folder.

## Verdict

**approved with changes.** Fix Must fix 1 in the plan text. Should fix items 1 to 9 are small
additions or corrections to wording and tests; none changes the design.
