# Notes for CR-003: Accounts and transactions

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-12 / 2026-12-12
- **Commit:** `feat: add accounts and transactions (CR-003)` (the hash is in `git log` for this file)

Added `Account` (one currency per account, read-only `balance` property, `deposit` / `withdraw`
that validate everything before mutating and return a `Transaction`, and an `Account.open`
alternative constructor for an opening balance) and `Transaction` (a frozen, slotted, keyword-only
dataclass with a UTC-only timestamp, a client-name snapshot and `performed_by`). Two new
exceptions (`InsufficientFundsError`, `AccountClosedError`) and a `Money` upper bound
(`MAX_AMOUNT`) keep balances exact, and the architecture doc and guide pages 04, 06 to 09 moved
from `Client`-holds-balance examples to `Account` / `Money`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/account.py` (new) | `AccountStatus` enum and `Account`: `__slots__`, `Final` `id` / `client_id` / `currency`, read-only `balance`, `deposit` / `withdraw` with runtime type guards, ownership check and fixed check order, `Account.open`, `__repr__` / `__str__`. |
| `src/banking/transaction.py` (new) | `Clock` alias, `utc_now`, `SYSTEM_USER_ID` (nil UUID), `TransactionType` (five members), frozen `Transaction` dataclass with `tzinfo is UTC` check and `signed_amount` (`copy_negate()`). |
| `src/banking/money.py` | `MAX_AMOUNT = Decimal("999999999999999.99")` checked in `__post_init__` with `copy_abs()`; class and `parse` docstrings list the bound. |
| `src/banking/exceptions.py` | `InsufficientFundsError(*, balance, requested)` with an operation-neutral message, `AccountClosedError(account_id)`; `InvalidAmountError` docstring mentions "above the maximum". |
| `src/banking/__init__.py` | Re-exports `Account`, `AccountStatus`, `Transaction`, `TransactionType`, `InsufficientFundsError`, `AccountClosedError`. |
| `tests/test_account.py` (new) | Account behaviour, guards, check order, `open`, balance-equals-sum-of-transactions invariant. |
| `tests/test_transaction.py` (new) | Transaction construction, immutability, UTC check (including zero-offset non-UTC zones), `signed_amount`. |
| `tests/test_money.py` | `MAX_AMOUNT` boundary tests. |
| `tests/test_exceptions.py` | Tests for the two new exceptions. |
| `tests/test_package.py` | New public names exported from `banking`. |
| `docs/project/architecture.md` | `Account` / `Transaction` design, exception tree ("above the maximum"). |
| `docs/python-guide/04-dev-tools.md` | mypy example uses the real `Account.deposit` signature (valid Python). |
| `docs/python-guide/06-pythonic-practices.md` | §2/§3/§4/§7/§9/§10/§13 examples moved to `Account` / `Transaction`; §13 rule on `Args:` / `Returns:` and listing `Raises` in full. |
| `docs/python-guide/07-testing.md` | Fixtures from `test_account.py`, injected `fixed_clock`, code lines under 100 characters. |
| `docs/python-guide/08-async.md` | §5 DON'T example reworded to a lost update across repository copies. |
| `docs/python-guide/09-fastapi.md` | §5/§7 use `Bank(...)` labelled CR 05; `InMemoryClientRepository` removed. |
| `docs/project/features/003-accounts-and-transactions/*` | CR (moved from the inbox), plan, three reviews and these notes. |
| `docs/project/features/README.md` | Backlog row for 003. |

## Decisions and deviations from the plan

Plan decisions (revision 2, pre-approved under the owner's standing instruction):

- **Clock per operation** (`clock: Clock = utc_now`), owned by `Bank` from CR 05 (Q1); the owning `Client` passed per operation for the name snapshot (Q2); `performed_by: UUID` with `SYSTEM_USER_ID = UUID(int=0)` as the system user (Q4).
- **`Account.open`** is the opening-balance path: > 0 gives an opening `DEPOSIT`, 0 gives none, negative raises `InvalidAmountError` (Q3). Withdrawing exactly the balance is allowed (Q7).
- **Upper bound in `Money`, not `Account`** (Q8): `MAX_AMOUNT` keeps any sum or difference within 18 digits, so Decimal's 28-digit default context never rounds silently. Closes CR 01 follow-up 2.
- **UTC check is `tzinfo is UTC`**, not a zero-offset check (plan review 1 S2): `Europe/London` or a zero-offset `GMT` zone would pass an offset check in winter only.
- **`InsufficientFundsError`** has an operation-neutral message (S1, so CR 07 transfers can reuse it) and keyword-only `balance` / `requested` (N4, both are `Money` and easy to swap). `signed_amount` uses `copy_negate()` (N1).
- Generated `repr` for `Transaction`, hand-written for `Account` (Q10); `Account` keeps identity equality (Q14); `Clock`, `utc_now`, `SYSTEM_USER_ID`, `MAX_AMOUNT` not re-exported (Q12).
- Branch stacked on `feature/002-client`, not `main` (owner's standing instruction); may need a rebase after earlier PRs merge.

Deviations during implementation and fixes:

1. The `account` test fixture used `Account(...)` plus `deposit` until step 8, then `Account.open` (step order: `open` exists only from step 8).
2. Extra parametrized wrong-type test cases beyond the plan's list.
3. No `Args:` sections in `deposit` / `withdraw` docstrings, matching `client.py` and `money.py`; guide 06 §13 now states when `Args:` / `Returns:` are needed and that `Raises` is listed in full per method. Reviewer accepted this coding-standard change.
4. Guide 08 §5 DON'T example changed to a lost update across repository copies, because `Account.withdraw` now re-checks the balance itself, so the old check-then-act example no longer showed a race. Fixes 1 added three lines of prose naming the bug (beyond N1).
5. Guide 07 §4 shows fixtures from `test_account.py`; there is no `tests/conftest.py` yet.
6. Guide 09 §5/§7 first kept `Bank(InMemoryClientRepository())`; in fixes 1 changed to `Bank(...)` labelled CR 05.
7. Only code lines in the guides were brought under 100 characters; some long prose and table lines remain.

## Review outcome

Plan review 1 (approved with changes), all resolved in plan revision 2:

- **S1** "cannot withdraw" message wrong for CR 07 transfers: neutral message `Insufficient funds: requested X, balance is Y`.
- **S2** zero-offset check accepts non-UTC zones in winter: changed to `tzinfo is UTC`, tests parametrized over `+01:00` and a zero-offset `GMT` zone.
- **S3** wrong reason given for the `Account` currency guard: reasoning corrected (clearer domain message; `Money` already raises `TypeError`).
- **S4** no test for `Account.open`'s client guard: `test_open_with_non_client_raises_type_error` and `test_open_with_plain_string_currency_raises_type_error` added.
- **S5** docs sweep missed guide 04, the `InvalidAmountError` docstring and the `architecture.md` exception tree: added to the plan and done.

Plan review 2: approved; N1 (full `Raises` in `withdraw`) and N2 (`ValueError` for a non-UTC clock in `open`) applied as docstrings during implementation.

Code review 1 (ready), resolved in fixes 1 without a second review (docs and docstrings only):

- **S1** `Money.parse` `Raises` missed `MAX_AMOUNT`: added.
- **S2** guide 07 §7 sentence ending in a dangling colon: joined.
- N1 to N4 (lost-update wording, invalid Python in guide 04, long code lines in guide 07, stale `InMemoryClientRepository` in guide 09) fixed; N5 to N7 left as teaching notes.

No Must-fix findings in any review.

## Tests

- 199 tests pass (108 before this feature, so 91 more, in `test_account.py`, `test_transaction.py`, `test_money.py`, `test_exceptions.py`, `test_package.py`).
- Coverage 100% total, including `account.py`, `transaction.py`, `money.py` and `exceptions.py` (statements and branches, per code review 1).
- `ruff check .`, `ruff format --check .` and `mypy` (strict, 13 source files) clean.
- Every acceptance criterion mapped to named tests (plan test plan, confirmed in code review 1).

## Lessons learned

- **Read-only property over a private attribute** for the balance: [06 §2](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property).
- **Frozen, slotted, `kw_only` dataclasses** as immutable records, and `kw_only` as Python's answer to the builder pattern; `Final` attributes on a slotted class: [06 §3](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **`@classmethod` alternative constructor** (`Account.open`) instead of a factory: [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class).
- **Custom exceptions with keyword-only arguments** and operation-neutral messages: [06 §7](../../../python-guide/06-pythonic-practices.md#7-exceptions).
- **Aware datetimes and `tzinfo is UTC`** instead of an offset check: [06 §10](../../../python-guide/06-pythonic-practices.md#10-common-traps).
- **Docstrings: when `Args:` / `Returns:` add value, and listing every `Raises`**: [06 §13](../../../python-guide/06-pythonic-practices.md#13-documentation).
- **Injecting a clock** (`Callable[[], datetime]`) instead of mocking time: [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles); fixtures [07 §4](../../../python-guide/07-testing.md#4-fixtures); parametrize [07 §6](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Lost update** as the race an `asyncio.Lock` prevents once each object checks its own invariant: [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **Validate everything before mutating** ("build first, assign last"), so a failed operation leaves state unchanged: not in the guide yet (see follow-ups).
- **Decimal context precision** (28 digits), why `MAX_AMOUNT` exists, and why `copy_abs()` / `copy_negate()` are exact while `abs()` / unary minus round to context: not in the guide yet (see follow-ups).
- **AI workflow:** the reviewer built a throwaway prototype in the scratchpad and disproved two plan claims (S2, S3) instead of trusting them; the orchestrator skipped a second code review because the fixes were docs-only; plan and commit approvals were pre-approved by a standing owner instruction while every agent step still ran: [Claude guide 05](../../../claude-guide/05-feature-workflow.md#the-flow).

## Follow-ups

1. **CR 04 / CR 07: make transfers atomic across two accounts** (plan N2). A transfer's two legs are separate mutations; either CR 04's repositories hand out copies that the Unit of Work discards on error, or CR 07 validates both legs before mutating either. CR 07 also needs the receiver's `Client` for the `TRANSFER_IN` name snapshot and ownership check.
2. **CR 16: add a rehydration path for `Account`** (plan N3), e.g. a private `_restore` classmethod or optional `id` keyword, without a public way to set the balance.
3. **CR 05: `Bank.open_account` passes `SYSTEM_USER_ID` as `performed_by`** (plan N5) until CR 11 supplies the admin's ID.
4. **CR 04 or CR 05: move the duplicated `usd()` test helper into `tests/conftest.py`** (currently in three test files).
5. **CR 05: update the guide's `Bank(...)` examples** in [09](../../../python-guide/09-fastapi.md) §5/§7 and [07](../../../python-guide/07-testing.md) §4 (labelled "CR 05") with the real constructor arguments.
6. **Guide update: add a section on "validate before mutate"** (all checks before any state change) to [06](../../../python-guide/06-pythonic-practices.md), using `Account.deposit` / `withdraw`.
7. **Guide update: add Decimal context precision** to [06 §10](../../../python-guide/06-pythonic-practices.md#10-common-traps): the 28-digit default, silent rounding of large sums, `MAX_AMOUNT`, and exact `copy_abs()` / `copy_negate()`.
8. **Guide tidy-up: wrap long prose and table lines** in the guide pages (only code lines were fixed here).
9. After CR 01 and CR 02 merge into `main`, **rebase `feature/003-accounts-and-transactions` onto `main`** before opening its PR.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner), 2026-12-12 19:06

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/003-accounts-and-transactions` created from `feature/002-client` at `3ea387f` (`feat: add client (CR-002)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/03-accounts-and-transactions.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
- **Decisions:** Owner's standing instruction "Run every cr staggered on the old branch. Bypass permissions": each CR is stacked on the previous feature branch, because CR 03 depends on CR 01 (`Money`) and CR 02 (`Client`), neither merged into `main` yet. Plan and commit approvals are pre-approved by that instruction; all agent steps (plan, plan review, implementation, code review, scribe) still run. The branch may need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-12 19:16

- **Outcome:** `plan.md` revision 1 written, status **Draft**; 14 open questions answered with defaults.
- **What happened:**
  - **`Account`** (new `src/banking/account.py`): plain class with `__slots__`; `id`, `client_id` and `currency` are `Final`; `status` (`AccountStatus.OPEN` / `CLOSED`) is a plain attribute until CR 14 adds `close()`; read-only `balance` property returning `Money`. `deposit()` / `withdraw()` take `(money, *, client, performed_by, clock=utc_now)` and return a `Transaction`; every check runs before any mutation, in a documented order (type guards, closed, currency, non-positive, insufficient funds). The account stores no history. Alternative constructor `Account.open(client, currency, initial_balance, *, performed_by, clock=utc_now)` returns `(account, Transaction | None)`: > 0 gives an opening `DEPOSIT`, 0 gives none, negative raises `InvalidAmountError`.
  - **`Transaction`** (new `src/banking/transaction.py`): frozen, slotted, `kw_only` dataclass with `TransactionType` (five members, two produced here), a client-name snapshot, `performed_by`, and a timestamp whose UTC offset must be exactly zero (`ValueError` otherwise, rejecting naive and non-UTC times). A `signed_amount` property (+ for credits, - for debits) lets the test prove balance == sum of transactions. The same module defines the `Clock` type alias (`Callable[[], datetime]`), `utc_now` and `SYSTEM_USER_ID = UUID(int=0)`.
  - **Runtime type guards** (`TypeError`) on `Account.__init__`, `open` and each operation; passing another client's `Client` raises `ValueError`.
  - **Exceptions:** `InsufficientFundsError(balance, requested)` and `AccountClosedError(account_id)` added to `exceptions.py`; both re-exported from `banking` with `Account`, `AccountStatus`, `Transaction`, `TransactionType`.
  - **`Money` upper bound:** `MAX_AMOUNT = Decimal("999999999999999.99")` checked in `Money.__post_init__`, so any sum or difference of two `Money` values fits in 18 digits and can never be silently rounded by the 28-digit default context. Plan also lists 10 test-first implementation steps, a test plan mapping every acceptance criterion to named tests, 17 alternatives considered, and risks.
- **Decisions:** Q1 to Q14 answered with the architect's defaults, treated as pre-approved under the owner's standing instruction (entry 1); the plan review still runs. Key choices: clock passed per operation, owned by `Bank` from CR 05 (Q1); owning `Client` passed per operation for the name snapshot (Q2); `open()` as the opening-balance path (Q3); `performed_by: UUID` with the nil UUID as system user (Q4); withdrawing exactly the balance allowed (Q7); bound placed in `Money` rather than `Account` (Q8); generated `repr` for `Transaction`, hand-written for `Account` (Q10); `Clock`, `utc_now`, `SYSTEM_USER_ID`, `MAX_AMOUNT` not re-exported (Q12); `Account` keeps identity equality (Q14). The plan also closes CR 01 follow-up 2 (Money upper bound) and CR 02 follow-ups 1 and 2 (guide examples, `Client.from_dict`) by updating `architecture.md` and guide pages [06](../../../python-guide/06-pythonic-practices.md) §2/§3/§4/§7/§9/§13, [07](../../../python-guide/07-testing.md), [08](../../../python-guide/08-async.md) and [09](../../../python-guide/09-fastapi.md).
- **Artifacts:** [plan.md](plan.md). No code changed yet (`git status`: only this feature folder, the staged CR rename and `README.md`).

### 3. Plan review 1 (python-reviewer), 2026-12-12 19:20

- **Outcome:** **Approved with changes**: no Must fix, five Should fix (S1 to S5), eight Nice to know (N1 to N8).
- **What happened:**
  - Reviewer checked `plan.md` revision 1 against `CLAUDE.md`, `architecture.md`, guide pages 06 to 09, the CR 01/02 code and later CRs (04, 05, 06, 07, 14, 10, 16). Baseline on the branch: 108 tests passed, 100% coverage, ruff and mypy clean.
  - Reviewer built a throwaway prototype of `Transaction` and `Account` (scratchpad, mypy strict) and confirmed most claims (dataclass options, `# type: ignore[misc]` codes, `Final` on slotted class, copy/pickle for CR 04, bad clock leaves balance unchanged, `Decimal` precision loss), but disproved two (S2, S3).
  - Should fix: **S1** `InsufficientFundsError` message says "cannot withdraw", wrong once CR 07 transfers raise it; use neutral `"Insufficient funds: requested {requested}, balance is {balance}"`. **S2** `utcoffset() != timedelta(0)` checks the offset, not the zone, so `Europe/London` passes in winter and fails in summer; check `timestamp.tzinfo is UTC` and add zero-offset non-UTC test cases (e.g. `timezone(timedelta(0), "GMT")`). **S3** the stated reason for the `Account` currency guard ("Currency mismatch: cannot combine USD with USD") is wrong, since `Money` already raises `TypeError`; keep the guard but correct the reasoning. **S4** no test for `Account.open`'s client guard; add `test_open_with_non_client_raises_type_error`. **S5** docs sweep misses `docs/python-guide/04-dev-tools.md` (stale `client.deposit("100")` mypy example), and the `InvalidAmountError` docstring and `architecture.md` exception tree need "above the maximum".
  - Nice to know: **N1** use `copy_negate()` in `signed_amount`; **N2** CR 07 transfer legs are two separate mutations (needs copies from CR 04 or validate-both-first); **N3** CR 16 needs an `Account` rehydration path; **N4** make `InsufficientFundsError` args keyword-only (both are `Money`, easy to swap); **N5** CR 05 `open_account` passes `SYSTEM_USER_ID` as `performed_by`; **N6** `open` shadows a builtin, harmless; **N7** why the ignore codes are `[misc]`; **N8** scope beyond the CR's "In" list is justified.
- **Decisions:** Orchestrator: architect revises the plan for S1 to S5 plus N1 (`copy_negate`) and N4 (keyword-only error arguments); N2, N3 and N5 are noted for the later CRs (04/07, 16, 05); then plan review 2.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, unchanged in this step). No code changed (`git diff --stat`: only `features/README.md`).

### 4. Plan revision 1 (architect), 2026-12-12 19:23

- **Outcome:** `plan.md` revised to revision 2, status back to **Draft**; all five Should-fix findings and N1/N4 from plan review 1 addressed.
- **What happened:**
  - **S1:** `InsufficientFundsError` message is now operation-neutral: `Insufficient funds: requested X, balance is Y`; Q13, Design and the step 6 `match=` updated.
  - **S2:** timestamp check changed from a zero-offset check to `tzinfo is UTC`. `test_transaction_non_utc_timestamp_raises_value_error` is parametrized over a `+01:00` offset and a zero-offset zone named `GMT`; new `test_transaction_utc_equivalent_timestamps_are_accepted`. Q9, docstring, Reasoning and test notes rewritten; the offset check moved to Alternatives.
  - **S3:** corrected the reason for the `Account` currency guard (a clearer domain message, not a "USD with USD" trap, since `Money` already raises `TypeError`).
  - **S4:** added `test_open_with_non_client_raises_type_error` and `test_open_with_plain_string_currency_raises_type_error`.
  - **S5:** `docs/python-guide/04-dev-tools.md`, the `InvalidAmountError` docstring ("above the maximum") and the `architecture.md` exception-tree comment added to Changes by file and step 10.
- **Decisions:** **N1:** `signed_amount` uses `Decimal.copy_negate()`. **N4:** `InsufficientFundsError(*, balance, requested)` takes keyword-only arguments, because both are `Money` and easy to swap. **N2** (CR 07 transfer legs), **N3** (CR 16 `Account` rehydration) and **N5** (CR 05 `open_account` passes `SYSTEM_USER_ID`) recorded under Risks, "Notes for later CRs", not implemented here. N6 folded into the builtins-shadowing risk; N7 cited in the test notes.
- **Artifacts:** [plan.md](plan.md) (revision 2, see its Revision history), [reviews/plan-review-1.md](reviews/plan-review-1.md). No code changed (`git status`: only this feature folder, the staged CR rename and `features/README.md`).

### 5. Plan review 2 (python-reviewer), 2026-12-12 19:24

- **Outcome:** **Approved**: no Must fix, no Should fix, two Nice to know (N1, N2).
- **What happened:**
  - Reviewer checked `plan.md` revision 2 against plan review 1; all round 1 items (S1 to S5, N1, N4) confirmed fixed or adopted, with their locations in the plan.
  - New claims verified in the project `.venv`: `datetime.fromisoformat("...Z").tzinfo is UTC` is True; `copy.deepcopy` and `pickle` keep `tzinfo is UTC`; `.astimezone(UTC)` on a zero-offset `GMT` datetime gives `UTC`; `timezone(timedelta(0), "UTC") is UTC` is False (not used by the plan); the `InvalidAmountError` call for a negative opening balance fits the existing constructor.
  - **N1:** the real `Account.withdraw` docstring should list its own `Raises` in full instead of "as deposit(), plus", because the `MAX_AMOUNT` overflow clause of `deposit` cannot happen on a withdrawal.
  - **N2:** the `Account.open` docstring should add `ValueError` for a clock that does not return a UTC datetime (raised through `deposit` when `initial_balance > 0`); no new test needed.
- **Decisions:** N1 and N2 passed to the developer for the implementation; no further plan revision.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md) (revision 2). No code changed (`git diff --stat`: only `features/README.md`).

### 6. Plan approved (owner), 2026-12-12 19:24

- **Outcome:** Plan revision 2 approved; status **In progress**.
- **What happened:**
  - Pre-approved under the owner's standing instruction of 2026-12-12: "Run every cr staggered on the old branch. Bypass permissions" (see entry 1).
  - All open-question defaults (Q1 to Q14) accepted as written in the plan.
  - `plan.md` status set to **Approved**.
- **Decisions:** Proceed to implementation with plan revision 2, plus review 2's N1 and N2 docstring notes.
- **Artifacts:** [plan.md](plan.md), [reviews/plan-review-2.md](reviews/plan-review-2.md).

### 7. Implementation (developer), 2026-12-12 19:31

- **Outcome:** All 10 plan steps done test-first; 199 tests pass, 100% coverage, `ruff check`, `ruff format --check` and `mypy` (strict, 13 source files) clean. Status stays **In progress** until code review starts.
- **What happened:**
  - **`Money`:** `MAX_AMOUNT = Decimal("999999999999999.99")` upper bound checked in `__post_init__` ([money.py](../../../../src/banking/money.py)); `InvalidAmountError` docstring now mentions "above the maximum".
  - **Exceptions:** `InsufficientFundsError(*, balance, requested)` with the neutral message `Insufficient funds: requested X, balance is Y`, and `AccountClosedError` ([exceptions.py](../../../../src/banking/exceptions.py)).
  - **New `transaction.py`:** `Clock` alias, `SYSTEM_USER_ID`, `utc_now`, `TransactionType`, and `Transaction` (frozen, slotted, `kw_only` dataclass; `tzinfo is UTC` check; `signed_amount` via `copy_negate()`). **New `account.py`:** `AccountStatus`, `Account` with `deposit` / `withdraw` and private helpers `_record`, `_check_operation`, `_require_client`, plus the `Account.open` alternative constructor; balance-equals-sum-of-transactions invariant test; `__repr__` / `__str__`.
  - Six new names re-exported from `banking` (`Account`, `AccountStatus`, `Transaction`, `TransactionType`, `InsufficientFundsError`, `AccountClosedError`); tests in new `tests/test_account.py` and `tests/test_transaction.py`, extended `test_exceptions.py`, `test_money.py`, `test_package.py`.
  - Docs moved from `Client`-holds-balance examples to `Account`/`Money`: `architecture.md` and guide pages 04, 06, 07, 08, 09. Plan review 2's N1 (full `Raises` list in `withdraw`) and N2 (`ValueError` for a non-UTC clock in `open`) docstring notes applied.
  - Scribe check: `git diff --stat` shows 13 tracked files changed (+447 / -137); 4 new untracked files (`account.py` 214 lines, `transaction.py` 98, `test_account.py` 437, `test_transaction.py` 165). `pytest --cov=banking` re-run: 199 passed, 100% total coverage.
- **Decisions (deviations from the plan):**
  1. The `account` test fixture was built with `Account(...)` plus `deposit` during steps 5 to 7 and switched to `Account.open` in step 8, because `open` only exists from step 8 (step order).
  2. Extra parametrized wrong-type cases added beyond the plan's test list.
  3. No `Args:` sections in the `deposit` / `withdraw` docstrings, consistent with `client.py` and `money.py`; guide [06 §13](../../../python-guide/06-pythonic-practices.md) gains a sentence on when to use `Args`/`Returns` and on listing `Raises` in full.
  4. Guide [08 §5](../../../python-guide/08-async.md) DON'T example reworded to a lost update across repository copies, because `Account.withdraw` now re-checks the balance itself, so the old check-then-act example no longer showed a race.
  5. Guide [07 §4](../../../python-guide/07-testing.md) shows fixtures from `test_account.py`; no `tests/conftest.py` exists yet.
  6. Guide [09](../../../python-guide/09-fastapi.md) §5/§7 still reference `Bank(InMemoryClientRepository())`; left for CR 05/09, which introduce those classes.
- **Follow-ups (open):** the `usd()` test helper is duplicated in three test files; CR 04 or 05 may move it into `tests/conftest.py`. Guide 09 §5/§7 `Bank` examples to update in CR 05/09.
- **Artifacts:** [plan.md](plan.md); new [src/banking/account.py](../../../../src/banking/account.py), [src/banking/transaction.py](../../../../src/banking/transaction.py), [tests/test_account.py](../../../../tests/test_account.py), [tests/test_transaction.py](../../../../tests/test_transaction.py); changed `src/banking/__init__.py`, `exceptions.py`, `money.py`, `tests/test_exceptions.py`, `test_money.py`, `test_package.py`, [architecture.md](../../architecture.md), guide pages [04](../../../python-guide/04-dev-tools.md), [06](../../../python-guide/06-pythonic-practices.md), [07](../../../python-guide/07-testing.md), [08](../../../python-guide/08-async.md), [09](../../../python-guide/09-fastapi.md).

### 8. Code review 1 (python-reviewer), 2026-12-12 19:33

- **Outcome:** Verdict **ready**: no Must fix, 2 Should fix (S1, S2), 7 Nice to know (N1 to N7). Status **Code review**.
- **What happened:**
  - Reviewer re-ran the checks: 199 passed, 100% coverage (statements and branches), `ruff check` and `ruff format --check` clean, `mypy` strict clean (13 source files); secrets scan of changed files found nothing.
  - Every acceptance criterion implemented and tested; all 10 plan steps done; plan review 2's N1/N2 docstring notes present in the code. All six developer deviations (entry 7) judged justified.
  - **S1:** `Money.parse` `Raises` docstring does not mention the new `MAX_AMOUNT` bound (`src/banking/money.py`). **S2:** guide 07 §7 sentence ends in a colon that no longer introduces the example.
  - **N1:** guide 08 §5 DON'T comment says "overdraft" but the bug shown is a lost update (balance 40.00, 120.00 paid out). **N2:** guide 04 snippet uses `...` inside a parameter list (not valid Python). **N3:** three guide 07 code lines exceed the 100-character limit. **N4:** guide 09 §5/§7 still build `Bank(InMemoryClientRepository())`, inconsistent with pages 07/08. N5 (`pytest.raises(BankingError)` in one side-effect test), N6 (unbound methods and `Callable[..., T]`) and N7 (`Decimal("-0")` in `Account.open`) are teaching notes; no action asked.
  - Scribe check: `git status` / `git diff --stat` unchanged since entry 7 (13 tracked files, +447 / -137; 4 new untracked source/test files); the review changed no files.
- **Decisions:**
  1. Orchestrator: one fix round, docs and docstrings only, covering S1, S2 and N1 to N4. No second code review, because none of these fixes changes behaviour.
  2. N5 to N7 left as is (choice / teaching notes).
  3. **Coding-standard change recorded (deviation 3):** guide [06 §13](../../../python-guide/06-pythonic-practices.md) now says `Args:` and `Returns:` sections are only needed when the summary line and signature don't already make them clear, and that every exception a method can raise is listed in its own docstring. Reviewer accepted it as consistent with existing practice (no module in `src/` has `Args:` sections since CR 01) and the Google style guide.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md).

### 9. Fixes 1 (developer), 2026-12-12 19:34

- **Outcome:** All code review 1 findings marked for fixing (S1, S2, N1 to N4) fixed; docs and docstrings only, no behaviour change, so no second code review.
- **What happened:**
  - **S1:** `Money.parse` `Raises` docstring now says the amount may not exceed `MAX_AMOUNT` ([money.py](../../../../src/banking/money.py)).
  - **S2:** guide [07 §7](../../../python-guide/07-testing.md#7-mocks-and-test-doubles) sentence that ended in a dangling colon joined into one sentence.
  - **N1:** guide [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks) DON'T comment now says "lost update" instead of "overdraft", plus three lines of prose naming the lost-update bug (a small addition beyond what N1 asked).
  - **N2:** guide [04](../../../python-guide/04-dev-tools.md#mypy-static-type-checking) mypy snippet is valid Python and uses the real `deposit` signature. **N3:** guide 07 code lines now under 100 characters. **N4:** guide [09](../../../python-guide/09-fastapi.md) §5/§7 build `Bank(...)` with a comment that CR 05 settles its arguments; `InMemoryClientRepository` no longer appears in the guide.
  - Scribe check: `git diff --stat` now 13 tracked files, +461 / -140 (was +447 / -137); no new files; the same 4 untracked source/test files.
- **Decisions:** N5 to N7 unchanged (teaching notes). Some long prose and table lines remain in the guides; only code lines were brought under 100 characters.
- **Artifacts:** [src/banking/money.py](../../../../src/banking/money.py), [04-dev-tools.md](../../../python-guide/04-dev-tools.md), [07-testing.md](../../../python-guide/07-testing.md), [08-async.md](../../../python-guide/08-async.md), [09-fastapi.md](../../../python-guide/09-fastapi.md), [reviews/code-review-1.md](reviews/code-review-1.md).

### 10. Final checks (orchestrator), 2026-12-12 19:34

- **Outcome:** All checks green.
- **What happened:**
  - `pytest --cov=banking`: 199 passed, 100% coverage.
  - `ruff check .` and `ruff format --check .`: clean.
  - `mypy` (strict): clean.
- **Decisions:** None.
- **Artifacts:** None (no files changed).

### 11. Commit approved (owner), 2026-12-12 19:34

- **Outcome:** Commit approved; status **Done**.
- **What happened:**
  - Pre-approved under the owner's standing instruction of 2026-12-12 ("Run every cr staggered on the old branch. Bypass permissions", see entry 1).
  - Commit message: `feat: add accounts and transactions (CR-003)`, on branch `feature/003-accounts-and-transactions` (stacked on `feature/002-client`).
  - Summary sections of this file written before the commit, so they are committed with the code.
- **Decisions:** None beyond the pre-approval.
- **Artifacts:** this file; [README.md](../README.md) backlog row set to Done.
