# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 against
> `request.md`, `architecture.md`, `CLAUDE.md`, python-guide pages 06 to 08, the current code
> (CRs 01 to 07) and the later CRs 09 to 15 that use statements and reports. CR 16 is dropped.

## How this was checked

The planned code was built as a throwaway prototype in the session scratchpad, outside the
repository: a copy of `src/` and `tests/` with the plan's `is_credit`, `statement.py`,
`report.py`, `Bank.statement`, `Bank.balances_report` and `_as_utc` written as the plan shows
them, and about 30 prototype tests that follow the test plan (the `ledger` fixture, a
`stepping_clock` closure, `dated_bank`, `counting_bank` with `opened_units`). It ran with the
project's `.venv` (Python 3.14, mypy 2.4.1, strict).

| Claim | Result |
| --- | --- |
| Planned code passes `mypy` strict | **Yes**, `src` and `tests`, also with `--no-incremental`. `sum(..., start=Money(...))` is typed `Money`. |
| Planned code passes `ruff check` / `ruff format --check` | **Yes after `ruff format`**. As written, the `totals` dict comprehension is 103 characters (E501), and the period query in `statement()` fits on one line, so the formatter rewrites both. Cosmetic only. |
| Flagged spot 1: `tuple(await ... for ...)` | **Confirmed.** mypy: `Argument 1 to "tuple" has incompatible type "AsyncGenerator[int, None]"`. Runtime: `TypeError: 'async_generator' object is not iterable`. The list comprehension is right. |
| Flagged spot 2: `parts = []` needs an annotation | **Not quite.** mypy infers `list[str]` from the `append` calls later in the same function. It only asks for an annotation when nothing is ever appended. See N1. |
| Opening balance and period are half-open, with no overlap | **Yes.** `[d0, d2)` + `[d2, d4)` gives exactly the full-history entries. `first.closing == second.opening`, `second.closing == whole.closing`. `start == end` gives an empty statement with opening == closing. Bounds in UTC+2 are stored as the same instants with `tzinfo is UTC`. |
| The invariant test can fail | **Yes, but only for some bugs.** It fails when the totals and `signed_amount` disagree (mutation B). It does **not** fail when a type is consistently misclassified (mutation F), because `signed_amount` now uses `is_credit` too. See S1. If `closing_balance` were `opening + in − out` it could never fail (mutation B+G). |
| Mutation checks A to E work | **Yes, all five**, each caught by exactly the test the plan names. This depends on two setup details the plan doesn't state yet (S4). Results below. |

Mutation results (prototype suite, bytecode caching off, see S6):

| Mutation | Caught by |
| --- | --- |
| A: `earlier` query before the period query | `test_statement_with_invalid_bounds_raises` (naive `start` and `date` cases: the message names `end`) |
| B: `total_in` sums every transaction | both `test_statement_closing_equals_opening_plus_in_minus_out`, the totals test, the exact-text test, the Bank transfer test |
| C: drop `_as_utc` | `test_statement_stores_bounds_in_utc` (the `Statement` `ValueError`) |
| D: report through `list_clients()` / `list_accounts()` | `test_balances_report_reads_in_one_unit_of_work` |
| E: `end=start + timedelta(microseconds=1)` | `test_statement_opening_balance_sums_entries_before_start` |
| F (extra): `is_credit` misses `TRANSFER_IN` | totals test, closing-value tests, `signed_amount` test. **Neither invariant test fails.** |
| G (extra): `closing_balance = opening + total_in - total_out` | nothing (same behaviour, as expected) |
| B+G (extra) | value tests only. **Neither invariant test fails**, which shows why the plan rejects G. |

The rest of the plan holds. Every acceptance criterion is mapped to tests. The layering is
right (sync read models, async `Bank` methods, no repository or API change). The ledger
contract, the CR 05 one-block rule and the CR 06 no-lock rule are reused correctly. The
consistency argument (no `await` inside the in-memory repositories ever suspends, so a block runs
without interleaving) is correct and honestly limited to memory.

## Must fix

None.

## Should fix

### S1. Reasoning says the invariant test catches a wrong credit/debit classification; it doesn't

