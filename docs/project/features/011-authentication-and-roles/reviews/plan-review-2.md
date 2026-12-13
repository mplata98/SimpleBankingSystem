# Plan review

> Reviewer: python-reviewer (plan mode, round 2, focused). Reviewed: `plan.md` revision 2 against
> [plan review 1](plan-review-1.md), the current code (`api/main.py`, `api/dependencies.py`, the
> routes, `tests/conftest.py`, `tests/helpers.py`, `tests/api/test_api_dependencies.py`,
> `tests/api/test_api_main.py`) and `request.md`.
> Scope: (1) are M1, S1 to S9 and the applied Nice-to-know items resolved; (2) do the revision 2
> changes add new problems, especially `api/paths.py`, `warm_up()` in the lifespan,
> `TEST_PASSWORD_HASH` computed at import, and the autouse environment isolation.
> Risky claims were checked in a throwaway prototype in a scratch virtualenv outside the
> repository (same library versions as round 1); the project `.venv` was not touched.

## Summary

Revision 2 resolves every round 1 finding. The new pieces are sound: `api/paths.py` has no
imports from the package, so it can't create a cycle; `TEST_PASSWORD_HASH` passes gitleaks and
costs one hash per run; `warm_up()` in the lifespan is right. Two new, small test problems came
in with the revision: the planned warm-up test can't fail in the suite's normal order, and the
environment-isolation fixture is defined in one test module but needed in three. Neither touches
the design.

### Round 1 findings

| Finding | Status | Where in revision 2 |
| --- | --- | --- |
| M1 `settings` fixture fails mypy | **Resolved.** Every field explicit, `SecretStr(...)`, no `_env_file`; new `test_settings_passed_explicitly_ignore_the_environment`. | Step 7 snippet, Risks, Design (settings bullets) |
| S1 HS384 key-length warning | **Resolved.** `"test-secret-key-" + "0" * 48` is 64 characters. | Changes by file (`helpers.py`) |
| S2 `alg: none`, tampered signature | **Resolved** (plus `empty`). | Step 7, Test plan last row |
| S3 malformed / look-alike login names | **Resolved.** `get_user_by_username` applies `USERNAME_PATTERN` and only raises `UserNotFoundError`; Bank and login tests added. | Q4, Design, Reasoning, Test plan |
| S4 dummy-hash test | **Resolved**, with mutation J. | Notes on the tests |
| S5 `create_admin` takes `_users_lock` | **Resolved**; race test parametrized over three pairs; mutation G covers both methods. | Design snippet, Q15, step 6 |
| S6 fake hash gives 500 | **Resolved** with option (a); `verify_password` documents and propagates `UnknownHashError`, with a test. | Q16, `helpers.py`, Reasoning |
| S7 exported variables in "missing" tests | **Resolved in intent**, but see new Should fix 2 (where the fixture lives). | Step 4, step 10, Risks |
| S8 one `_require_access` helper | **Resolved**; mutation B targets it. | Design |
| S9 dependency notes | **Resolved.** | Dependencies table |
| N1, N2, N3, N5, N8, N9, N10, N11, N13 | **Applied as described.** I checked that the N11 pattern renders as `[A-Za-z0-9][A-Za-z0-9._-]{2,31}` (`"ab"` rejected, 32 characters accepted, 33 rejected). | Design, Alternatives, Risks, Notes for later CRs |
| N7 `warm_up()` | **Applied**, but its test is vacuous: new Should fix 1. | Design, lifespan, step 10 |
| N12 `api/paths.py` | **Applied**, no problems (see below). | Design, Changes by file |

### What the prototype checked this round

