# Code review

> Reviewer: python-reviewer agent, code mode, round 1.
> Scope: uncommitted working tree on `feature/004-repositories-and-unit-of-work` vs `HEAD`
> (including untracked files), checked against [request.md](../request.md),
> [plan.md](../plan.md) (approved revision 2), `CLAUDE.md` and python-guide pages 06 to 09.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **277 passed** (199 before + 78 new), **100% line and branch coverage**, no missing lines |
| `ruff check .` | All checks passed (including `PT012`) |
| `ruff format --check .` | 33 files already formatted |
| `mypy` (strict) | Success, 26 source files |
| `mypy --no-incremental` | Success, 26 source files |
| `pre-commit run gitleaks --all-files` | Passed |
| Scan of changed files for local paths, e-mail addresses, names, keys | Nothing found |

**Extra check (Protocol drift really is caught).** On a throw-away copy of the repo I made
`InMemoryClientRepository.update` a plain `def` (not `async def`) and ran `mypy --no-incremental`.
mypy reported it at `in_memory/unit_of_work.py:76` (`return self._clients`), with the
expected/got signatures. So the plan's S1 decision works as designed: the properties typed with
the Protocols are where conformance is checked, next to the implementation.

## Acceptance criteria

| Criterion | Implemented | Tested by |
| --- | --- | --- |
| Async `Protocol`s `ClientRepository`, `AccountRepository`, `TransactionRepository` | `src/banking/repositories.py`, full `Raises:` docstrings, no `@runtime_checkable` | mypy (properties typed with the Protocols; `new_uow` typed `UnitOfWorkFactory`), verified by the drift check above |
| In-memory implementations backed by dicts; unknown IDs raise `ClientNotFoundError` / `AccountNotFoundError` | `src/banking/in_memory/*.py`, `exceptions.py` | `test_get_unknown_*`, `test_update_unknown_*`, `test_*_not_found_error_message_names_*` |
| `AccountRepository` lists accounts by client | `list_by_client` | `test_list_by_client_returns_only_that_clients_accounts`, `..._without_accounts_returns_empty_list` |
| Ledger append-only, time order, optional date range | `InMemoryTransactionRepository` | `test_ledger_has_no_update_or_delete`, ordering, half-open range, time-zone and guard tests |
| `async with uow:`; visible only after normal exit; nothing applied on error | `InMemoryUnitOfWork` | `test_staged_changes_are_invisible_..._until_exit`, `test_cancellation_...`, `test_..._reused_after_rollback`, `test_concurrent_units_of_work_keep_their_changes_apart` |
| Rollback test: two account updates + two transactions, then an exception, leaves storage unchanged | | `test_exception_after_staging_two_updates_and_two_transactions_changes_nothing` |

Every test listed in the plan's "Tests per file" exists under the planned name, and the five
`repr` tests and the `__all__` test are present.

## Must fix

None.

## Should fix

None.

## Nice to know

**N1. Prefix-only `match=` on the `TypeError` tests**
(`tests/in_memory/test_in_memory_client_repository.py:153, 162`,
`test_in_memory_account_repository.py:164, 173`, `test_in_memory_transaction_repository.py:152, 186`).
`match=re.escape("client must be a Client, not ")` checks the start of the message but not the
type name, which is the part that helps whoever reads the error. The plan's test-writing note asks
for "the full message". The parametrize list can carry the expected text, at no extra cost:

```python
@pytest.mark.parametrize(
    ("value", "type_name"),
    [(None, "NoneType"), ("Ann Smith", "str"), (uuid4(), "UUID")],
    ids=["none", "str", "uuid"],
)
async def test_add_non_client_raises_type_error(
    new_uow: UnitOfWorkFactory, value: object, type_name: str
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape(f"client must be a Client, not {type_name}")):
            await uow.clients.add(value)  # type: ignore[arg-type]  # runtime guard
```

`re.search` (what `match=` uses) finds the pattern anywhere in the message, so a prefix only
proves that the message *contains* that text. This is optional: the messages are for developers,
not users (07 §5: "use `match=` when the message matters").

**N2. `usd("0")` vs `usd("0.00")`** (`test_in_memory_unit_of_work.py:231`). It passes because
`Decimal("0") == Decimal("0.00")` (Decimal equality compares values, not exponents). But
`Money` stores amounts "exactly as given, never normalised", and every other assertion in the
suite uses the two-decimal form the requirements use. `usd("0.00")` reads more consistently.

**N3. Unpack `Account.open` rather than indexing it** (`tests/conftest.py:46-48`, moved
unchanged from `test_account.py`, also shown in guide 07 §4).

```python
account, _opening = Account.open(
    client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
)
return account
```

Tuple unpacking names both parts. `[0]` makes the reader look up what the tuple holds. In Java you
would return a small record here. In Python, returning a tuple and unpacking it at the call site
is the idiom. It is a pre-existing line, so it is fine to leave for a later tidy-up.

**N4. Two behaviours that work but aren't pinned by a test.** Coverage is 100% because the same
lines run in other tests, but neither of these is asserted:
- *Duplicate `add` inside one block* (`add(x)`, then `add(x)` before exit). It raises today because
  `in` on a `ChainMap` checks the staged map too. That is read-your-writes for the duplicate check,
  and CR 05's `create_client` relies on it.
