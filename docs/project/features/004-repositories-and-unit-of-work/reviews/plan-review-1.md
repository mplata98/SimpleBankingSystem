# Plan review

> Reviewer: python-reviewer (plan mode), round 1. Inputs: `request.md`, `plan.md` (revision 1),
> `architecture.md`, `CLAUDE.md`, guide pages 06 / 07 / 08 / 09, the current code (CR 01 to 03),
> and the later CRs that build on this one (05, 06, 07, 08, 14, 15, 16).

## How the plan was checked

The risky claims were tested in a **throwaway prototype** in the session scratchpad, outside the
repository: a copy of `src/` and `tests/` plus the plan's new modules (Protocols, `InMemoryStorage`,
`InMemoryUnitOfWork`, three ChainMap repositories), `tests/helpers.py`, `tests/conftest.py`, and
`tests/in_memory/test_unit_of_work.py`. It used this repo's `pyproject.toml` unchanged and the
project's `.venv` (Python 3.14, pytest 9.2, pytest-asyncio 1.5, mypy 2.4.1, ruff 0.17.7).
The baseline in the repo is **199 passing tests**, as the plan says.

| Plan claim | Result |
| --- | --- |
| `ChainMap(staged, committed)`: reads try staged first, writes go to staged only | **Confirmed.** |
| ChainMap iteration gives "the order they were added" (committed keys first, then newly staged; an updated key keeps its place and shows the staged value) | **Confirmed**: `[c1 renamed, c2, c3]` inside the block and after commit. |
| `deepcopy` of `Account` / `Client` keeps `id` (`Final`) and `__slots__`, without calling `__init__` | **Confirmed** (`dup.id == acc.id`, no `__dict__`, `dup is not acc`). |
| Any exception discards the staged changes; `__aexit__` returning `None` lets it propagate | **Confirmed** for a test-local exception, for `raise asyncio.CancelledError`, for a **real** `task.cancel()` of a task blocked inside the block, and for `asyncio.timeout(0)` (becomes `TimeoutError`, nothing applied). |
| A naive bound on an *empty* ledger is accepted silently without a guard | **Confirmed**, so the Q6 guard is justified. |
| `asyncio.gather(..., return_exceptions=True)` concurrency test with `sleep(0)` interleaving | **Confirmed**: only the successful UoW's write is committed. |
| `from helpers import usd` works with pytest's default (prepend) import mode | **Confirmed** for the full run, a single nested file (`tests/in_memory/...`), a node ID, and running from inside `tests/in_memory/`. It **fails** with `--import-mode=importlib` (not configured), so the Risk note's fallback is the right one. |
| mypy resolves `helpers` from `files = ["src", "tests", "scripts"]` | **Confirmed** (strict, clean). |
| ruff treats `helpers` as first-party (same import block as `banking`) | **Confirmed** (`I` rules clean). |
| Protocol bodies `...` are excluded from coverage | **Confirmed**: `repositories.py` and `unit_of_work.py` are 100% covered (hidden by `skip_covered`). |
| mypy strict fails if an `InMemory*Repository` does not satisfy its Protocol (via the `new_uow` fixture typed `UnitOfWorkFactory`) | **Only on a cold cache.** In incremental mode (the local default) mypy missed the drift and later reported stale errors. See S1. |
| The AC rollback test is written as `raise SimulatedCrashError` inside the block, under `pytest.raises` | **Fails `ruff check`** (`PT012`). See M1. |

No secrets or private information were found in `request.md`, `plan.md`, `notes.md` or the
backlog `README.md`.

---

## Must fix

### M1. The AC rollback test, as described, fails `ruff check` (PT012)

