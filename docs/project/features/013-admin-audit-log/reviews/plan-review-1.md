# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `request.md` and `plan.md` revision 1,
> against the current code on `feature/013-admin-audit-log` (CRs 01–12), `CLAUDE.md`,
> `docs/project/architecture.md`, python-guide pages 06–09, and the later CRs 14 and 15 in the inbox.
> CR 16 is dropped, so storage is in memory only.

## Summary

This plan is strong. Every acceptance criterion maps to named tests. It respects the layering:
sync `audit.py`, an async Protocol and an in-memory repository, the entry staged in `Bank`'s
existing unit of work, and a thin route on the admin router that is already guarded.

The two hard parts are handled well:

- **Atomicity in both directions.** One fake fails the audit write, another fails the action's
  write, and Reasoning §2 explains why one fake is not enough.
- **The tension with CR 15.** Under Q1, the log holds no personal data, so it can stay
  strictly append-only.

I checked the risky claims with a throwaway prototype (Python 3.14 from the project `.venv`,
mypy `--strict --python-version 3.12`, FastAPI 0.168, Pydantic 2.14):

| Claim | Result |
| --- | --- |
| `frozen` + `slots` + `kw_only` dataclass, with `object.__setattr__` in `__post_init__` | Works. mypy strict is clean, also with `--warn-unreachable`. |
| `MappingProxyType` details: item assignment raises `TypeError`; the source dict is copied | Confirmed. |
| Equality includes `details`; `hash` excludes it; equal entries hash equal; a set dedupes | Confirmed (proxy `==` proxy delegates to the underlying dict). |
| Mutation L (`hash=False` removed) makes `hash(entry)` raise | Confirmed: `TypeError: unhashable type: 'dict'` (see N1 for the wording). |
| `copy.deepcopy`, `dataclasses.asdict` and pickling fail; `copy.copy` and `dataclasses.replace` work | Confirmed. The plan's Risks section is accurate. |
| `tzinfo is UTC` rejects naive, `+01:00`, `GMT`, `Europe/London` and `ZoneInfo("UTC")`, but accepts `timezone(timedelta(0))` and `fromisoformat("...Z")` | Confirmed, and identical to `Transaction`'s rule. |
| `sorted(reversed(entries), key=ts, reverse=True)` gives newest first, with ties later-first | Confirmed. Mutations F and G each change the order. `reversed(ChainMap.values())` raises, so the plan's `list(...)` is needed. |
| Audit in its own unit of work **after** the action: caught only by the failing-audit fake. **Before** the action: caught only by the failing-action fake | Confirmed with a minimal unit-of-work model. This is exactly the plan's Reasoning §2. |
| `AuditLogQuery` (`extra="forbid"`, `ge` / `le`) read with `Query()` | `limit=0`, `101`, `abc`, `true`, `offset=-1` and `?limt=5` all give 422. Defaults give 50 / 0. |
| Role check before query validation | A customer with `?limit=0` or `?limt=5` gets **403**, not 422 (router dependencies run before query parameters). |

There is no Must-fix item. The Should-fix items are about precision: one unworkable
mutation, mutation coverage of the "both directions" claim, stale docs and docstrings, and one
API test that the plan names but doesn't pin down.

## Must fix

None.

There are no secrets or private data in `request.md` or `plan.md`: no names, no local paths,
no keys. Every acceptance criterion is addressed and tested. The architecture is unchanged in
shape.

## Should fix

### S1. Mutation I can't be applied as written, and its test needs `total > limit`

**Location:** plan, "Mutation checks" row I; Test plan row 4 (`test_audit_log_total_counts_every_entry`).

**What is wrong:** The mutation reads "`count` returns the page length instead of
`len(self._view)`". But `count()` takes no `limit` or `offset`, so the repository has no "page
length" in scope. The developer can't apply this mutation, and step 8 would be skipped or
improvised. The real risk is in `Bank.audit_log`: a `total` taken from the page
(`total=len(entries)`) instead of `count()`. That only shows when the log holds more entries
than `limit`.

