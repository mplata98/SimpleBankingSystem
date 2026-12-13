# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 against `request.md`,
> `docs/project/architecture.md`, `CLAUDE.md`, python-guide pages 06 / 07 / 08, the current code
> on `feature/007-transfers` (stacked on CR 06, `0656c84`) and the later CRs in
> `docs/project/inbox/` (08 to 15). CR 16 (SQLite) has been dropped, and the plan rightly plans
> nothing for it.

## How the plan was checked

The risky claims were checked with a throwaway prototype in the session scratchpad: a copy of
`src/`, `tests/`, `scripts/` and `pyproject.toml`, with the plan's `exceptions.py`,
`transaction.py`, `account.py`, `bank.py` and `__init__.py` designs pasted in, and the plan's
fakes and the key tests written out. It was run with the project's `.venv` (Python 3.14, mypy
2.4.1 strict, pytest 9.2, ruff 0.17.7). Results:

| Claim in the plan | Result |
| --- | --- |
| Step 2: the `_record` / `_entry` split changes no behaviour | **Confirmed.** With the split (and the rest of the design) in place, all 337 existing tests pass; the only failure was the expected `__all__` set in `test_package.py` before step 1 updates it. |
| The design code passes `ruff check`, `ruff format --check` and `mypy` strict | **Confirmed.** `ruff format` expands the compact `_entry(...)` calls and the `Transaction(...)` call to one argument per line (the plan says so) and adds a second blank line before `MAX_TITLE_LENGTH`; after that: ruff clean, mypy `Success: no issues found in 28 source files` (with `--no-incremental`). `receiver._entry(...)`, `receiver._balance`, the `"Account"` forward reference and the three `Counting...` fakes behind `@property @override` all type-check. |
| Risk: `SIM117` does not fire on `async with asyncio.timeout(1):` around `with pytest.raises(...)` | **Confirmed.** No finding. |
| Step 9: the deadlock test **times out with request-order locks** and passes with sorted locks | **Confirmed, deterministically.** With `first, second = from_account_id, to_account_id`, the test failed with `TimeoutError` after 1.09 s in 5 of 5 runs; with `sorted(...)` it passes in milliseconds. The plan's first-waiter analysis matches CPython 3.14's `asyncio.Lock` (only 3.14 is installed, so 3.12 / 3.13 were not run by hand). |
| "The deadlock only appears with a yield point" | **Confirmed.** Request-order locks through the plain `bank` fixture pass the deadlock test: nothing suspends, so nothing can deadlock. |
| Step 9: without locks both concurrency tests fail | **Confirmed.** The deadlock test and both lost-update cases fail (wrong balances). |
| Mutation C (unit of work before the locks) | **Confirmed.** All three concurrency tests fail. |
| Mutations F / G (only the sender's / only the receiver's lock) | **Confirmed**, `receiver` / `sender` case respectively. The deadlock test **also** fails under both (opposite transfers then race on the unlocked account): worth recording. |
| Mutation H (no same-account check, sorted locks) | **Confirmed.** `test_transfer_to_same_account_raises_and_stores_nothing` fails with `TimeoutError` after 1 s instead of hanging. |
| Step 8, mutation A (split into two units of work): the shared `WriteCounter` catches it | **Confirmed.** `third-write` and `fourth-write` fail (the sender's half was committed); `first-write` and `second-write` pass. |
| "With a counter per unit of work ... the non-atomic version would pass" (Design, Alternatives) | **Not confirmed.** See Should fix 5: a per-unit-of-work counter also fails `third` / `fourth`, with `DID NOT RAISE SimulatedCrashError`. |
| Step 4, mutation I is caught by the full-receiver and `naive-clock` tests | **Confirmed**, when written as "assign `self._balance = sender_after` right after computing it". Written literally as the plan words it, it also breaks the happy path. See Should fix 4. |
| Step 7: "check each guard test fails with its line commented out" | **Not confirmed for the same-account guard.** See Should fix 1. |

With the planned code and the prototype tests, the suite passed (352 tests), coverage of the
banking package at 99 %. The four lines still uncovered in `account.py` (receiver type,
same-account and the two title branches) are exactly the ones the plan's domain tests cover.

## Must fix

None. Every acceptance criterion is addressed and mapped to tests. The layering is respected (rules in
the sync `Account.transfer_to`, locks and the unit of work in the async `Bank`, no API change).
The lock order and the single unit of work are what `architecture.md` already prescribes. No
secrets or private information: the test names "Ann Smith" / "Ben Jones" are the project's
existing placeholders.

## Should fix

### 1. Step 7: the Bank's same-account check can't be driven by a failing test before the locks exist

**Where:** Implementation steps 7 and 9; Test plan, `test_transfer_to_same_account_raises_and_stores_nothing`.

**What is wrong:** step 7 adds `if from_account_id == to_account_id: raise SameAccountTransferError`
to `Bank.transfer` and says "check each guard test fails with its line commented out". At step 7 the
transfer has no locks yet (they arrive in step 9). Without the Bank's check, `Bank` loads the account
twice, and `Account.transfer_to`'s own `receiver.id == self.id` check raises the same exception with
the same message. So the test passes whether or not the Bank line exists. I checked this in the
prototype: no Bank check and no locks gives `1 passed`. The Bank's check is only *needed* once
`sorted((a, a))` would take one lock twice, and only *proved* by mutation H in step 9.

**Standard:** 07-testing.md (test-first: each line is added because a test asked for it), and the
plan's own step header ("write the named tests, watch them fail, implement").

**Fix:** move the Bank's same-account check into step 9, where it becomes a real red-green step:

```markdown
7. **Bank errors and guards.** ... Add the three `_require_uuid` calls. (The same-account test
   already passes here through `Account.transfer_to`'s own check.)
9. ...
   - Replace with `first, second = sorted(...)`; both pass, but
     `test_transfer_to_same_account_raises_and_stores_nothing` now fails with `TimeoutError`
     (one lock taken twice). Add the same-account check before the locks; it passes.
```

Mutation H then becomes this red step itself, rather than an extra mutation afterwards.

**Why:** this shows the learning point from CR 06 ("`asyncio.Lock` is not reentrant") as a
failing test at the moment it starts to matter. A guard test that passes with its guard removed
proves nothing, even if a later step happens to make it meaningful.

### 2. `_entry` takes six positional parameters, two of them `Money`

**Where:** Design, `src/banking/account.py`, `_entry` signature, and its calls in `transfer_to`
and `_record`.

**What is wrong:** `_entry(self, transaction_type, money, balance_after, client, performed_by,
timestamp, *, ...)`. `money` and `balance_after` are both `Money`. Swap them in one of the three
call sites and mypy says nothing, but the ledger records the balance as the amount. `transfer_to`
calls it with eight arguments, and after `ruff format` that is a column of eight bare names where
a swap is easy to miss.

**Standard:** 06-pythonic-practices.md §3 (why `Transaction` is `kw_only=True`: "several of the
same type, positional arguments would be easy to swap silently") and §7 (the keyword-only
`InsufficientFundsError`). The plan itself lists "keyword-only same-typed arguments" under
06 §8.

**Fix:** make everything after `self` keyword-only. It is a new private helper, so this costs nothing:

```python
def _entry(
    self,
    *,
    transaction_type: TransactionType,
    money: Money,
    balance_after: Money,
    client: Client,
    performed_by: UUID,
    timestamp: datetime,
    transfer_id: UUID | None = None,
    title: str | None = None,
) -> Transaction:
```

```python
outgoing = self._entry(
    transaction_type=TransactionType.TRANSFER_OUT,
    money=money,
    balance_after=sender_after,
    client=client,
    performed_by=performed_by,
    timestamp=timestamp,
    transfer_id=transfer_id,
    title=checked_title,
)
```

`_record` keeps its existing signature (as the plan says) and calls `_entry` by keyword too.

**Why:** in Java you would reach for a builder. In Python, keyword-only parameters give the same
safety for free: the call names every value, so a swap stands out in review.

### 3. Q3 / "Notes for later CRs": CR 10's acceptance criterion is not quoted

**Where:** Open questions Q3; Notes for later CRs, CR 10 bullet ("Respond with the `TRANSFER_OUT` only").

**What is wrong:** CR 10 (`docs/project/inbox/10-api-money-and-statements.md`) says
`POST /transfers` "returns both transactions / the transfer ID (201)". The plan's Q3 decides that
`Bank.transfer` returns only the `TRANSFER_OUT`, and its CR 10 note says to respond with it only.
That fits CR 10's "the transfer ID" branch, because the `TRANSFER_OUT` carries `transfer_id`. But
it closes off the "both transactions" branch without saying so. CR 10's architect would have to
discover the tension alone. And the reason (the `TRANSFER_IN` reveals the receiver's balance and
name, CR 11) is exactly what the owner should weigh against CR 10's wording.

**Standard:** plan-mode check "Risks and open questions: realistic, with sensible defaults", and the
brief to check later CRs that use transfers.

**Fix:** add one sentence to Q3 and to the CR 10 note:

```markdown
CR 10's criterion reads "returns both transactions / the transfer ID (201)"; this default
satisfies the transfer-ID branch (the `TRANSFER_OUT` carries `transfer_id`). Returning both would
show the sender the receiver's balance and name, so CR 10 should pick the transfer-ID reading
(the owner may decide otherwise there).
```

**Why:** the plan's choice is sound. Recording the conflict now means CR 10 starts from a decision
instead of an ambiguity.

### 4. Mutation I is worded so that it also double-debits the sender

**Where:** Implementation step 4, "Mutation I".

**What is wrong:** "assign `self._balance = self._balance - money` right after the funds check" as
an *added* line makes the next line, `sender_after = self._balance - money`, subtract the money a
second time. In the prototype this also failed
`test_transfer_entries_share_transfer_id_timestamp_and_title` (and would fail every happy-path
test), not just the two tests the step predicts. The result is noise instead of a clean signal.

**Standard:** 07-testing.md (mutations should change one behaviour, so the failing tests point at it).

**Fix:**

```markdown
**Mutation I:** move `self._balance = sender_after` up to the line right after
`sender_after = ...` (before `receiver_after` is computed and the entries are built); expect
exactly the full-receiver test and the `naive-clock` case to fail. Revert.
```

Checked: with this wording exactly those two tests fail.

**Why:** a mutation is a small experiment. If it breaks more than the targeted behaviour, the run
can't tell you whether the targeted tests would have caught it on their own.

### 5. The reason for sharing the `WriteCounter` is inaccurate

**Where:** Design, the paragraph after `CountingUnitOfWork` ("With a counter per unit of work, a
`Bank` that split the transfer ... would pass"); Alternatives, "A per-unit-of-work write counter";
and the planned sentence for 07-testing.md §7.

**What is wrong:** take a per-unit-of-work counter against the split mutation (two units of work
of two writes each). `fail_at` = 3 and 4 are never reached, so the transfer *succeeds*, and
`pytest.raises(SimulatedCrashError)` fails with `DID NOT RAISE`. The prototype showed exactly
that: 2 failed. So the non-atomic version does not pass; it fails for an indirect reason. The
shared counter is still the better design, but for a different reason than the plan gives.

**Standard:** CLAUDE.md "Briefly explain why", and the guide must teach accurate reasons (07 §7 is
being extended with this).

**Fix (wording):**

```markdown
The counter is created by the test and shared by every unit of work the factory makes. Then
"the third write fails" means the third write of the whole operation, so against a split `Bank`
the test fails for the right reason: the sender's half is already committed (balance 90.00, a
second ledger entry). A counter per unit of work also fails there, but only by accident: write 3
is never reached, the transfer succeeds, and `pytest.raises` reports `DID NOT RAISE`, which
points at the fake, not at the missing atomicity.
```

Update the Alternatives row's "Cons" to match: "fails a split `Bank` only through `DID NOT
RAISE`, not by showing the half-stored transfer".

**Why:** a test that fails for the right reason gives a diagnosis, not just a red light.

## Nice to know

1. **Use the full message in the full-receiver test.** The plan matches only `"exceeds the maximum
   of 999999999999999.99"`, while its own test-writing notes say "`match=` always with
   `re.escape(...)` and the full message". The exact message (checked) is
   `Invalid amount 1000000000000000.99: exceeds the maximum of 999999999999999.99`.
   `pytest.raises(match=...)` uses `re.search`, so a fragment passes too. The full text also pins
   the computed sum, which proves the error came from `receiver._balance + money`.

2. **Why sorted locks work, in one picture.** With request order, step 9's trace is: T1 (A→B)
   holds A and B and pauses at its commit. T2 (B→A) queues on B, T3 (A→B) queues on A. T1 releases
   B, then A, and wakes the first waiter of each. T2 takes B and asks for A, but T3 is already
   promised A. T3 takes A and asks for B. That is a cycle. In Python 3.12+, `Lock.acquire` refuses
   a free lock while a woken waiter is still queued (fairness), which is why this is
   deterministic. With sorted order, both T2 and T3 queue on the *same* first lock, so no cycle can
   form. Java's `ReentrantLock(true)` (fair mode) behaves similarly. The difference: Java locks are
   reentrant, so the same-account case would not hang there, but it would still be a logic bug.

3. **Mutations F and G also fail the deadlock test.** Opposite transfers holding only one of the two
   locks race on the other account and lose updates (balances drift from 100 / 100). Record this
   with the step 9 results, so the notes don't suggest only the lost-update test catches it.

4. **The request-order deadlock was only reproduced on 3.14.** CI runs 3.12 to 3.14, but only the
   sorted version is committed, and it passes on any version. If the owner wants the guide's
   "deterministic" claim to hold for 3.12 too, run step 9's request-order variant once on 3.12. The
   `Lock` fairness check has been there since 3.12, so the result should be the same.

5. **The positional `from` / `to` IDs (Q2) are a reasonable exception.** Both are `UUID`, so a swap
   type-checks and moves money the wrong way. That is a worse failure than a wrong `performed_by`.
   The plan's arguments (the request's signature, the `src, dst` convention of `shutil.copy` /
   `os.rename`, CR 10's named JSON fields) are good ones. The keyword-only alternative
   `transfer(*, source=..., target=...)` would be the "explicit is better than implicit" choice if
   the owner wants it ([PEP 3102](https://peps.python.org/pep-3102/)).

6. **Receiver information exposed by errors (for CR 10 / 11).** CR 11 lets a customer transfer to
   *any* open account. With this plan, a closed receiver gives `AccountClosedError` (409) and a
   receiver in another currency gives `Currency mismatch: cannot combine EUR with USD`. Each reveals
   something about another customer's account: that it exists, that it is closed, its currency.
   Real banks usually accept this ("account closed" / "currency not supported"), and this CR doesn't
   need to change anything. But CR 11's plan should decide it explicitly, next to the plan's "an
   unknown receiver is a 404 that reveals nothing" note.

7. **`receiver._balance` inside `Account` is idiomatic.** mypy accepts it, and the enabled ruff rules
   have no `SLF` (private-member access) check. Both were checked. The plan's planned paragraph for
   06 §2 is accurate: a leading underscore is a convention for "internal to this class / module",
   and Python enforces nothing ([PEP 8, naming](https://peps.python.org/pep-0008/#descriptive-naming-styles)).
   Java's `private` is also class-scoped, so `other.balance` inside `Account` compiles there too.

8. **The check order in Q8 means an invalid title is reported after the account lookups.**
   `Bank.transfer` validates the title inside `transfer_to`, so a too-long title on an unknown
   account gives `AccountNotFoundError`. That is consistent with CR 06 ("unknown account before
   invalid money"), and CR 10's Pydantic `max_length` will catch it earlier for HTTP callers anyway.

## Verdict

**approved with changes**: apply Should fix 1 to 5 (step 7 / 9 reorder for the same-account check,
keyword-only `_entry`, quote CR 10's criterion in Q3, reword mutation I, correct the shared-counter
rationale). None of them changes the design, so a second review round can be a quick check of those
sections.
