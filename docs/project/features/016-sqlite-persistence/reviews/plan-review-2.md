# Plan review

> Reviewer: python-reviewer agent, plan mode, round 2. Reviewed: `plan.md` revision 2 (Draft),
> against [plan review 1](plan-review-1.md), `request.md`, `CLAUDE.md`, python-guide pages 06 to
> 09 and the current code on `feature/016-sqlite-persistence`. The claims below were checked in
> the same throwaway prototype as round 1, outside the repository (SQLAlchemy 2.1.10,
> aiosqlite 0.22.1, pytest 9.2.0, pytest-asyncio 1.5.0, Python 3.14).

## Summary

Revision 2 resolves every item from round 1, the Must-fix included, and the new tests and
mutation checks are well chosen. The N6 stale-data procedure works exactly as written. The
`_ensure_admin` design (N9) is right. Two new problems remain, both in how the round-1 fixes
are *staged* or *tested*, not in the design itself:

- the S3 step-8 sequence can't be green at its first two sub-steps as written;
- the N9 test patches a function in a way that the plan doesn't pin down, and one obvious way is
  order-dependent (flaky).

Neither needs a new plan round. Both are a few lines of plan text.

## Round 1 items: resolution

| Item | Resolved? | Notes |
| --- | --- | --- |
| M1 `hide_parameters` | Yes | In `create_sqlite_engine`, explained, tested, in the mutation table and Risks. Also verified: it hides the values in a `StatementError` raised from a `TypeDecorator` too (`[SQL parameters hidden due to hide_parameters=True]`), so the N2 path doesn't leak either. |
| S1 flush on delete | Yes | Snippet, comment, SQLite-only test that adds through the raw session, mutation check. |
| S2 `dict(details)` | Yes | Schema bullet, step 8f, mutation check. `AuditEntry.__post_init__` copies `details` with `dict(...)` before wrapping it, so the way out is correct too. |
| S3 gradual switch | **Partly**: the idea is right, the sequence has two gaps | See new S1 below. |
| S4 versions | Yes | Q2, Q10 and Risks match PyPI as checked in round 1. |
| S5 `Client.restore` guard | Yes | Docstring, two tests (including "an active client may bear the placeholder name"), Reasoning §8, mutation check. |
| N1 to N8 | Yes | N3 heading reworded; N5 drops the `type: ignore` allowance; N7 adds `*.db-journal`; N8 says "requires Python >= 3.12". |
| N6 stale-data test | Yes, **verified** | See Nice to know N1. |
| N9 `_ensure_admin` | Yes, design correct | Admins can't be deactivated (only `close_client` calls `deactivate`, on customer logins), so "exists and is an admin" needs no `is_active` branch. An invalid `BANKING_ADMIN_USERNAME` still fails as today: `get_user_by_username` returns `UserNotFoundError` for it, then `create_admin` raises `InvalidUsernameError`. The test of it has a problem: see new S2. |

## Must fix

None.

## Should fix

### S1. Step 8 can't be green at its first sub-steps as written

- **Where:** Implementation steps, step 8 (first bullet and 8a); Changes by file, `tests/conftest.py`.
- **What is wrong:** two separate gaps.
  1. The first green step says "build `SqliteUnitOfWork` with the six repository attributes",
     but none of the six `Sqlite*Repository` classes exist yet (they arrive in 8a to 8f).
     `mypy` checks `tests/` too (`files = ["src", "tests", "scripts"]`), and `backend_uow` is
     typed `UnitOfWorkFactory`, so `SqliteUnitOfWork` must already have all six properties with
     the Protocol return types, or mypy fails the step.
  2. 8a removes the marker from `test_shared_unit_of_work.py`, but that module's tests use far
     more than clients. In today's `test_in_memory_unit_of_work.py` the first test stages
     account updates and ledger entries (8b, 8c), and the module also holds the commit/discard
     tests for users, deletes, redaction, idempotency and audit (8c to 8f). Those go red at 8a
     and can only go green at 8f: the very red phase S3 was meant to avoid.
- **Standard:** review checklist "Steps: small, ordered, each starting with a test"; the plan's
  own rule "at the end of every step, `pytest`, ruff and mypy are green".
- **Fix (plan wording):**
  - First bullet of step 8: "`SqliteUnitOfWork` gets all six properties at once. A property
    whose repository isn't written yet raises `NotImplementedError("CR 16 step 8x")`; each
    sub-step replaces one. None is left after 8f." This type-checks
    (`def accounts(self) -> AccountRepository: raise NotImplementedError(...)`) and no test
    reaches it, because the marked tests are deselected.
  - Mark `test_shared_unit_of_work.py` **per test**, not per module: `@pytest.mark.memory_only`
    on each test that needs a repository from a later sub-step. Each sub-step then removes the
    marks of its own repository's tests. `item.get_closest_marker("memory_only")` sees both
    module-level and function-level marks, so the hook stays the same (verified).
  - Say how the hook recognises a SQLite item: by the fixture param, not by the node ID text:

    ```python
    def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
        """Temporary (CR 16 step 8): skip [sqlite] runs of modules not yet on SQLite."""
        keep, drop = [], []
        for item in items:
            callspec = getattr(item, "callspec", None)  # only parametrized items have one
            on_sqlite = callspec is not None and callspec.params.get("backend_uow") == "sqlite"
            (drop if on_sqlite and item.get_closest_marker("memory_only") else keep).append(item)
        if drop:
            config.hook.pytest_deselected(items=drop)  # reported as "N deselected"
            items[:] = keep
    ```

    In the prototype this gave `collected 10 items / 4 deselected / 6 selected`, with a module
    mark, a function mark, and a test that also had its own `parametrize`.