**Standard:** 07 §8 (test what can break). Step 8 of the plan requires every mutation to fail
a named test.

**Fix:**

```text
| I | `Bank.audit_log` builds `total=len(entries)` instead of `await uow.audit_log.count()` |
    `test_audit_log_total_counts_every_entry` (3 entries, `limit=2`: `total == 3`, `len(entries) == 2`) |
```

You could also add an I2 for the repository, with a body such as `return len(self._view.maps[0])`
(staged only), killed by `test_count_includes_staged_entries` **after a commit**. The test
needs one committed entry and one staged entry.

**Why:** A mutation check proves a test can fail for the right reason. If the mutation can't
be written, the check proves nothing, and a reader assumes coverage that isn't there.

### S2. The mutation table covers only half of "both directions"

**Location:** plan, "Mutation checks" rows B, C and D; step 4 ("Run the atomicity tests
against both mutation B and mutation C").

**What is wrong:** Reasoning §2 says each action needs both orders tested. But the table has
"after" only for `create_client` (B) and `open_account` (D), and "before" only for
`rename_client` (C). The mirror mutations are killed by existing or planned tests, so nothing
new is needed, but the plan never states this:

| Mirror mutation | Killed by |
| --- | --- |
| `create_client`'s `_audit` in its own unit of work **before** the block | `test_create_client_stores_nothing_when_a_write_fails[client-write]` and `[user-write]`, **only because** their `repr(storage)` strings gain `audit_log=0` in step 2 |
| `rename_client`'s `_audit` in its own unit of work **after** the block | `test_rename_client_keeps_old_name_when_audit_write_fails` |
| `open_account`'s `_audit` in its own unit of work **before** the block | `test_open_account_stores_no_opening_deposit_when_account_write_fails` (repr string with `audit_log=0`) |

The first and third depend on an exact `repr` string. The test
`test_open_account_stores_nothing_when_ledger_write_fails` asserts `list_accounts == []`, so it
would *not* catch an audit entry committed before the action.

**Standard:** CR 05's note "fail each write in turn" (in the CR 05 plan). 07 §7 (fakes that
force a failure).

**Fix:** Add rows B2, C2 and D2 with the tests above. Step 4 then says: "run the atomicity
tests against all six mutations (B, B2, C, C2, D, D2)". In step 2, note that the
`audit_log=0` in those repr strings is what makes them atomicity checks, so that no one later
"simplifies" them into weaker assertions.

**Why:** The owner asked for atomicity "in both directions". A table that lists each direction
for each action is the evidence. It also teaches the general rule: a test that observes the
store through a summary (`repr(storage)`) catches writes to *any* repository, including ones
added later.

### S3. Docs and docstrings that the `performed_by` change makes stale

**Location:** plan, "Changes by file"; `Bank.create_client` and `Bank.rename_client` docstrings.

**What is wrong:** The file table misses four places that become wrong or incomplete:

1. **`docs/python-guide/09-fastapi.md` §3** (around line 95): the `create_client` route example
   calls `bank.create_client(body.name, username=..., password_hash=...)` without an admin
   dependency or `performed_by`. After this CR, the guide's "real file" example no longer
   matches `routes/clients.py`. The plan lists guide 09 §3 only for the query model.
2. **`docs/python-guide/06-pythonic-practices.md`** (around line 474): the
   `bank.create_client("Ann", username="ann", password_hash=body.password)   # mypy: error`
   example is meant to show *one* error, the `PasswordHash` `NewType`. Without `performed_by`,
   mypy now reports a second, unrelated error (missing argument). Add
   `performed_by=admin.id` so the example still makes its single point.
3. **`docs/project/api-errors.md`**, `forbidden` → "Returned by": add
   `GET /api/v1/admin/audit-log`. Also say in `validation_error` that it covers bad
   `limit` / `offset` and unknown query parameters on this endpoint, as it already does for the
   statement's `from` / `to`.
