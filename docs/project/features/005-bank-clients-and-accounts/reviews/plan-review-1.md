# Plan review

> Reviewer: python-reviewer (plan mode), round 1. Reviewed: `request.md`, `plan.md` (revision 1),
> against `CLAUDE.md`, `docs/project/architecture.md`, guide pages 06 to 09, the current code in
> `src/banking/` and `tests/`, CR 04's notes and follow-ups, and the later CRs that use `Bank`
> (`docs/project/inbox/06-*` to `15-*`). CR 16 (SQLite) is dropped, and the plan rightly plans
> nothing for it.

## How the plan was checked

- **Baseline on the branch:** `pytest --cov=banking` 277 passed, 100% coverage; `ruff check .`,
  `ruff format --check .` and `mypy` all clean.
- **Throwaway prototype** (in the session scratchpad, not in the repo), built on the project's
  `.venv` and installed `banking` package: the planned `Bank` exactly as in the plan's
  "Method bodies", the `bank` / `storage` / `new_uow` fixtures, `SimulatedCrashError`,
  `CrashingLedger`, `CrashingLedgerUnitOfWork`, and the tests for atomicity, the opening deposit's
  timestamp, the parametrized `getattr` string-ID guard, `rename_client` with
  `# type: ignore[arg-type]  # runtime guard`, and `__repr__`. Results:
  - `mypy --no-incremental` in strict mode: **no issues**. Confirmed: `return await ...` inside
    `async with self._new_uow() as uow:` needs no trailing `raise`, because the Protocol's
    `__aexit__` returns `None`. `getattr(bank, method)(...)` needs no `type: ignore`. The single
    `# type: ignore[arg-type]` is the right code and is not reported as unused.
  - `pytest`: 7 of 7 passed. The `bank`, `new_uow` and `storage` fixtures share one `storage` per
    test, as Q14 assumes.
  - `ruff format --check`: clean. `ruff check`: only an import-grouping note caused by my scratch
    module's name, which does not apply to the real `banking.bank`.
  - **Protocol drift:** renaming `start` to `begin` in `CrashingLedger.list_by_account` fails mypy
    at the fake's Protocol-typed `return`, as the plan says (CR 04 review S1 lesson holds).
  - **Mutation checks on the atomicity test:** see S1. One split order is caught, the other is not.
  - **Decorator order:** see N1.
- **Messages the tests will match**, taken from the real domain code: `"Invalid amount -0.01 USD:
  opening balance must not be negative"`, `"Currency mismatch: cannot combine EUR with USD"`,
  `"Invalid client name: must not be empty"`.
- **Secrets and private data:** none in `request.md`, `plan.md` or `notes.md`. Only placeholder
  names (`"Ann Smith"`), no paths, no addresses.

## Must fix

None.

## Should fix

### S1. The atomicity test only catches one of the two ways to split `open_account`

**Where:** plan.md, Q15; "Test details", `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work`;
Implementation step 4; Reasoning, "A fake to prove atomicity".

**What is wrong:** the plan says "`add(account)` was staged before `append` failed, so an empty
list proves both writes share one unit of work". That is true only if a buggy `Bank` writes the
account **first**. I prototyped both split mutations:

| Mutation of `open_account` | Planned test |
| --- | --- |
| A: block 1 `accounts.add`, block 2 `transactions.append` | **fails** (caught) |
| B: block 1 `transactions.append`, block 2 `accounts.add` | **passes** (not caught) |

In mutation B, the crashing ledger fails in the first block, so nothing commits and the second
block never runs. The account list is empty, as with a correct `Bank`. Yet B is not atomic: if the
account write failed, the ledger would keep an orphan `DEPOSIT` for an account that doesn't exist,
which breaks the invariant "balance == sum of the account's ledger entries". The acceptance
criterion "stores the opening `DEPOSIT` ... in the same unit of work" is therefore only half pinned.
The step 4 mutation check would not reveal this either, because it only tries order A.

**Standard:** [07 §8 What to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not)
and CLAUDE.md "every acceptance criterion needs a test". A test should fail for every
implementation that breaks the criterion, not just the most likely one.

**Fix:** add a symmetric test with a second small fake whose **account** write fails, and check that
no ledger entry was committed. I prototyped it: mypy strict is clean, it passes on the planned
`Bank`, passes on mutation A (already caught by the first test), and **fails on mutation B**.
Together, the two tests catch both orders.