- **Why:** A temporary scaffold has to compile and pass at every step, or it isn't a scaffold.
  `getattr(item, "callspec", None)` is needed because only parametrized items carry a
  `callspec` (in Java terms, it isn't a field of the base class). `pytest_deselected` keeps the
  summary honest: the reader sees how many runs are still switched off.

### S2. The N9 test must patch `hash_password` where `main.py` looks it up

- **Where:** step 12, `test_lifespan_restart_does_not_hash_the_admin_password` ("`hash_password`
  is monkeypatched to count its calls").
- **What is wrong:** two things.
  1. `main.py` does `from banking.api.security import hash_password`, so the name the
     lifespan calls is `banking.api.main.hash_password`. Patching
     `banking.api.security.hash_password` would miss `_ensure_admin`'s call. It would instead
     count the one in `security._dummy_hash()`, which `warm_up()` runs. That one is
     `functools.cache`d **per process**, so whether it counts depends on whether an earlier test
     already filled the cache. The test would pass or fail depending on test order.
  2. Guide 07 §7 says this repo uses `monkeypatch` "only where the thing under test *is* the
     environment". A counting spy is a new kind of use, and the plan doesn't say so.
- **Standard:** guide 07 §7 (mocks and test doubles); guide 07 (deterministic tests).
- **Fix:** in step 12, write:

  ```python
  calls: list[str] = []

  def counting_hash(password: str) -> PasswordHash:
      calls.append("hash")
      return hash_password(password)  # the real function: only the counting is added

  # Patch the name main.py looks up (it imported hash_password into its own namespace).
  monkeypatch.setattr("banking.api.main.hash_password", counting_hash)
  ```

  Assert `calls == []` after the second start only. In Changes by file, add one sentence to
  guide 07 §7: "CR 16 adds one spy: counting `hash_password` calls, because 'does no work' has
  no other observable effect." Alternative: drop the test and keep only the mutation
  "`_ensure_admin` hashes before the lookup", checked by reading. I recommend keeping it with
  the guide note.
- **Why:** "Patch where it is looked up, not where it is defined" is the standard rule (see
  [unittest.mock, where to patch](https://docs.python.org/3/library/unittest.mock.html#where-to-patch)).
  In Java, a static import is bound at compile time and can't be swapped at all. In Python,
  `from x import f` copies a reference into the importing module, so each module has its own
  name to patch.

## Nice to know

**N1. The N6 procedure works as written (verified).** A raw session in
`async with session.begin():`, `get` through a `select`, then a bump with
`update(AccountRow)...values(version=AccountRow.version + 1).execution_options(synchronize_session=False)`.
The repository's `update` then `select`s again and gets **the same identity-mapped object**
(`row2 is row`), still holding version 1, because a `select` doesn't refresh rows already in the
identity map (that would need `populate_existing`). `await session.flush()` raises
`StaleDataError: ... expected to update 1 row(s); 0 were matched`. With the error caught inside
the block, leaving `session.begin()` raised nothing in 2.1.10. Wrapping the whole
`async with session.begin():` in `pytest.raises(StaleDataError)` works too, and is the more
robust form if a later version makes the exit raise `PendingRollbackError`. Either is fine.

**N2. A fixture-level skip is a simpler alternative to the hook.** In `backend_uow`:
`if request.param == "sqlite" and request.node.get_closest_marker("memory_only"): pytest.skip("CR 16 step 8: not on SQLite yet")`.
No hook, and with the project's `-ra` every skip is listed with its reason. The downside is
noise: dozens of skip lines until 8f. Deselecting (S1) is quieter. Both are fine; pick one.

**N3. Make the M1 test's values distinctive.** The error text still contains the SQL and the
SQLite message (`UNIQUE constraint failed: users.username`). Use a username such as
`"leak.probe"` and the test hash constant, never something like `"users"` or `"username"`, or
the assertion could fail for the wrong reason.

**N4. `has_no_update_or_delete` grows over time.** Those sync tests are parametrized over
classes, not over `backend_uow`, so the marker doesn't reach them. At step 5 they list only the
in-memory class. Say that 8c and 8f add the SQLite ledger and audit classes to their params.

**N5. Every new lifespan test needs `clean_environment`.** `development.md` will tell developers
to put `BANKING_DATABASE_URL` in `.env`. A lifespan test without `clean_environment` would then
open the developer's real database. The existing `test_lifespan_creates_a_bank` already uses
it. State it in step 12 for the four new tests. `clean_environment` also changes the working
directory to `tmp_path`, so even a relative URL lands there.

## Verdict

**approved with changes**: apply S1 (step 8 staging: `NotImplementedError` placeholders,
per-test marks in `test_shared_unit_of_work.py`, the hook keyed on `callspec.params`) and S2
(patch `banking.api.main.hash_password`, note the spy in guide 07 §7) in the plan text. No
further review round is needed for them. There are no Must-fix items. Revision 2's architecture,
acceptance-criteria mapping and concurrency design stand.