- **Where:** plan.md, "Tests per file", `test_unit_of_work.py`: the AC test ("then `raise
  SimulatedCrashError` ... under `pytest.raises(SimulatedCrashError)`"),
  `test_cancellation_inside_block_discards_staged_changes`, and
  `test_unit_of_work_can_be_reused_after_rollback`. The test-writing notes also don't say
  how error tests that need an open block should be shaped.
- **What is wrong:** this repo enables ruff's `PT` rules. `PT012` ("`pytest.raises()` block should
  contain a single simple statement") flags any `with pytest.raises(...)` whose body is an
  `async with` holding several statements. In the prototype the plan's shape raised `PT012` three
  times (rollback, cancellation, timeout). A failing lint is a failing check (CLAUDE.md, Commands).
- **Standard:** 07 §5 (testing errors with `pytest.raises`), CLAUDE.md "run ruff check before
  declaring a change done".
- **Fix:** add a test-writing note with the two shapes that pass (both verified with ruff, mypy and
  pytest):

  ```python
  # A single call that raises: open the block outside, keep pytest.raises to one statement.
  async with new_uow() as uow:
      with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
          await uow.clients.get(unknown_id)

  # The block itself is the subject (rollback, cancellation, reuse): name it as a local coroutine.
  async def transfer_then_crash() -> None:
      async with new_uow() as uow:
          ...                                  # load both, withdraw/deposit, 2x update, 2x append
          raise SimulatedCrashError

  with pytest.raises(SimulatedCrashError):
      await transfer_then_crash()
  ```

  A narrow `# noqa: PT012` with a reason ("only the last line can raise SimulatedCrashError") also
  passes. Prefer the local coroutine: it needs no suppression and matches the concurrency test,
  which already uses local coroutines as arrangement.
- **Why:** `PT012` exists because, with several statements inside `pytest.raises`, a test can pass
  even though the exception came from the wrong line. With a test-local exception the risk is
  small, but the lint still blocks CI, and the plan should give the developer a shape that
  passes. See the [ruff PT012 docs](https://docs.astral.sh/ruff/rules/pytest-raises-with-multiple-statements/).

---

## Should fix

### S1. Protocol conformance is checked in only one place, and mypy's incremental cache misses it there

- **Where:** plan.md, Test plan row 1 ("the `new_uow` fixture is typed `UnitOfWorkFactory`, so
  mypy ... fails if ... any `InMemory*Repository` doesn't satisfy its Protocol"), and the
  `InMemoryUnitOfWork` properties that return `InMemoryClientRepository` etc.
- **What is wrong:** the only place where an `InMemory*Repository` meets its Protocol is the
  `lambda` in `tests/conftest.py`, two levels away (UoW Protocol → property type → repository
  Protocol). In the prototype (mypy 2.4.1, strict, this repo's config):
  1. Warm cache, clean code: `Success`.
  2. Rename `end` to `stop` in `InMemoryTransactionRepository.list_by_account`, run `mypy`:
     **`Success`** (false green). The same happened when `list_by_client` was made a plain `def`,
     and when a parameter was renamed.
  3. `mypy --no-incremental` or a cold cache: the error appears.
  4. Restore the code and run `mypy`: **still reports the 2 errors** (stale), until the cache is
     cleared.

  CI starts with a cold cache, so it would catch the drift. Locally, though, the developer can get
  a false green or chase ghost errors, which is exactly what the AC mapping relies on not
  happening.
- **Standard:** 06 §5 (Protocols checked statically), plan's own AC mapping.
- **Fix:** make the `InMemoryUnitOfWork` properties return the **Protocol** types. That puts the
  structural check in `in_memory/unit_of_work.py`, which imports both sides:

  ```python
  # in_memory/unit_of_work.py
  from banking.repositories import AccountRepository, ClientRepository, TransactionRepository

  @property
  def clients(self) -> ClientRepository:      # mypy checks InMemoryClientRepository here
      if self._clients is None:               # self._clients: InMemoryClientRepository | None
          raise RuntimeError("Use the repositories inside 'async with uow:'")
      return self._clients
  ```

  Verified: with this change, incremental mypy reported the drift at once
  (`Incompatible return value type (got "InMemoryTransactionRepository", expected
  "TransactionRepository")`, pointing at the implementation module) and cleared it after the fix.
  Keep the `new_uow` fixture typed `UnitOfWorkFactory` (it still checks the UoW itself). Update
  the Design bullet about covariant property types: it stays true as a teaching point, but the
  plan should say why the narrower return type is *not* used here. Nothing needs the concrete type:
  the repr tests can build an `InMemoryClientRepository(committed={}, staged={})` directly.
- **Why:** a static check is only useful if it is reliable where the developer runs it. Putting
  the check next to the implementation also gives a better error location. In Java, `implements`
  puts the check on the class; with a Protocol you choose the place, so choose one that the
  checker tracks well.

### S2. Q1 changes how CR 05's acceptance criterion is met: record it as a decision and flag it to the owner

- **Where:** plan.md Q1, "Changes by file" (`architecture.md` row), "Notes for later CRs: CR 05".
- **What is wrong:** CR 05's AC reads "`Bank` receives its repositories, unit of work and clock
  through `__init__`". The plan's design (correct, in my view) has `Bank` receive **one UoW
  factory and a clock**, and reach the repositories through the UoW. The plan says CR 05's plan
  "should read its AC as ...". That reinterprets an owner-written CR from inside another feature.
  The plan also says "No architecture change", but the `architecture.md` "Key decisions" table
  only gets a row for "Copies + per-UoW staging area", not for this.
- **Standard:** reviewer checklist "Any architecture change is explicit and justified". CLAUDE.md:
  CRs are never rewritten, so the decision has to be recorded somewhere else.
- **Fix:** (a) add a Key decisions row in `architecture.md`, for example:
  `| UoW factory; repositories reached through the UoW | One staging area per operation (concurrency-safe); every write goes through a UoW; maps onto a DB session (CR 16). |`.
  (b) Under "Open questions", say plainly that **approving this plan settles how CR 05's first AC
  is met**, so the owner approves it knowingly. (c) Guide 09 §5 / §7 and 07 §4 still say
  `Bank(...)  # repositories, unit of work and clock (CR 05)`. Either correct the comment now
  (`# unit-of-work factory and clock (CR 05)`), or say explicitly that CR 05 does it (CR 03
  follow-up 5).
- **Why:** the whole service layer (CR 05 to 15) inherits this constructor shape. It is the most
  consequential decision in the plan, so it should be visible in the architecture page, not only in
  a CR's plan.

### S3. The copy-on-write guarantee is only partly tested

- **Where:** plan.md, "Tests per file", `test_client_repository.py` / `test_account_repository.py`.
- **What is wrong:** the plan stores a `deepcopy` in `add` **and** `update`, and returns one from
  `get`. The tests cover client `add` (`..._after_add_changes_nothing`), `get` (client and
  account), and identity (`is not`). They do not cover `update` for either entity, or `add` for
  accounts. If the developer forgets `deepcopy` in `update`, mutating the object after
  `update()` and before the block exits would leak into storage, and no test would fail.
- **Standard:** 07 §8 ("every behaviour needs a test"), CLAUDE.md "every acceptance criterion needs
  a test" (the request's Notes ask that uncommitted changes can't leak).
- **Fix:** add `test_changing_a_client_after_update_changes_nothing` and
  `test_changing_an_account_after_add_changes_nothing` /
  `test_changing_an_account_after_update_changes_nothing`. For the account, deposit on the object
  after the call, exit the block, then re-read the balance in a fresh block. Map them in the
  "(Notes) Uncommitted changes can't leak" row.
- **Why:** each write path holds its own `deepcopy` call. A guarantee that rests on one line per
  method needs one test per method.

### S4. The ordering and date-range tests need distinct timestamps, but the notes say "fixed_clock for every domain operation"

- **Where:** plan.md, "Test-writing notes", last bullet, versus `test_list_by_account_returns_oldest_first`,
  `test_list_by_account_filters_by_half_open_range` and
  `test_bounds_in_other_time_zones_compare_as_instants`.
- **What is wrong:** with `fixed_clock` every transaction gets the same `FIXED_TIME`, so "appended
  newest first" and "exactly at `start` / exactly at `end`" can't be arranged. The developer would
  have to invent an approach.
- **Standard:** 07 §3 (obvious Arrange), §7 (no exact current time).
- **Fix:** say how. For example, the ledger tests build `Transaction(...)` directly with explicit
  timestamps, through a small file-local helper (an arrangement helper, no logic):

  ```python
  def deposit_at(account_id: UUID, timestamp: datetime) -> Transaction:
      """A 10.00 USD DEPOSIT on ``account_id`` at ``timestamp``."""
      return Transaction(account_id=account_id, client_id=CLIENT_ID, client_name="Ann Smith",
                         type=TransactionType.DEPOSIT, amount=usd("10.00"),
                         timestamp=timestamp, balance_after=usd("10.00"),
                         performed_by=SYSTEM_USER_ID)
  ```

  Use timestamps such as `FIXED_TIME + timedelta(hours=1)`. Keep the bullet "fixed clock for
  domain operations" for tests that go through `Account`.
- **Why:** the ledger doesn't check that `balance_after` adds up (that is `Account`'s job), so
  building entries directly is honest arrangement. It is also simpler than three clocks.

---

## Nice to know

### N1. `test_repositories_outside_block_raise_runtime_error` can't be both sync and "also after exit"

Checking a property *after exit* needs an `async with`, so a sync test can't do it. Split it:
`test_repositories_before_entering_raise_runtime_error` (sync, parametrized over the three names)
and `test_repositories_after_exit_raise_runtime_error` (async). Two names that each describe one
behaviour also read better in a failure report (07 §1).

### N2. Basename collisions are built into the mirroring rule

`src/banking/unit_of_work.py` and `src/banking/in_memory/unit_of_work.py` share a basename. The
rule "`src/banking/<name>.py` → `tests/test_<name>.py`" mirrors subfolders, so a later
`tests/test_unit_of_work.py` (or CR 16's `tests/sqlite/test_unit_of_work.py`) would clash with
`tests/in_memory/test_unit_of_work.py`. pytest raises "import file mismatch", and mypy reports
"Duplicate module named ...". The plan names the rule (unique basenames), but guide 07 §1 should
also give the tie-breaker: prefix with the subpackage, e.g. `test_in_memory_unit_of_work.py`. An
alternative is to name the files that way now, because CR 16 is expected to add a second backend.
The deeper reason is that, without `__init__.py`, both pytest's prepend mode and mypy treat each
test file as a top-level module named after its file.

### N3. Correct the CR 07 note: forcing a failure "during the second write" needs an injected fake

The plan says CR 07's AC "can reuse this CR's rollback test pattern". In this CR the test body
raises. In CR 07, the failure has to happen *inside* `Bank.transfer`. That works because `Bank`
takes a factory: the test passes a small hand-written fake, for example a UoW whose account
repository raises on the second `update`, through `Bank(new_uow=lambda: FailingUnitOfWork(storage))`.
That is a real test double, which is consistent with 07 §7 (prefer fakes to mocks), and is a nice
payoff of Q1. Mention it so CR 07's architect doesn't go looking for `monkeypatch`.

### N4. `frozen=True` on `InMemoryStorage` doesn't freeze the dicts

`@dataclass(frozen=True)` stops *rebinding* `storage.clients = {}`, but the dict inside is still
mutable (that is how `apply` works). It is Java's `private final Map<...> clients`: the reference
is final, the map is not. One comment line in the class saves a learner from assuming otherwise.
Also, the dataclass leaves a hand-written `__repr__` alone ("If the class already defines
`__repr__()`, this parameter is ignored", see the
[dataclasses docs](https://docs.python.org/3/library/dataclasses.html#dataclasses.dataclass)).
Writing `repr=False` makes that intent visible instead of implicit.

### N5. ChainMap teaching points worth putting in guide 08 §7 / 06

- Java has no stdlib equivalent. The closest is a hand-written "overlay map". `ChainMap.maps[0]`
  is the writable layer. `ChainMap.new_child()` is the same idea used for nested scopes (Python's
  own name lookup works this way: locals → globals → builtins).
- `del view[key]` deletes **only from the first map**, and raises `KeyError` if the key is only in
  a later one. So ChainMap couldn't express "delete a committed record" anyway, which fits Q8 (no
  deletes). CR 12's expiring idempotency keys will need a different approach, such as a tombstone
  or a delete list, so mention it in the CR 12 note.
- `len(view)` and iteration build the union of keys each time (O(n)). That is fine in memory, but
  it is why the `repr` counts are cheap only for small stores.

### N6. The "kept repository reference" risk has a cheap mitigation (optional)

Accepting it is reasonable. If you want it closed, each repository could take a
`check_active: Callable[[], None]` from the UoW and call it first in every method. That is one
line per method, and it turns a silent write into a discarded dict into a `RuntimeError`. Not
needed for CR 04. Note it as a CR 16 consideration, since a closed `AsyncSession` raises on use
too.

### N7. pytest's import mode

pytest's docs recommend `--import-mode=importlib` for new projects. The prototype shows that
`from helpers import ...` breaks under it unless `pythonpath = ["tests"]` is set. The plan's
fallback (`pythonpath = ["tests"]` plus `mypy_path = "tests"`) is therefore also the step to take
if the project ever switches modes. Worth one sentence in guide 07 §1, next to the unique-basename
rule. See [pytest import modes](https://docs.pytest.org/en/stable/explanation/pythonpath.html).

### N8. What the plan gets especially right (for the owner's learning)

- **UoW owns the repositories, one UoW per operation through a factory.** This is the
  "Cosmic Python" shape, and the only one of the listed alternatives that is safe under
  concurrent tasks without hidden `ContextVar` state.
- **`__aexit__ -> None`.** Returning a truthy value would swallow exceptions, as in
  `contextlib.suppress`. `None` also lets mypy reason about control flow after the `async with`.
- **A commit with no `await` in it** is atomic on one event loop, which is the asyncio version of
  "build first, assign last". The prototype's real-cancellation test shows the other half: a
  cancel can only land at an `await` *inside* the block, never during `apply`.
- **Half-open ranges with an awareness check on `utcoffset()`**, plus a guard for the empty-ledger
  case that would otherwise silently accept a naive bound (verified).

---

## Verdict

**approved with changes**

M1 must be reflected in the plan's test notes before implementation, or the AC test will fail
`ruff check`. S1 to S4 are small plan edits: a property return type, one decision row plus an
explicit owner flag, three extra tests, and one test-arrangement note. No second review round is
needed if the architect applies them as described. The orchestrator may confirm with a quick diff
of `plan.md`.