| Claim or concern | Result |
| --- | --- |
| `api/paths.py` and the import graph | **No cycle.** `paths.py` imports only `typing`. Planned edges: `main` → `paths`, routes, `settings`, `security`; routes → `dependencies`; `dependencies` → `paths`, `security`, `settings`, `bank`; `settings` → `security` (for `Password`); `security` → `bank`, `user`, `exceptions`, pwdlib, PyJWT; `tests/helpers.py` → `security`. Nothing under `banking/` outside `api/` imports `api/`. Today nothing in `tests/` imports `API_PREFIX` from `main.py`; the only other uses are guide 09 (line 241) and `architecture.md` (line 63), and both are in Changes by file and in the step 12 grep. |
| `TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)` under gitleaks | **Clean** with the repository's `.gitleaks.toml`. I scanned a `helpers.py` sample holding `TEST_USER_ID`, the 64-character `TEST_SECRET_KEY`, `TEST_PASSWORD` and `TEST_PASSWORD_HASH`, and a `conftest.py` sample with the `settings` fixture and `monkeypatch.setenv` lines. No hash literal is ever written to a file, because the hash is computed at run time. The current feature folder (plan, notes, reviews) also scans clean. |
| Suite speed | Today: 584 tests in about 5.0 s. New Argon2 work: 1 hash at `helpers.py` import, about 11 `POST /clients` hashes, roughly 15 login verifies, and 2 hashes per lifespan test. That is about 40 calls × 33 ms ≈ 1.3 s, so roughly +25 %. Acceptable; the plan's "follow-up if it slows noticeably" is enough. |
| Planned `test_lifespan_warms_up_the_dummy_hash` (`currsize == 1` after startup) | **Passes even when the lifespan does not call `warm_up`**, once any earlier test has used `_dummy_hash`. See Should fix 1. |
| `pydantic-settings` and lower-case exported names | `banking_jwt_secret_key` (lower case) **is read** (`case_sensitive=False` is the default), so a fixed list of upper-case names doesn't remove it. See Should fix 2. |
| `asyncio.to_thread(verify_password, password, _dummy_hash())` | When the cache is cold, `_dummy_hash()` runs **on the event-loop thread** (arguments are evaluated before the call). See Nice to know 1. |

## Must fix

None.

## Should fix

### 1. `test_lifespan_warms_up_the_dummy_hash` can't fail in the normal test order

**Location:** step 10 (`test_lifespan_warms_up_the_dummy_hash`: "`_dummy_hash.cache_info().currsize == 1` after startup"); mutation table.

**What is wrong:** `functools.cache` is process-wide, so the cache is shared by every test in the
run. pytest runs `tests/api/test_api_auth.py` (the unknown-username login tests) before
`tests/api/test_api_dependencies.py`, so by the time the lifespan test runs, `currsize` is
already 1. The assertion then holds whether or not the lifespan calls `warm_up()`. In the
prototype, the planned test passed both with and without the `warm_up()` call.

**Standard:** 07 §8 (a test must be able to fail); "every test is independent of the others" (07).

**Fix:** clear the cache in Arrange, so the test sees only what the lifespan does. Add the
matching mutation.

```python
async def test_lifespan_warms_up_the_dummy_hash(clean_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANKING_JWT_SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("BANKING_ADMIN_PASSWORD", TEST_PASSWORD)
    _dummy_hash.cache_clear()  # the cache is process-wide: start from "not computed"
    app = create_app()

    async with app.router.lifespan_context(app):
        assert _dummy_hash.cache_info().currsize == 1
```

| # | Mutation | Expected to fail |
| --- | --- | --- |
| K | remove `await asyncio.to_thread(warm_up)` from the lifespan | `test_lifespan_warms_up_the_dummy_hash` |

Verified in the prototype: with `cache_clear()` first, the test fails without `warm_up()` and
passes with it. `cache_clear()` is safe for the other tests: the dummy-hash test counts
`hits + misses` relative to its own "before", so it doesn't care what earlier tests left.

**Why:** shared module state (a cache, a registry, a singleton) leaks between tests. A test that
reads it must set it up itself; otherwise it checks the test order, not the code. The Java
parallel is a `static` cache that one JUnit test fills for the next.

### 2. Put the environment-isolation fixture in `conftest.py`, and match the prefix, not a fixed list

