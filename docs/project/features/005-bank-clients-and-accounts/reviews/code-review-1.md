# Code review

> Reviewer: python-reviewer agent, code mode, round 1.
> Feature: CR-005 Bank service for clients and accounts. Compared with [plan.md](../plan.md)
> (revision 2, Approved) and [request.md](../request.md). Changes reviewed: the uncommitted
> working tree on `feature/005-bank-clients-and-accounts` (`git diff` plus the new
> `src/banking/bank.py` and `tests/test_bank.py`). CR 16 (SQLite) is dropped; nothing here
> should plan for a database, and nothing does.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 311 passed; coverage **100%** (527 statements, 102 branches, 0 missed) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 35 files already formatted |
| `mypy` | Success: no issues found in 28 source files |
| `mypy --no-incremental` | Success: no issues found in 28 source files (no stale-cache Protocol drift) |
| `pre-commit run gitleaks --all-files` | Passed |
| Private-data scan of every changed and new file (local paths, emails, personal names, keys, hosts/IPs) | Clean. Only placeholders (`Ann Smith`, `Bob Jones`, `Cara Lee`, `http://test`) and the pre-existing documented `127.0.0.1:8000` dev URL in guide 09. |

Reviewer's own mutation check (in a scratch copy, not in the repo): moving the
`accounts.add` into a second unit of work after `transactions.append` (plan mutation B) makes
exactly `test_open_account_stores_no_opening_deposit_when_account_write_fails` fail. That
confirms the developer's report in `notes.md` (A fails the ledger-crash test, B the
accounts-crash test).

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| `Bank` receives repositories, UoW and clock through `__init__` (UoW factory + clock, plan Q1) | `Bank.__init__(*, new_uow, clock=utc_now)` | `test_bank_stores_clients_through_injected_unit_of_work_factory`, `timestamp == FIXED_TIME` in `test_open_account_with_positive_balance_records_opening_deposit`, the two crashing-bank tests |
| `create_client(name)` returns the new client | yes | `test_create_client_returns_active_client_with_given_name`, `..._allows_duplicate_names`, `..._with_invalid_name_raises_and_stores_nothing` |
| `get_client` returns it or raises `ClientNotFoundError` | yes | `test_get_client_returns_created_client`, `test_get_unknown_client_raises_client_not_found` |
| `list_clients` returns all clients | yes | `test_list_clients_returns_all_clients_in_creation_order`, `..._without_clients_returns_empty_list` |
| `rename_client` changes the name; old transactions keep the old `client_name` | yes | four `test_rename_*` tests, including `..._keeps_old_name_in_existing_transactions` |
| `open_account` creates an account; > 0 stores the opening `DEPOSIT` in the same UoW | yes, one `async with` block | seven `test_open_account_*` tests, including both atomicity tests |
| Several accounts, also in one currency | yes (no restriction in `Bank`) | `test_client_can_open_several_accounts_in_same_and_other_currencies` |
| `get_account` and `list_accounts` | yes | `test_get_account_*`, four `test_list_accounts_*` tests |

Every planned test exists with the planned name; the CR 04 follow-ups (duplicate `add` inside one
block, unpacking `Account.open` in the `account` fixture) are done; `Bank` is re-exported and
`test_package.py` is updated; architecture.md and guide pages 06 to 09 are updated as the plan's
"Changes by file" table says.

## Must fix

None.

## Should fix

### S1. Guide 07 §4: the test snippet is labelled as the real file but is not

- **Location:** `docs/python-guide/07-testing.md`, the code block in §4 after the `bank` fixture
  (`# tests/test_bank.py  (async service: async test, see section 10)` /
  `async def test_get_client_returns_created_client`).
- **What is wrong:** the plan (Changes by file, guide 07) removes the "illustrative" label from
  this block because the `bank` fixture is now real, and the fixture half is now verbatim. The
  test half still shows the old one-liner
  `assert (await bank.get_client(client.id)).id == client.id`, while the real test of that name in
  `tests/test_bank.py` (lines 111-119) has a separate Act line and compares `id`, `name` and
  `status`. A reader who opens the file will find different code, and the snippet folds the Act
  step into the assert, which the same guide discourages.
- **Standard:** 07 §2 (Arrange/Act/Assert: one Act line, then asserts); CLAUDE.md
  "Explain concepts using this repo's real files".
- **Fix** (copy the real test, shortened):

  ```python
  # tests/test_bank.py  (async service: async test, see section 10)
  async def test_get_client_returns_created_client(bank: Bank) -> None:
      client = await bank.create_client("Ann Smith")

      loaded = await bank.get_client(client.id)

      assert loaded.id == client.id   # a copy: compare IDs and fields, not `is`
      assert loaded.name == "Ann Smith"
  ```

- **Why:** the guide's value for a learner is that every snippet can be found in the repo. A
  snippet that claims a file path but differs from it teaches the reader to distrust the others.