4. **`architecture.md`** line ~348 ("Users (CR 11). `create_client(name, *, username,
   password_hash)`") and line ~339 ("record nothing about who acted until CR 13's audit log")
   are separate from the "Who acts" paragraph. Name both, so the docs step doesn't miss them.

The Raises sections of `create_client` and `rename_client` also need two additions that the
plan doesn't mention:

```python
Raises:
    TypeError: If performed_by is not a UUID, ...  # new guard
    ValueError: If the clock does not return a UTC datetime.  # AuditEntry now built here
```

`open_account` already documents the clock's `ValueError`. Building an `AuditEntry` inside
`create_client` and `rename_client` gives them the same failure mode, and it discards the
whole action, which is correct and worth stating.

**Standard:** `CLAUDE.md` "Documentation rules" ("When you add a tool, convention or design
decision, update the matching page"). 06 §13 (docstrings document what is raised).

**Why:** This repo teaches from its own files. A guide example that no longer matches the
code teaches the wrong thing, and a "mypy: error" example with two errors hides the one it is
about.

### S4. `test_audit_log_holds_no_personal_data` needs a precise shape, and it should cover the username

**Location:** plan, Test plan row 3 ("**CR 15:** `test_audit_log_holds_no_personal_data`
(after create and rename, no entry's `repr` contains either name or the username)").

**What is wrong:** As described, the test loops over entries ("no entry's repr ..."), and
07 §3 asks for no logic in tests. It is also the only guard for Q1, the plan's most important
design rule, so its shape matters. A single `repr` of the whole page makes it one assertion
per forbidden string, with no loop. The generated `AuditLogPage.__repr__` includes every
entry's repr, and so every `details` value.

**Standard:** 07 §3 (Arrange / Act / Assert, no logic in tests). 07 §6 (parametrize).

**Fix:**

```python
@pytest.mark.parametrize("personal", ["Ann Smith", "Ann Jones", "ann.smith"])
async def test_audit_log_holds_no_personal_data(bank: Bank, personal: str) -> None:
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    page = await bank.audit_log()

    assert personal not in repr(page)