- *`update` keeps the list position.* `dict.update` on an existing key keeps its insertion
  position, so a renamed client stays where it was in `list_all`. The Protocol docstring says
  "in the order they were added", and a CR 16 backend that orders by `updated_at` would break it.
  CR 16's shared tests are where this matters, so a one-line test now would protect that backend.

Line coverage measures what *ran*, not what was *checked*. That is why 07 asks for a test per
behaviour, not per line.

**N5. `Session` in guide 08 §7 is an undefined name** (`docs/python-guide/08-async.md:296`). The
change away from `repo: ClientRepository` was right, because the real Protocol has no
`begin` / `commit` / `rollback`. A reader may still look for a `Session` class in the repo. One
comment fixes that: `# session: a database session, e.g. SQLAlchemy's AsyncSession (CR 16)`.

**N6. Teaching point: the `self._staging is not None` check in `__aexit__`**
(`in_memory/unit_of_work.py:137`). The developer added it so that mypy narrows
`InMemoryStorage | None`, and the comment says so. This is better than `assert self._staging is not None`:
`python -O` strips asserts, so they shouldn't carry logic. The check also lets mypy confirm the
`apply()` call is safe. The other option is to drop the `| None` and use a sentinel `active: bool`,
but that would need four `None` checks in the properties anyway. Keep it.

**N7. Teaching point: why the concurrency test really proves "per UoW"**
(`test_in_memory_unit_of_work.py:192`). The two `asyncio.sleep(0)` calls make the tasks run in this
order: A stages, B stages, A commits, B crashes. If the staging area were shared, A's commit would
also apply B's deposit, and `second_after.balance` would be 30.00, so the test would fail. A
concurrency test is only useful if it fails under the bug it targets. This one does, with no real
sleeps.

**N8. Things done well, worth keeping as patterns:**
- `raise ClientNotFoundError(client_id) from None` hides the `KeyError` that adds nothing (06 §7).
- Reprs show counts, never names. Names are personal data, and reprs end up in logs and
  tracebacks.
- `__aexit__ -> None` with `try` / `finally`: the instance always ends up inactive, and no
  exception is ever swallowed.
- Bound checks happen before filtering, so an empty ledger still rejects a naive datetime (the
  comment explains why).
- The rollback test models the real CR 07 transfer (load both, withdraw and deposit, two
  `update`s, two `append`s, then crash) rather than staging arbitrary data.

## Plan deviations

| # | Deviation | Assessment |
| --- | --- | --- |
| 1 | The `account` fixture also moved to `conftest.py` (the plan named only `client`) | **Justified.** `test_account.py` and three in-memory test files use it. Guide 07 §4: "fixtures used by several files go in `conftest.py`". The docstring now says "not stored anywhere yet", which matters now that storage exists. |
| 2 | `in_memory/__init__.py` created in step 3, not step 8 | **Justified.** `conftest.py` and the tests import `from banking.in_memory import ...` from the start. Creating the package early saved a temporary deep-import path. Step 8's test is present. |
| 3 | UoW tests build accounts with `Account(...)` + `deposit(...)` instead of `Account.open` | **Justified.** The rollback test needs the opening transactions to append to the ledger, and `deposit` returns one directly, with no tuple to unpack. The arrangement still goes through the domain API. |
| 4 | Concurrency test accounts start at 0.00 (not 100.00) | **Justified.** The plan fixed no starting balance. Starting empty keeps the arrangement to one `add` per account. See N2 for the `usd("0")` literal. |
| 5 | Extra `self._staging is not None` in `__aexit__` | **Justified.** Needed for mypy narrowing, commented, and no behaviour change (see N6). |
| 6 | Guide 08 §7: `transaction_scope` takes a `session`; `stream_transactions` takes the ledger and calls `list_by_account` | **Justified.** The old examples called methods (`repo.begin()`, `ledger.history()`) that the real Protocols don't have, so leaving them would contradict the code. The plan allowed "keep or trim". See N5. |
| 7 | `TypeError` tests match a message prefix, not the full message | **Partly justified.** It is acceptable for developer-facing messages, but weaker than the plan's "full message" note. See N1 (optional). |
| 8 | Guide 07 §1 tree shows two of the four in-memory test files and drops the illustrative `test_bank.py` | **Justified.** It is illustrative, and `test_bank.py` doesn't exist yet. |
| 9 | Guide 07 §4 `bank` fixture gained a `new_uow: UnitOfWorkFactory` parameter | **Justified.** It matches Q1 and the "Notes for later CRs" for CR 05. |

All nine plan steps are done. The two Key design decisions rows are in `architecture.md`. CR 03
follow-ups 1, 4 and 5 are delivered as planned, and follow-up 2 is deferred (Q13) as planned.

## Verdict

**ready**

None of the Nice-to-know items blocks the commit. N1, N2 and N5 take a few minutes each if the
owner wants them before committing. N4 is best picked up in CR 05 (duplicate add in one block)
or CR 16 (update keeps list order).