## Nice to know

### N1. `_require_uuid(value: UUID, ...)`: why the annotation says `UUID` although it guards non-UUIDs

`src/banking/bank.py:141`. The parameter is typed `UUID` because callers pass the method's own
`client_id: UUID`; a type of `object` would be the more literal description ("anything may
arrive here"). Both pass mypy strict here. The current choice matches the codebase's
convention (`Money.__post_init__` checks `isinstance(self.amount, Decimal)` on a field typed
`Decimal`), so keep it. Be aware that if the project ever enables mypy's `warn_unreachable`,
mypy would report the `raise` as unreachable (it trusts the annotation); the fix then is
`value: object`. Type hints are not enforced at runtime
([PEP 484, "non-goals"](https://peps.python.org/pep-0484/#non-goals)), which is exactly why the
runtime guard exists.

### N2. `self._new_uow: Final = new_uow` with no explicit type

`src/banking/bank.py:25-26`. A bare `Final` lets mypy infer the type from the right-hand side
(`UnitOfWorkFactory`, `Clock`), so repeating it would be noise. This is the Python counterpart of
Java's `private final UnitOfWorkFactory newUow;`, except that `Final` is checked only by mypy,
not at runtime ([PEP 591](https://peps.python.org/pep-0591/)).

### N3. `return` inside `async with`, and why it is safe here

`get_client`, `list_clients`, `get_account` and `list_accounts` return from inside the block. The
return value is computed first, then `__aexit__` runs (and commits a no-op), and only then does
the caller get the value: the same order as Java's `return` inside try-with-resources. mypy
accepts it without a trailing `raise` because `UnitOfWork.__aexit__` is declared `-> None`, so the
block can't swallow an exception. The learner comment at line 50-51 explains this well.

### N4. The string-ID test for `get_account` passes a client ID

`tests/test_bank.py:392-407` passes `str(client.id)` to all three lookups, including
`get_account`. It still proves the guard (the message names `account_id`), so it is correct. The
comment above it ("a misleading 'not found' for a client that exists") is strictly true only for
the two client lookups; for `get_account` an account would have to exist. Not worth extra
arrangement; just know why the rationale is phrased around clients.

### N5. `CrashingAccounts.get` / `update` raise, but no test reaches them

`tests/test_bank.py:72-76`. They exist only to satisfy the `AccountRepository` Protocol (mypy
checks the fake at the Protocol-typed property). Raising is a good choice: if a future `Bank`
method starts calling them through this fake, the test fails loudly instead of returning a
plausible fake value. This is the "fake, not mock" style of 07 §7: a real implementation of the
interface with deliberately broken behaviour, no recorded calls.

### N6. The `@property` / `@override` order in the fakes

`tests/test_bank.py:58-63`. The learner comment is right: with `@property` outermost,
`typing.override` sets `__override__` on the getter function. In the other order it would try to
set it on the `property` object, fail silently, and the runtime marker would be lost (mypy would
still check it statically). See
[PEP 698, "Limitations of setting `__override__`"](https://peps.python.org/pep-0698/#limitations-of-setting-override).

### N7. `Bank` as a plain class rather than module functions or a `@dataclass`

The plan's Alternatives table covers this; worth restating for a Java developer: Python doesn't
force a class, but `Bank` holds state (its two collaborators now, a lock registry in CR 06), so a
class is the right tool. It is not a singleton: the composition root makes one and passes it on,
which is what makes the tests' `crashing_bank` next to `bank` possible.

## Plan deviations

| Deviation | Justified? |
| --- | --- |
| `list_clients` (plan step 2) and `list_accounts` (step 5) were written earlier than their steps, because tests in steps 1 and 3 assert "nothing stored" through them (`assert await bank.list_clients() == []`, `assert await bank.list_accounts(client.id) == []`). Their own tests were still added in their planned steps. | **Justified.** The plan's test details themselves use these methods in earlier steps, so the order in the plan could not be followed literally. The behaviour and tests match the plan exactly. |
| Learner comments added in `bank.py`, `tests/test_bank.py` and `tests/conftest.py` beyond the plan's snippets (DI rationale, `return` inside `async with`, `@property`/`@override` order, snapshot copies, why the repr has no counts). | **Justified.** CLAUDE.md asks to explain non-obvious choices for the learner; the comments are accurate and short. |
| `bank` fixture docstring has a second paragraph ("A sync fixture: building a Bank awaits nothing...") not in the plan's snippet. | **Justified**, same reason. |
| No other deviations found: signatures, method bodies, check order, docstrings (`Raises:` lists), test names and parametrize ids match the plan. | - |

## Verdict

**ready**

No Must-fix items; all checks pass at 100% coverage, every acceptance criterion is implemented
and tested, the atomicity tests are proven to bite in both write orders, and no private data was
found. S1 is a small doc correction that can be made before the commit without another review
round.