```

**Why:** It reads as the rule it guards ("this string never appears"). CR 14 and CR 15 extend
it by adding a parameter, not by copying a loop. The plan's Risks section already asks them to
extend it.

## Nice to know

### N1. "A `MappingProxyType` is not hashable" is almost true

**Location:** plan, `AuditEntry.details` comment and Reasoning §4.

Since Python 3.12, `hash(MappingProxyType(m))` delegates to `hash(m)`
([gh-87995](https://github.com/python/cpython/issues/87995), "What's new in 3.12"). The proxy
is hashable when the mapping it wraps is. Here it wraps a `dict`, so `hash()` raises
`TypeError: unhashable type: 'dict'` (seen in the prototype), and `hash=False` is still
needed. A more precise comment:

```python
# hash=False: the proxy hashes its underlying dict, which is unhashable; details still take
# part in ==. The other fields, the unique id among them, keep equal entries' hashes equal.
```

Hashing a subset of the fields that `==` compares is always safe: equal objects still have
equal hashes. That is the
[`__hash__` contract](https://docs.python.org/3/reference/datamodel.html#object.__hash__),
the same as Java's `equals` / `hashCode`.

### N2. Ties are ordered by commit, not by append

**Location:** Q7; the repository docstring ("equal timestamps list the later-appended entry
first").

`ChainMap.values()` lists committed entries in **commit** order, then this unit of work's
staged ones. If two concurrent units of work append in the order A, B but commit in the order
B, A, then A is listed first. The prototype showed this. With the users lock, and no `await`
between `_audit` and the commit, that can only happen in the racing tests. Still, "the
later-**stored** entry first" is the exact wording. The repository tests can't tell the two
apart, because one block, or sequential blocks, append and commit in the same order.

### N3. Offset drift has a second form

**Location:** Risks ("Offset pages drift").

The plan describes a new entry pushing items down, so a reader sees one entry twice. There is
a second form. An entry stamped early but committed late is sorted **below** entries that a
reader has already paged past, so the reader never sees it. The prototype showed this: an
entry stamped 09:30 and committed after 09:31 and 09:32 lands at the bottom. In memory, the
window between `self._clock()` and the commit is tiny. The fix is still cursor pagination,
which is already under Alternatives. It is worth one more clause in the Risks section.

### N4. Pydantic's lax mode accepts `?limit=1.0`

Lax mode accepts `?limit=1.0` as `1`. A repeated parameter (`?limit=5&limit=6`) takes the last
value. Both are normal FastAPI / Pydantic behaviour (the prototype returned 200 for each), so
don't add `1.0` to the 422 parametrize list. `strict=True` would not help here: query values
are always strings, and a strict `int` rejects `"5"` too.

### N5. Add the audit-log route to the 403-before-422 test

`test_admin_endpoint_called_by_customer_with_invalid_body_returns_403_not_422` in
`tests/api/test_api_main.py` proves that a customer never learns an admin endpoint's schema.
The prototype showed that the same holds for query models (`?limit=0` as a customer gives 403).
A second case, `GET /api/v1/admin/audit-log?limit=0`, documents it for the new kind of input.
It costs one parametrize entry.

### N6. API tests will see entries from the fixtures

Once `add_client` passes `performed_by=TEST_USER_ID`, the `opened_account` / `customer` chain
in `conftest.py` writes `CLIENT_CREATED` and `ACCOUNT_OPENED` entries. Any API audit-log test
that also uses `customer_api` starts with those entries in the log, while `create_admin` (the
`admin` fixture) adds none. Write the expected JSON from what the test itself arranges, or use
only the `api` fixture in those tests.

### N7. Q1 also departs from the CR 05 note, and dangling IDs are fine

- The CR 05 plan's "Notes for later CRs" suggested taking the old name from `client.name`
  before `client.rename(...)`. Q1 overrides that too. Name it next to the CR's example, so the
  owner sees both sources when confirming Q1.
- After CR 15 deletes the login, `CLIENT_CREATED`'s `{"user_id": ...}` points at a user that
  no longer exists. This is consistent with the owner's "same IDs, never deleted" decision for
  the ledger. An ID that leads only to an anonymised record is no longer personal data in
  practice. Worth one sentence in the CR 15 note, so CR 15's architect doesn't treat it as a
  bug.
- Q1 is the right default. The CR says "e.g. old and new name", which is an example, not a
  criterion. The plan flags it for the owner and gives the fallback (`redact(target_id)`).

### N8. Smaller points

- **`create_admin` and future CRs:** Q2's reasoning holds today ("no admin performs it").
  Add a line under "Notes for later CRs": *if an admin-creation endpoint is ever added, it is
  an admin action and must be audited* (a new `AuditAction` value).
- **CR 14's `CLIENT_CLOSED` details:** values are `str`, so "the closed account IDs" would be
  a joined string (for example comma-separated). Say so in the CR 14 note, or suggest one
  `ACCOUNT_CLOSED` entry per account instead, which needs no list encoding.
- **Names:** `AuditLogPage.entries` becomes `AuditLogPageOut.items`. That is fine (the API
  envelope uses `items`), but one comment on `from_domain` saves a reader the double take.
- **Why `@property` and `@override` work for the fake:** `CrashingAuditLogUnitOfWork` keeps
  `@property` outermost, as the existing fakes do. The plan's snippet already does this.

## Verdict

**approved with changes**

Apply S1–S4 in revision 2. They are wording and test-shape changes, with no redesign. The
owner still needs to confirm the two flagged defaults, **Q1** (no names in `details`) and
**Q3** (`performed_by` on `create_client` / `rename_client`), before implementation starts.