```python
class CrashingAccounts:
    """An AccountRepository whose add() always fails."""

    async def add(self, account: Account) -> None:
        raise SimulatedCrashError

    async def get(self, account_id: UUID) -> Account:
        raise SimulatedCrashError

    async def update(self, account: Account) -> None:
        raise SimulatedCrashError

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return []


class CrashingAccountsUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account repository fails."""

    @property
    @override
    def accounts(self) -> AccountRepository:
        return CrashingAccounts()


async def test_open_account_stores_no_opening_deposit_when_account_write_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await bank.create_client("Ann Smith")
    crashing_bank = Bank(new_uow=lambda: CrashingAccountsUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(client.id, Currency.USD, usd("100.00"))

    assert repr(storage) == "InMemoryStorage(clients=1, accounts=0, transactions=0)"
```

The test cannot query the ledger by account ID, because `Bank` creates the ID and the call fails
before returning it. So it asserts on the committed store's public `repr` (counts only). That
needs a stated exception to the plan's rule "Never read `storage.clients[...]`": for an atomicity
proof, the committed store *is* the thing being observed. A `len(storage.transactions) == 0`
assertion would also do, if the plan prefers that and says why. In step 4, run the mutation check
in **both** orders and report both results. Reword Q15 and the Reasoning paragraph: "Two fakes,
one failing each write, so the test fails whichever write a non-atomic `Bank` does first."

**Why:** a test that injects one failure only proves atomicity for the writes **after** the
failure point. This matters past this CR: CR 07 ("force a failure during the second write") and
CR 13 (an audit entry in the same unit of work) reuse the technique. The plan's CR 07 note should
say "fail each write in turn", not just "the second `update`".

### S2. Guide 08 §9 would teach an `async def` fixture that awaits nothing

**Where:** plan.md, Changes by file, `docs/python-guide/08-async.md`: "§9: the fixture becomes
`async def bank(new_uow: UnitOfWorkFactory) -> Bank: return Bank(...)`".

**What is wrong:** [08 §8](../../../python-guide/08-async.md#8-designing-with-async-where-it-goes)
says: "**DON'T** mark a function `async` if it never awaits anything, unless it implements an
async interface". The planned fixture awaits nothing. It also differs from the real
`tests/conftest.py` fixture, which the plan rightly makes sync ("building a `Bank` awaits
nothing"). A learner who copies the guide gets the pattern the same page forbids.

**Fix:** show the real fixture in 08 §9 and move the "async fixtures work too" point to a
comment:

```python
@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:   # sync: building a Bank awaits nothing
    return Bank(new_uow=new_uow, clock=fixed_clock)
# A fixture may be `async def` (auto mode runs it) when its setup awaits, e.g. pre-creating clients.
```

**Why:** guide snippets that match the real files are the project's rule (step 10: "snippets
must match the real signatures"). An async fixture also makes pytest-asyncio set up event-loop
machinery for nothing.

### S3. The guide 07 pointer to the fake goes in the wrong section

**Where:** plan.md, Changes by file, `docs/python-guide/07-testing.md`: "§5: one sentence pointing
to `test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work` as an example of a
fake injected through the factory".

**What is wrong:** §5 is "Testing errors with `pytest.raises`". Test doubles are
[§7 Mocks and test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles), which
the plan itself cites under "Standards that apply". §7 also currently says "**DO** fake only things
that are slow, external or non-deterministic". A storage failure you cannot trigger with the real
in-memory classes is a fourth reason, so the rule should name it.

**Fix:** put the sentence in §7, with a DO line:

```markdown
**DO** use a small hand-written fake to force a failure the real code can't produce on demand
(a storage error halfway through an operation). Inject it the way production code is wired:
`Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage))` in
[`tests/test_bank.py`](../../tests/test_bank.py).
```

**Why:** readers look for fakes under "test doubles". Without the extra DO line, the new example
seems to contradict the rule just above it.

### S4. Match the full `InvalidAmountError` message

**Where:** plan.md, Test details, `test_open_account_with_invalid_initial_balance_raises_and_stores_nothing`.

**What is wrong:** the "negative" case matches `"opening balance must not be negative"`. The real
message is `"Invalid amount -0.01 USD: opening balance must not be negative"`. The plan's own
test-writing note says "with the full message where it is ours", and the mismatch case does use its
full message.

**Fix:** `(Currency.USD, usd("-0.01"), InvalidAmountError, "Invalid amount -0.01 USD: opening
balance must not be negative")`, still wrapped in `re.escape(...)`.

**Why:** `match=` uses `re.search`, so a fragment also passes if the message's other parts are
wrong. For example, a wrong amount in the message would go unnoticed. This was CR 04 code-review
follow-up 1, about the same habit.

## Nice to know

### N1. `@property` outermost, `@override` inside, is right. Drop the "swap if mypy objects" fallback