**Where:** Reasoning, "Two independent calculations make the invariant test meaningful" ("it
fails if a type is classified wrongly (mutation B)"), and the comment in the `closing_balance`
snippet ("so the invariant test can catch a wrong credit/debit split").

**What is wrong:** Q6 makes `signed_amount` use `is_credit`. Both sides of
`opening + total_in − total_out == closing_balance` then depend on the **same** classification.
If `TRANSFER_IN` is wrongly treated as a debit, both sides change in step and the test passes
(mutation F: both invariant tests stayed green). Mutation B is a different bug: the totals'
filter disagrees with `signed_amount`. The invariant test catches that kind of bug only.

**Standard:** 07 §8 (what to test): a test's stated purpose should match what it can actually
catch.

**Fix (wording):**

```markdown
This way it fails if the totals and `signed_amount` disagree, for example a wrong filter in
`total_in` (mutation B). It cannot catch a type that is classified wrongly everywhere, because
both sides use `is_credit`. Three tests catch that instead: the parametrized `is_credit` test,
the exact totals in `test_statement_totals_split_credits_and_debits`, and
`closing_balance == account.balance` in the Bank tests, where `Account` computes the balance on
its own.
```

Also make sure the Bank test with transfers asserts `closing_balance == account.balance`, not
only the invariant (in the prototype, that assertion caught F).

**Why:** a test has two independent sides only if the two sides share no logic. Sharing
`is_credit` is the right design (one source of truth). It just changes what the invariant test
proves, and a study project should state that precisely.

### S2. A wrong-currency opening balance should be a `ValueError`, not `CurrencyMismatchError`

**Where:** Q14, the `Statement` docstring (`CurrencyMismatchError: If opening_balance is not in
the account's currency`), step 3, and the test
`test_statement_with_opening_balance_in_other_currency_raises_currency_mismatch`.

**What is wrong:** only `Bank.statement` builds a `Statement`, and it computes the opening
balance itself. A wrong currency there is a bug in our code, not bad user input. The project's
rule (06 §7, and `Account._check_operation`: "A bug in the caller, not bad user input, so a
ValueError rather than a domain error") is `ValueError` for programming errors. Q14 already
follows it for a transaction of another account. `architecture.md` maps `currency_mismatch` to
**422**, so in CR 10 this bug would reach the client as "your input was invalid" instead of a
500.

**Fix:**

```python
if self.opening_balance.currency is not self.account.currency:
    raise ValueError(
        f"Statement opening_balance must be in {self.account.currency}, "
        f"got {self.opening_balance.currency}"
    )
```

Rename the test to `..._raises_value_error` and drop `CurrencyMismatchError` from the imports.

**Why:** the exception type is how the API layer decides between "the client got it wrong" and
"we got it wrong". Domain errors are for the first, built-ins for the second.

### S3. CR 10 note: the API must validate the bounds, because `Bank` raises built-in errors for them

**Where:** "Notes for later CRs", CR 10 bullet.

**What is wrong:** `Bank.statement` reports a naive bound, a `date`, or `start > end` with
`ValueError` / `TypeError` (the CR 04 ledger contract). That is fine for a service API. But in
CR 10 these values come from the query string (`?from=&to=`), where they are user input, and
CR 10's acceptance criteria require every CR 06 to 08 error to return its documented status. If
the schema lets them through, they become 500s.

**Fix (add to the CR 10 bullet):**

```markdown
The bounds' `TypeError` / `ValueError` are programming errors at the `Bank` level, so the query
schema must reject naive datetimes (Pydantic `AwareDatetime`) and `from > to` (a model
validator) with 422 before `Bank` is called. CR 08's only domain error is
`AccountNotFoundError` (404).
```

**Why:** it keeps the rule "validate at the edge, trust inside" visible. Otherwise CR 10's
architect has to find out again why `start > end` is not a `BankingError`.

### S4. Pin the test setups that make mutations D and E meaningful

**Where:** step 6, step 9, the test-writing notes ("counting_bank").

**What is wrong:** the prototype caught D and E only because of two details the plan doesn't
state:

- **E** fails only if `start` is **exactly** an entry's timestamp. With `start` between two
  entries, adding one microsecond changes nothing and the test passes under the mutation.
- **D** fails only if the data is set up through `bank` / `dated_bank` (same `storage`), only the
  call under test goes through `counting_bank`, and at least one client exists. With an empty
  bank, `list_clients()` alone opens exactly one unit of work.

**Fix (add to the test plan):**

```markdown
`test_statement_opening_balance_sums_entries_before_start` uses `start=day 1`, the exact
timestamp of the 50.00 deposit, and expects opening 100.00. The "one unit of work" tests arrange
through `bank` / `dated_bank` over the same `storage` and only act through `counting_bank`. The
report test has at least two clients, one of them with an account.
```

**Why:** a mutation check proves that a test can fail. If the fixture can't trigger the bug,
the test proves nothing, and the check only looks done.

### S5. The stated check order (unknown account before bad bounds) has no test

**Where:** `Bank.statement` docstring, "Check order for `statement`", test plan.

**What is wrong:** the plan states an order and says it is consistent with CR 06, but no test
pins it. Moving the account lookup after the ledger queries would keep every planned test green.

**Fix:** add one case.

```python
async def test_statement_of_unknown_account_with_naive_bound_raises_account_not_found(
    bank: Bank,
) -> None:
    with pytest.raises(AccountNotFoundError):
        await bank.statement(uuid4(), start=datetime(2026, 1, 1))  # naive on purpose
```

**Why:** a documented order with no test is a comment, not a contract. CR 10 depends on it
mapping to 404 rather than 422.

### S6. Step 11: disable bytecode caching while mutating

**Where:** step 11 ("on a scratch copy; revert each").

**What is wrong:** in the prototype, mutation A (lines reordered, so the file size is the same)
followed within the same second by a run for mutation B gave **false failures**. Python reused
A's stale `.pyc`, because the cache check compares the source's mtime in whole seconds plus its
size. The same effect can give a **false pass** when a mutated file is restored, or mutated
again, too quickly.

**Fix:** run the mutation tests with `PYTHONDONTWRITEBYTECODE=1`, or delete `__pycache__` before
each run.

**Why:** mutation evidence goes into the scribe's notes as proof. It has to come from the code
that was actually changed. See [PEP 552](https://peps.python.org/pep-0552/) for how `.pyc` files
are invalidated.

## Nice to know

### N1. mypy infers `parts = []` from the later `append`

The Design text ("`parts: list[str] = []` needs the annotation for mypy strict") and the Risks
bullet overstate it. mypy gives an empty literal a *partial type* and completes it from the
first `append` in the same scope. It reports `var-annotated` only when nothing ever completes
it (verified: an unannotated `parts` that is appended to passes `--strict`, one that is never
appended to fails). Keep the annotation: it documents intent and keeps working if someone
replaces the `append` calls. Just say "clearer with" rather than "needs".

### N2. The async generator trap is real, and both tools catch it

Verified: `tuple(await get(n) for n in range(3))` gives mypy `arg-type` ("AsyncGenerator ...
expected Iterable") and a runtime `TypeError`. Worth showing in 08 §2 exactly as the plan
proposes. The async spelling that does work is `[x async for x in agen]`
([PEP 530](https://peps.python.org/pep-0530/)), which is useful when the source is itself an
async iterator.

### N3. "Value equality" doesn't quite apply to `Statement` and `ClientBalances`

The Reasoning says `frozen=True` gives "immutability, value equality and a hash". The generated
`__eq__` compares fields, but `Account` and `Client` are entities with identity equality, and
every read returns a new copy. So two `bank.statement(same_id)` calls give **unequal**
statements (verified), and the hash includes the `Account`'s identity. That is harmless, since
nothing compares statements, but the sentence teaches the wrong thing for these two classes.
Either say so ("equality is only useful for `Money` and `Transaction`; a statement holds an
entity") or pass `eq=False` to say it in code. Java's `record` has the same trap when a
component is a class without `equals`.

### N4. The generated `repr` of a `Statement` is large and holds personal data

It prints the account and every transaction, client names included. That is consistent with
`Transaction`'s own repr, so no change is needed now. But a statement over a long period in a
log line is large, and CR 15 (anonymising) will have to consider reprs as well as `str()`. One
line in the CR 15 note would cover it.

### N5. "Oldest first" is really the repository's contract

Through `Bank`, entries are always appended in time order, so no `Bank` test can show that
sorting happens. The sorting (and its stability for equal timestamps) is tested in CR 04's
repository tests. The plan is right not to re-check it in `Statement` (Q14). Mentioning this in
the test plan avoids someone writing a test that can't fail.

### N6. Showing `itertools.groupby` without using it

The learning goal names `groupby`, and the plan rightly prefers `defaultdict(Decimal)`. A
three-line counter-example in the 06 §9 addition would teach the trap concretely:

```python
accounts = sorted(accounts, key=attrgetter("currency"))  # without this, USD can appear twice
for currency, group in groupby(accounts, key=attrgetter("currency")):
    ...
```

### N7. Small doc points

- `CLAUDE.md`'s Async conventions list the sync classes as "`Money`, `Client`, `Account`,
  `Transaction` and exceptions". `architecture.md` gets `Statement` / `BalancesReport`, so the
  owner may want the same two names in `CLAUDE.md`. That file is the owner's to change, so it is
  only flagged here.
- The plan's examples use the same sample UUID for an account (statement header) and a client
  (report). Cosmetic, but a reader may think they are linked. Use different sample IDs in the
  docs.

## Verdict

**approved with changes**: no Must-fix items. S1 to S6 are wording or test-plan additions plus
one exception type (S2). None changes the design, so one revision round should be enough.
