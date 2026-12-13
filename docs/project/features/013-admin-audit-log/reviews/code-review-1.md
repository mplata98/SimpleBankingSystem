# Code review

> Reviewer: python-reviewer agent, code mode, round 1.
> Scope: the uncommitted changes on `feature/013-admin-audit-log` (21 modified files and 5 new
> ones) against [request.md](../request.md) and [plan.md](../plan.md) (revision 2, Approved).
> CR 16 is dropped, so storage is in memory only.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **1065 passed**, coverage **100%** (1657 statements, 262 branches, 0 missed). The new modules `audit.py`, `in_memory/audit_log_repository.py` and `api/schemas/audit.py` are fully covered. |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 90 files already formatted |
| `mypy` and `mypy --no-incremental` | Success: no issues found in 83 source files (both) |
| gitleaks working-tree scan (`git ls-files -co --exclude-standard -z \| xargs -0 -n1 gitleaks dir --config .gitleaks.toml --redact ...`, with pre-commit's cached binary) | Exit 0, no findings |
| Extra grep of the diff and the untracked files for home paths, user names, e-mail addresses and IPs | Nothing (only `@router` / `@pytest` decorators matched) |
| **Mutation checks, run independently** on a throwaway copy of `src/` and `tests/` (the repository was not touched) | All 23 tried were killed: A, B, B2, C, C2, D, D2, E, F, G, I, I2, J, K, L, M, N, P, Q, R, S, T, U. Each of the six atomicity mutations (B/B2, C/C2, D/D2) failed exactly the test the plan names. T (the route on a router without `require_admin`) failed `test_admin_endpoint_called_by_customer_returns_403_forbidden[audit-log]` and the `audit-log-query` case of the 403-before-422 test. |

## Focus areas

- **Atomicity in both directions.** Every `_audit` call is the last statement inside the action's
  only `async with self._new_uow() as uow:` block (`bank.py` `create_client`, `rename_client`,
  `open_account`). *Audit fails, so no action:* `CrashingAuditLogUnitOfWork` tests for all three
  actions. *Action fails, so no entry:* the exact `repr(storage)` assertions
  (`..._stores_nothing_when_a_write_fails`, `..._stores_no_opening_deposit_when_account_write_fails`)
  and the new `CrashingClientUpdatesUnitOfWork`, which fails `update()` after a real `get()`.
  Mutations B, B2, C, C2, D and D2 confirm that both directions are pinned for every action.
  Rejected actions (6 parametrized cases) log nothing.
- **Append-only.** The `AuditLogRepository` Protocol has only `append`, `list_newest_first` and
  `count`. The in-memory class has no update or delete (pinned by
  `test_repository_has_no_update_or_delete`). `append` rejects a duplicate ID across staged *and*
  committed data (the `ChainMap` view, mutation M), and entries are frozen, so they are stored
  without copies.
- **Ordering, ties and paging.** `sorted(reversed(list(view.values())), key=timestamp,
  reverse=True)` is correct. `ChainMap.__iter__` walks `reversed(self.maps)`, so storage order is
  committed (in insertion, that is commit, order) and then staged, and the stable sort with a
  reversed input puts the later-stored entry first. The tie test covers committed and staged
  entries together. F and G are killed. The slice `[offset : offset + limit]` and an offset past
  the end are tested at the repository, `Bank` and API levels. `total` comes from `count()` in the
  same block (I and I2 are killed).
- **`AuditEntry` immutability.** The dataclass is `frozen`, `slots` and `kw_only`. `details` is a
  copied `dict` wrapped in `MappingProxyType`. `hash=False` on `details` keeps `hash()` working.
  J, K and L are killed. Also tested: the zone must be `UTC` (`is`, not just a zero offset), and
  the keys and values of `details` must be `str`.
- **No personal data.** `details` are `{"user_id": ...}`, `{}` and `{"client_id": ...,
  "currency": ...}`. `test_audit_log_holds_no_personal_data` (one assertion on `repr(page)`,
  parametrized over both names and the username) kills N. The rule is in the `AuditEntry`
  docstring, a comment in `rename_client`, a comment on `AuditEntryOut.details` and
  `architecture.md`.
- **`performed_by` at every call site and route.** It is required and keyword-only on
  `create_client` and `rename_client`, with `_require_uuid` running first. In `src/` the only
  callers are the two routes in `routes/clients.py`, and both pass `admin.id` from `AdminDep`.
  `open_account`'s route already did. strict mypy passing proves that no call site was missed.
  `test_*_records_the_logged_in_admin` covers all three routes (P is killed).
- **Admin-only access.** The route is on the `admin` router, which carries
  `dependencies=[Depends(require_admin)]`. `ADMIN_ROUTES` includes it (403 for a customer), the
  401 walk covers every route, and a customer's `?limit=0` gets 403, not 422 (T is killed).
- **Private-data rule.** gitleaks and the manual grep are clean. Tests use placeholder names
  (`Ann Smith`, `ann.smith`) and fixed UUIDs.

## Must fix

None.

## Should fix

None.

## Nice to know

1. **`timezone(timedelta(0)) is UTC` is `True`** (`tests/test_audit.py`, the `gmt-zero-offset`
   case). CPython returns the `timezone.utc` singleton for an unnamed zero offset, so that value
   would *pass* the `is UTC` check and the case would test nothing. Naming the zone,
   `timezone(timedelta(0), "GMT")`, makes a distinct object with the same offset, which is what
   the case means to show. Worth a short comment next to it so nobody "simplifies" it later:

   ```python
   # Named: timezone(timedelta(0)) without a name IS datetime.UTC (a singleton), and would pass.
   datetime(2026, 1, 15, 9, 30, tzinfo=timezone(timedelta(0), "GMT")),
   ```

   This is also why `AuditEntry` (like `Transaction`) uses `is UTC` and not
   `utcoffset() == timedelta(0)`: the rule is "the bank's UTC", not "any zone that happens to
   be at +00:00 today". See the [`datetime.timezone` docs](https://docs.python.org/3/library/datetime.html#timezone-objects).

2. **API "records the logged-in admin" tests don't check the status first**
   (`tests/api/test_api_clients.py`, the three new tests). If a request failed, the test would
   still fail, but with `KeyError: 'id'` or `ValueError: not enough values to unpack`, which says
   little about the cause. One line makes the failure readable (guide 07 §3, a clear Assert):

   ```python
   response = await api.patch(f"/api/v1/clients/{client.id}", json={"name": "Ann Jones"})
   assert response.status_code == 200
   ```

3. **`test_audit_log_returns_admin_actions_newest_first` takes its expected IDs from
   `bank.audit_log()`** (`tests/api/test_api_admin.py`). Because entry IDs are random `uuid4`s,
   some read is needed, and the test is still effective: the positional `action` and `target_id`
   values would break if the order were wrong. Reading through a plain `new_uow()` block would
   keep the arrangement independent of the code under test, which is the usual habit. It's a
   taste call; no change required.

4. **`AuditEntry` checks only the timestamp and the types in `details`,** not the types of
   `performed_by`, `target_id` or `action`. That is consistent with `Transaction`, and `Bank`
   guards `performed_by` while the other two come from domain objects. It's worth knowing that
   Python dataclasses, unlike Java constructors with typed parameters, accept any object at
   runtime. Only mypy and explicit `__post_init__` checks catch a `str` where a `UUID` belongs.

5. **Concurrent commits are not a uniqueness check.** `append` rejects an ID already in the
   view, but two *concurrent* blocks staging the same ID would both commit and the second
   `dict.update` would overwrite the first. With `uuid4` IDs this can't happen in practice, and
   the ledger has the same property. A database adapter would enforce it with a primary key.
   This is the reason "no lock needed" (plan Reasoning §8) holds: there is no invariant across
   entries to protect.

6. **Docs line width.** The new text in `docs/python-guide/07-testing.md` §7 and three edited
   paragraphs in `architecture.md` (`create_client(name, *, ...)`, "The ledger and the audit log
   are **append-only**", "per repository, with no `await`...") were not re-wrapped and run past
   about 100 characters. `architecture.md` already had 53 such lines on `main`, and no tool
   enforces it. Re-wrapping when you next touch those paragraphs is enough.

7. **Owner decisions still open.** Q1 (no names in `CLIENT_RENAMED` details, a departure from the
   CR's "e.g. old and new name") and Q3 (the `performed_by` API change) were implemented on the
   plan's defaults and are still marked as pending with the owner in `notes.md`. The code is
   correct for those defaults. If the owner rejects Q1, the plan's fallback (a `redact` operation
   in CR 15) applies, and `test_audit_log_holds_no_personal_data` would need to change.

## Plan deviations

1. **`dated_account` creates the client and opens the account through the fixed-clock `bank`,
   then makes the day-0 100.00 deposit through `dated_bank`** (`tests/test_bank.py`, guide 07 §7
   updated). **Justified.** The stepping clock gives each clock call the next day, and
   `add_client` and `open_account` now each call it for their audit entries, so the old fixture's
   days would have shifted. This is the "fail loudly" behaviour the guide promised. Opening with
   0.00 and depositing 100.00 on day 0 keeps the ledger at one entry per day (four `DEPOSIT` /
   `WITHDRAWAL` entries, balance 140.00), and every statement test passes unchanged. The other
   option, keeping everything on `dated_bank` and shifting every `day(n)` in the statement tests,
   would couple those tests to how many clock calls an admin action makes. The new guide text
   explains the reason.
2. **Two read tests moved from step 4 to step 5** (`test_audit_log_holds_no_personal_data` and
   `test_money_operations_add_no_audit_entries`). **Justified.** Both call `Bank.audit_log()`,
   which only exists after step 5, so they couldn't be written test-first in step 4. Only the
   order changed; the tests and their assertions match the plan.
3. **Minor items.** All **justified**.
   - **Repr strings end in `audit_log=1` where the arrangement calls `add_client`.** This applies
     to `test_open_account_stores_no_opening_deposit_when_account_write_fails` and the new
     rename and open crash tests. The plan said `audit_log=0`, but `add_client` now writes its
     own `CLIENT_CREATED`, so 1 is the correct count. The strings are still exact `repr(storage)`
     comparisons, as step 2 required, and D2 and C are still killed (one extra entry gives
     `audit_log=2`).
   - **The 403-before-422 test was renamed** from `..._with_invalid_body_returns_403_not_422` to
     `..._with_invalid_input_returns_403_not_422` and parametrized. The plan's new `?limit=0`
     case is a query, not a body, so the old name would have been wrong.
   - **A named GMT zone is used.** It was needed, not just a choice; see Nice to know 1.
   - **The commit wording in `architecture.md` changed.** "a commit is three `dict.update`
     calls" became "a few" and "one `dict.update` call per repository". The old text was already
     stale (there were five repositories before this CR and six now), and the new text won't go
     stale again.

No undocumented deviations were found. Every row of the plan's "Changes by file" table is
present, and every acceptance criterion maps to passing tests as in the plan's test table:

- **The immutable `AuditEntry`:** `tests/test_audit.py`.
- **The append-only repository:** `tests/in_memory/test_in_memory_audit_log_repository.py` and
  `tests/in_memory/test_in_memory_unit_of_work.py`.
- **The same unit of work:** the atomicity, rejection and concurrency tests in `tests/test_bank.py`.
- **The endpoint:** `tests/api/test_api_admin.py` and `tests/api/test_api_main.py`.
- **No duplicated money operations:** `test_money_operations_add_no_audit_entries` and
  `test_money_requests_add_no_audit_entries`.

## Verdict

**ready**
