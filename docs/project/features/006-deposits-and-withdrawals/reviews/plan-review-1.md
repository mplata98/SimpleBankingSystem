# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 against `request.md`,
> `docs/project/architecture.md`, `CLAUDE.md`, python-guide pages 06 / 07 / 08, the current code
> on `feature/006-deposits-and-withdrawals` (stacked on CR 05, `52eaa00`) and the later CRs in
> `docs/project/inbox/` (07 to 15). CR 16 (SQLite) has been dropped, and the plan rightly plans
> nothing for it.

## How the plan was checked

The risky claims were checked with a throwaway prototype in the session scratchpad: a copy of
`src/` and `tests/`, with the plan's `bank.py` design pasted in and the plan's test plan written
as a test file. It was run with the project's `.venv` (Python 3.14, mypy 2.4.1 strict, pytest 9.2,
pytest-asyncio 1.5, ruff). Results:

| Claim in the plan | Result |
| --- | --- |
| mypy strict accepts `Account.deposit` / `Account.withdraw` as a `_BalanceOperation` (Q8, Risks) | **Confirmed.** `mypy src tests`: no issues. The positional-only `/` lets `self` / `money` match any names, and `clock`'s default in `Account` is accepted. The Risk's fallback is not needed. |
| Plain `bank` fixture: the 10-withdrawal test passes **without** a lock (Q9, step 5 bullet 1) | **Confirmed.** With the lock removed, the plain-storage test still passes: nothing suspends. |
| `racing_bank` (`YieldingUnitOfWork`): both race tests fail without the lock, with the plan's numbers | **Confirmed.** Withdrawals: 10 succeed, balance 80.00 and **11 ledger entries** (200.00 paid out of 100.00). Deposits: 110.00 instead of 200.00. With the lock, both pass. |
| Mutation C (lock inside the unit of work) is caught | **Confirmed.** Both race tests fail. |
| `GatedUnitOfWork` + mutation D (one shared lock) | **Confirmed.** It passes with per-account locks. With one shared lock it fails after about 1 s with `TimeoutError` (shown inside the `TaskGroup`'s `ExceptionGroup`). `next(units)` in the lambda type-checks. |
| `asyncio.timeout(1)` as a hang guard (Q11) | **Confirmed.** It turns the mutation D hang into a failure. Passing tests take milliseconds (the whole prototype file runs in 0.04 s). |
| `gather(..., return_exceptions=True)` typing (Q10) | **Confirmed.** `reveal_type(results)` is `list[Transaction \| BaseException]`; `Counter(type(r) for r in results) == {Transaction: 5, InsufficientFundsError: 5}` type-checks with no ignores. |
| Above-maximum message `Invalid amount 1000000000000099.99: exceeds the maximum of 999999999999999.99` | **Confirmed** exactly, as was every other message in the error table. |
| `CrashingAccountUpdatesUnitOfWork` with `super().accounts` (property + `@override`) | **Confirmed.** It type-checks and catches mutation B's case (the ledger stays at 1 entry). |
| `operation: Callable[..., Awaitable[Transaction]]` with string IDs needs no `type: ignore` | **Confirmed.** |
| The design code passes `ruff check` and `ruff format --check` | **Not confirmed.** See Must fix 1 (SIM117) and Nice to know 1 (formatting). |

The whole prototype suite (CR 01 to 05 tests plus the CR 06 tests) passed: 333 tests.

## Must fix

### 1. The nested `async with` in `_change_balance` fails `ruff check` (SIM117)

**Where:** Design, `_change_balance` (plan lines 190-200). The same nesting appears in Implementation
step 5 (mutation C wording) and in the guide 08 §5 changes.

**What is wrong:** the project enables ruff's `SIM` rules, and `SIM117` flags two nested `with`
statements that could be one:

```
src/banking/bank.py:66:9: SIM117 Use a single `with` statement with multiple contexts instead of nested `with` statements
```

So the plan's design fails `ruff check .`, one of the four required checks (CLAUDE.md, Commands).
The developer would hit this at step 6 and have to improvise. That would be a silent change to the
exact line this CR is about.

**Fix:** use one parenthesised `async with` and explain the exit order in the comment. I checked it
in the prototype: ruff and mypy pass, all tests pass, and swapping the two managers (the new
mutation C) still makes both race tests fail.

```python
        # The lock encloses the whole unit of work, including its commit: context managers are
        # entered left to right and exited right to left, so the unit of work commits first and
        # only then is the lock released. Released any earlier, the next waiter could read the
        # balance before this change is committed, and one of the two updates would be lost.
        async with (
            self._lock_for(account_id),
            self._new_uow() as uow,
        ):
            account = await uow.accounts.get(account_id)  # a private copy
            ...
```

Update in the plan to match:

- **Step 5, mutation C:** "swap the two context managers (`self._new_uow() as uow` first, the lock
  second), so the commit happens after the release."
- **Step 1:** "without the lock" now means a plain `async with self._new_uow() as uow:`. Step 5 then
  turns it into the two-manager form.
- **Changes by file, 08 §5:** the DO example must match the real code (the plan's own rule), so it
  shows the combined form. Add one sentence: "one `async with` with two managers is the same as
  nesting them, the first one listed is the outer one" (Java: try-with-resources closes resources
  in reverse order too).
- **Reasoning, "Why the lock encloses the commit":** reword "with the lock outside the
  unit-of-work block" as "with the lock listed first".