mypy accepts **both** orders, so it will never "object". But only one order works at runtime. With
`@property` outermost, `override` marks the function (`A.x.fget.__override__ is True`). With
`@override` outermost, it tries to set `__override__` on the `property` object, which has no
`__dict__`, and `typing.override` **silently** ignores the failure, so the marker is lost (checked
in the prototype). Tools that read `__override__` at runtime would then miss it. Replace the
fallback sentence with "keep `@property` outermost; the other order type-checks but loses the
runtime marker". See [PEP 698, "Limitations of setting `__override__`"](https://peps.python.org/pep-0698/).

### N2. Check order: currency and balance `TypeError`s come after the lookup

Q11 and the Reasoning say "the ID guard runs before any storage access, so a programming error fails
fast and the same way whether or not the ID exists". That holds for IDs only. A non-`Currency`
`currency` or a non-`Money` `initial_balance` is checked inside `Account.open`, **after**
`clients.get`. So `open_account(unknown_id, "USD", ...)` raises `ClientNotFoundError`, not
`TypeError`. Keeping it that way is fine: it avoids duplicating `Account.open`'s guards, as Q6
says. Just make the docstring say so precisely: "The client is looked up before the currency and
initial balance are checked", and make Q11's first sentence say "ID guards first".

### N3. Q2 uses an `eur()` helper that doesn't exist

Q2's example `open_account(client.id, Currency.EUR, eur("0.00"))` uses a helper that
`tests/helpers.py` doesn't have, and the test details later decide against adding one. Use
`usd("0.00")` with `Currency.USD`, or `Money(Decimal("0.00"), Currency.EUR)`, so the example
matches the code.

### N4. Two more notes for later CRs

- **CR 11:** "Creating a client (`POST /clients`) also creates its customer login". Either
  `create_client` grows username and initial-password parameters, or a new `Bank` method stages
  the `Client` and the `User` in one unit of work. Either way it extends this CR's one-block shape.
  Worth a line under "Notes for later CRs".
- **CR 13:** the `CLIENT_RENAMED` audit entry wants "old and new name". In `rename_client`, the old
  name is `client.name` just before `client.rename(...)`, in the same block, so no extra read is
  needed. Recording that now keeps CR 13's plan small.

### N5. `performed_by` style across the `Bank` API

CR 06's request writes `deposit(account_id, money, performed_by)` positionally, and guide 08 §9
follows it. Q3 plans a **keyword-only** `performed_by` for admin methods in CR 11. Both work, but
the `Bank` API will be more predictable if CR 06 decides one style for all methods. Keyword-only
matches `Account.deposit(..., *, performed_by=...)` and avoids swapping two `UUID`s positionally,
the same argument Q1 makes for `new_uow` / `clock`. Worth a line in the CR 06 note.

### N6. Teaching points the plan gets right (keep them)

- **`__aexit__ -> None` and mypy's "missing return".** Verified: with `-> None`, mypy knows the
  block can't swallow an exception, so `return` inside `async with` type-checks. If `__aexit__`
  returned `bool`, mypy would treat the block as possibly skipped. This mirrors `contextlib`'s
  rules ([mypy docs: context managers that suppress exceptions](https://mypy.readthedocs.io/en/stable/error_code_list.html#check-that-function-returns-a-value-return)).
- **Keyword-only arguments for two same-shaped callables** (`new_uow`, `clock`): the Python answer
  to a Java builder, as used by `Transaction(kw_only=True)` and `InsufficientFundsError`.
- **Validate before opening the unit of work** in `create_client`: nothing is staged that would
  need discarding, the same "build first, assign last" idea as `Account._record`.
- **A required parameter added later beats a default added now** (Q3): mypy then lists every call
  site. This is a good habit for any planned signature change.
- **Fakes over mocks, typed by the Protocol**: the drift check proves the claim.

## Coverage of the acceptance criteria

| Acceptance criterion | Covered by the plan |
| --- | --- |
| DI through `__init__` | Yes, as a UoW factory plus clock (owner callout, CR 04 decision); three tests plus mypy |
| `create_client` | Yes |
| `get_client` / `ClientNotFoundError` | Yes |
| `list_clients` | Yes |
| `rename_client`, old `client_name` kept | Yes |
| `open_account`, opening `DEPOSIT` in the same UoW | Yes, but see **S1**: only one split order is caught |
| Several accounts, same currency | Yes |
| `get_account`, `list_accounts` | Yes |

Architecture: respected. Sync domain, async `Bank`, repositories reached only through a unit of
work, no `fastapi` / `pydantic` import, nothing imports `bank` but `__init__` and tests. No
architecture change, and none is needed. Steps are small, ordered and test-first. Docs, the
`__init__.py` export and the `test_package.py` update are all included. API error mapping is out
of scope (CR 09), with the right note about `UUID` path parameters.

## Verdict

**approved with changes**

Apply S1 to S4 in a plan revision (S1 is the substantive one: add the second fake and test, and run
the mutation check in both orders). N1 to N5 are optional wording and notes for later CRs.