**Location:** step 4 (the autouse `clean_environment` fixture in `test_api_settings.py`); step 10
("The lifespan tests use the same `delenv` / `chdir(tmp_path)` isolation as step 4"; "let
`test_lifespan_creates_a_bank` set the environment"); Risks ("Tests and the developer's
environment").

**What is wrong:** two things.

1. An autouse fixture defined in `test_api_settings.py` applies only to that module. The
   lifespan tests live in `test_api_dependencies.py` and `test_api_main.py`
   (`test_lifespan_creates_a_bank`), so step 10 would either copy the fixture twice or forget
   it. In the second case a developer's exported `BANKING_*` variable or local `.env` changes
   those tests again (round 1's S7, back through a side door).
2. The fixed list of four names misses lower-case spellings: `pydantic-settings` matches
   environment names case-insensitively by default, so an exported `banking_jwt_secret_key` is
   still read (verified). A fixed list also has to be updated whenever `Settings` gains a field.

**Standard:** 07 §4 (shared setup goes in `conftest.py` fixtures); 07 (tests don't depend on the
machine they run on).

**Fix:** a named, non-autouse fixture in `tests/conftest.py`. Verified mypy-strict and ruff clean:

```python
@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No exported BANKING_* variable and no developer .env may change the test."""
    for name in list(os.environ):
        if name.upper().startswith("BANKING_"):  # pydantic-settings matches case-insensitively
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)  # env_file=".env" is relative to the working directory
```

Use it with `pytestmark = pytest.mark.usefixtures("clean_environment")` at the top of
`test_api_settings.py`, and as a parameter (or `@pytest.mark.usefixtures`) on each lifespan
test in `test_api_dependencies.py` and `test_api_main.py`. Leave it out of autouse in
`conftest.py`: changing to `tmp_path` for all 600 tests would hide what each test really needs.
Update the step 4 snippet, the step 10 wording and the Risks bullet.

**Why:** a fixture is the pytest way to share setup, so the same rule is written once and named
where it is used. Scanning by prefix states the real rule ("nothing of ours from outside") rather
than a list that goes stale.

## Nice to know

1. **Arguments are evaluated before the call, in the caller's thread.** The natural code in
   `authenticate` is `await asyncio.to_thread(verify_password, password, _dummy_hash())`. If the
   cache is cold, `_dummy_hash()` hashes on the event loop before `to_thread` even starts.
   `warm_up()` makes this a non-issue in production, and tests without the lifespan only pay it
   once. To make it independent of startup, move the call into the thread:

   ```python
   def _verify_against_dummy(password: str) -> None:
       """Spend the time of a real verify, so an unknown username isn't faster."""
       verify_password(password, _dummy_hash())

   await asyncio.to_thread(_verify_against_dummy, password)
   ```

   `functools.cache` doesn't lock: two cold calls in two threads may both compute the hash, and
   one result wins. That is harmless here, because any random hash works.

2. **Import-time work in `helpers.py` vs "no side effects on import" in `security.py`.** The plan
   keeps `security.py` free of work at import, but computes `TEST_PASSWORD_HASH` when
   `helpers.py` is imported. The two choices fit their contexts: production modules are imported
   by tools (`fastapi dev`, mypy, docs), while `helpers.py` is only imported by the test run that
   needs the value, and a constant (unlike a fixture) can be used inside
   `@pytest.mark.parametrize` lists. One sentence in the Reasoning ("Test data fails like real
   data") saying so would stop a later reader from "fixing" one to match the other.

3. **Suite cost estimate.** About +1.3 s on a 5 s suite (see the table above). If it ever
   matters, the right lever is a cheaper hasher injected in tests (the plan's follow-up), not
   fewer API tests.

## Plan deviations

Not applicable (plan mode).

## Verdict

**approved with changes.** Both Should fix items are small edits to the test steps (step 4,
step 10, the mutation table and one Risks bullet). No design changes are needed, and nothing is
left over from round 1.