*Why:* `ruff check .` must pass (CLAUDE.md). The parenthesised form (Python 3.10+, see the
[`with` statement](https://docs.python.org/3/reference/compound_stmts.html#the-with-statement))
is the idiomatic way to hold several resources. For this CR, the important point is that the
order of the managers *is* the lock-encloses-commit rule, so the comment has to say that.
Suppressing the rule with `# noqa: SIM117` would work too, but it would teach readers to silence
the linter where the idiomatic form says the same thing.

## Should fix

### 2. architecture.md: the "ID type guards" bullet does not mention `performed_by`

**Where:** Changes by file, `docs/project/architecture.md`.

**What is wrong:** Q5 adds a new guard, `_require_uuid(performed_by, "performed_by")`. The CR 05
details bullet "ID type guards" (architecture.md, around line 207) still says that `client_id` /
`account_id` are guarded and that everything else is checked by the domain. The plan's
architecture changes cover the Concurrency section and the "No locks yet" bullet, but not this
one, so the page would contradict the code. (Guide 06 §13: docs change together with the decision
they describe.)

**Fix:** add to the architecture.md row: "CR 05 details, ID type guards: `performed_by` is guarded
too (nothing downstream checks it, Q5); the guards run before the lock, so the registry is only
ever keyed by `UUID`s."

*Why:* the architecture page is where a later architect (CR 07 / CR 11) looks up which arguments
`Bank` checks itself. A missing guard rule there is how CR 07's `transfer` would end up without
one.

## Nice to know

### 1. `ruff format` puts `withdraw`'s signature on one line

The Design writes `async def withdraw(` over three lines. The one-line form fits in 100 columns,
so `ruff format` joins it into one line (checked in the prototype). This is harmless: the developer
runs `ruff format .` anyway. But snippets in the guide pages should be copied from the formatted
code, not from the plan.

### 2. The `YieldingUnitOfWork` cancellation risk is real, but the plan's order is the right one

Risks says a cancellation at `await asyncio.sleep(0)` "would skip the parent's cleanup". That is
true, but don't "fix" it with `try: await asyncio.sleep(0) finally: await super().__aexit__(...)`.
In that `finally`, `exc_type` is still `None`, so a cancelled operation would **commit**. As
written, cancellation discards the staged changes, which is what a real database does when a
connection is dropped. The unit of work object is thrown away afterwards anyway (one per
operation). This is a good example of why `finally` cleanup in `__aexit__` needs care: the cleanup
has to know *why* it is running.

### 3. `Iterator` probably isn't needed in the test imports

Changes by file lists `Iterator` among the new imports for `tests/test_bank.py`. In the prototype,
`units = iter([...])` was inferred correctly, so the import is only needed if the developer
annotates `units`. If it is imported and unused, ruff `F401` fails. Annotating
`units: Iterator[UnitOfWork] = iter([...])` is a reasonable teaching choice too: it shows that
`next()` drives the factory. Pick one.

### 4. Why `gated_bank` must serve *both* operations

The Q12 test sends the second-account deposit through the same `gated_bank`, not through `bank`.
That is essential: a second `Bank` has its own lock registry, so it would never wait, even under
mutation D, and the test would prove nothing. Worth one comment in the test, because it is exactly
the "two `Bank` objects don't share locks" risk turned around.

### 5. "Run in parallel" in architecture.md

The Concurrency section says operations on different accounts "run in parallel". With one event
loop they run *concurrently* (interleaved), not in parallel. While the plan edits that section,
use "concurrently". It is the distinction guide 08 §1 teaches (Java developers tend to read
"parallel" as "on several threads").

### 6. Note for CR 12 is more specific than CR 12's scope

Notes for later CRs says CR 12 should "check and store the key inside the same lock and unit of
work as the money operation". CR 12 puts idempotency in "a dependency/middleware for the three
endpoints" with its own store Protocol, so it lives outside `Bank`, and doing that would mean
`Bank` knows about HTTP idempotency keys. Rephrase the note as an open question for CR 12's
architect: "two concurrent requests with one key must perform the operation at most once: either a
per-key `asyncio.Lock` in the idempotency layer, or pass the key into `Bank` and check it inside
the account lock. Choose and justify." The current wording would pre-empt that decision.

### 7. Teaching point: what the lost update looks like in the ledger

Without the lock, the prototype ended at balance 80.00 with **11** ledger entries: ten 20.00
withdrawals from a 100.00 account. The balance never went negative, but the ledger no longer adds
up to the balance. This is a stronger illustration than "nine lost updates": the plan's
`Counter(t.type for t in ledger)` assertion catches it independently of the balance assertion. It
is worth one sentence in guide 08 §9, where the plan explains "a race test needs a place to race".

### 8. Things the plan gets right (for the record)

- The keyword-only `performed_by` is flagged for the owner instead of being slipped in, the
  request is not rewritten, and the reason given (two same-typed `UUID`s) is the right one.
- The plan spotted that a concurrency test over non-suspending storage can't fail, and requires
  watching it fail first (step 5 bullet 1). This is the most valuable testing lesson in the CR.
- `defaultdict(asyncio.Lock)` with the "no `await` between lookup and insert" argument is correct
  and idiomatic. Rejecting lock removal (Q4) and `WeakValueDictionary` is the right call.
- Every acceptance criterion maps to at least one test, and each concurrency test is paired with
  a mutation that proves it can fail.
- The notes for CR 07 (check `SameAccountTransferError` before taking locks, never call
  `self.deposit` inside a held lock) and CR 14 (`close_account` takes the lock) correctly
  anticipate where `asyncio.Lock` not being reentrant would cause a deadlock.
- No secrets or private information in the plan (only the placeholder name "Ann Smith").

## Verdict

**approved with changes**: fix Must fix 1 (SIM117: one parenthesised `async with`, with the
mutation C, step 1 and guide 08 §5 wording updated to match) and Should fix 2 (the
architecture.md guard bullet). A second review round isn't needed if only these change. Every
risky claim was confirmed by the prototype.
