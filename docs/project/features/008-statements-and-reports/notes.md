# Notes for CR-008: Statements and reports

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add statements and balances report (CR-008)` on
  `feature/008-statements-and-reports`, stacked on `feature/007-transfers` (`cf0c807`). The hash
  is in `git log` for this file.

`Bank.statement(account_id, *, start=None, end=None)` returns a frozen `Statement` for one
account. It holds the period (half-open, stored in UTC), the opening balance summed from the
ledger before `start`, the transactions oldest first, and computed `total_in`, `total_out` and
`closing_balance`. `Bank.balances_report()` returns a `BalancesReport` that lists every client
with their accounts and balances, plus a total per currency (no grand total across currencies).
Both methods read in a single unit of work without locks, and both results have a readable
`__str__`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/statement.py` | New. `Statement`: a frozen, slotted, `kw_only` dataclass with derived totals. `__post_init__` raises `ValueError` for another account's entry, an opening balance in another currency, or non-UTC bounds. |
| `src/banking/report.py` | New. `BalancesReport` (main class; `totals` per currency built with `defaultdict(Decimal)`) and its row type `ClientBalances`. |
| `src/banking/bank.py` | `Bank.statement`, `Bank.balances_report` and the `_as_utc` helper (+71 lines). |
| `src/banking/transaction.py` | New `is_credit` property; `signed_amount` uses it. |
| `src/banking/__init__.py` | Exports `Statement`, `BalancesReport` and `ClientBalances`. |
| `tests/test_statement.py` | New. `Statement` construction, validation, totals, invariant and `__str__`. |
| `tests/test_report.py` | New. `ClientBalances`, `BalancesReport` totals and `__str__`. |
| `tests/test_bank.py` | Statement and report service tests. Fixtures `stepping_clock`, `dated_bank`, `dated_account`, `opened_units`, `counting_bank`, and the helper `day(n)`. |
| `tests/test_transaction.py` | `is_credit` tests. |
| `tests/test_package.py` | Checks the three new exports. |
| `docs/project/architecture.md` | `Statement` / `BalancesReport` design, the read consistency caveat (read committed, not a snapshot) and key decisions. Also the N3 line wrap. |
| `docs/python-guide/06-pythonic-practices.md` | §3: read models as frozen `kw_only` dataclasses, and `cached_property` vs `slots`. §9: grouping with `defaultdict` and the `groupby` counter-example. |
| `docs/python-guide/07-testing.md` | §7: the `stepping_clock` closure fixture and the half-open edge. |
| `docs/python-guide/08-async.md` | §2: `await` inside comprehensions and the async generator trap. |
| `docs/project/features/008-statements-and-reports/` | `request.md` (moved from the inbox), `plan.md`, `reviews/plan-review-1.md`, `reviews/code-review-1.md` and `notes.md`. |
| `docs/project/features/README.md` | Backlog row 008. |

## Decisions and deviations from the plan

Design decisions (plan revision 2, pre-approved by the owner on autopilot):

- Statement bounds are keyword-only, timezone-aware and half-open (`[start, end)`), the same as
  the ledger query takes them. Turning dates into bounds is left to CR 10 (Q1/Q2).
- Totals are derived properties, so a statement with inconsistent totals can't be built.
  `cached_property` was rejected because a `slots=True` dataclass has no `__dict__` (Q5).
- `closing_balance` is summed from `signed_amount` onto the opening balance, not computed as
  `opening + in - out`. That way the invariant test compares two independent calculations.
- The opening balance comes from the ledger invariant (the sum of earlier entries, queried with
  `end=start`), not from the last earlier entry's `balance_after` (Q4).
- `Bank.statement` looks up the account first, then runs the period query, then the earlier
  query. So an unknown account is reported before a bad bound, and a bad bound is reported under
  its own name.
- Reports live in their own module (Q9) and the three new classes are exported (Q13). There is no
  grand total across currencies.
- Reads take no locks (Q12). The in-memory unit of work is read committed. Its reads are
  consistent only because its `await`s never suspend. A database adapter would need snapshot
  isolation, and `architecture.md` documents this.
- Totals above `MAX_AMOUNT` raise `InvalidAmountError`. This was accepted as a risk (Q15).
- Plan review S2: an opening balance in the wrong currency is a programming error, so it raises
  `ValueError`, not `CurrencyMismatchError` (which would become a 422 in CR 10).
- `balances_report` uses an awaiting list comprehension, not `tuple(<generator with await>)`,
  because that generator is an async generator.

Deviations during implementation (code review 1 judged all six justified):

1. A shared `dated_account` fixture builds the day 0 to 3 timeline once.
2. `stepping_clock` is a fixture that returns a closure, so each test gets a fresh counter.
3. The non-UTC bound test lists four explicit cases, because mypy rejects
   `replace(**{field: ...})` with a variable field name.
4. The opening-balance test is parametrized on day 1 (the case for mutation E) and day 3.
5. `ruff format` joined the `totals` comprehension back onto one line (it fits in 100
   characters). The plan had split it.
6. An extra test checks that a currency with a zero balance still appears in `totals` (Q11).

Review fixes: the orchestrator fixed N3 (the `architecture.md` line wrap). N1 and N2 are deferred.

## Review outcome

- **Plan review 1:** approved with changes and no Must-fix. All six Should-fix were applied in
  plan revision 2:
  - **S1:** the plan overstated the invariant test (it catches mutation B, not F). The wording was
    corrected, mutation F was added, and the Bank transfer test now also asserts
    `closing_balance == account.balance`.
  - **S2:** an opening balance in the wrong currency raises `ValueError`, and the test was renamed.
  - **S3:** the CR 10 note now says the schema rejects naive datetimes (`AwareDatetime`) and
    `from > to` with 422, and that CR 08's only domain error is `AccountNotFoundError` (404).
  - **S4:** the test setups for mutations D and E are pinned.
  - **S5:** a new test checks that an unknown account with a naive bound raises
    `AccountNotFoundError`.
  - **S6:** mutation runs use `PYTHONDONTWRITEBYTECODE=1`, so stale `.pyc` files can't give false
    results.
- **Code review 1:** verdict ready, with no Must-fix and no Should-fix. N3 was fixed, N1 and N2
  are follow-ups, and N4 to N6 are teaching notes.

## Tests

- 430 tests pass (+47 in this CR). Coverage is 100% overall (708 statements, 140 branches, 0
  missed), including the new `statement.py` and `report.py` and the changed `bank.py` and
  `transaction.py`.
- `ruff check`, `ruff format --check` (39 files), `mypy` and `mypy --no-incremental` (32 files) are
  clean.
- The developer ran mutations A to F, and each was caught as the plan predicted. F was caught only
  by value tests and the `closing_balance == account.balance` assertion. The reviewer
  re-confirmed B, C and E.

## Lessons learned

- **Read models as frozen, slotted, `kw_only` dataclasses.** `kw_only=True` lets fields with
  defaults come before required ones (code review N4):
  [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **`cached_property` needs a `__dict__`**, so it doesn't work on a `slots=True` dataclass. Use a
  plain `@property` instead:
  [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **Grouping and summing with `defaultdict(Decimal)`**, and why `itertools.groupby` needs sorted
  input:
  [06 §9 idioms](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony).
- **Use timezone-aware datetimes.** Comparing a naive and an aware datetime raises `TypeError`:
  [06 §10 common traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
- **`await` inside comprehensions vs the async generator trap.** `tuple(await ... for ...)` is not
  iterable; to read from an async iterator, use `[x async for x in agen]`:
  [08 §2 syntax](../../../python-guide/08-async.md#2-syntax-async-def-and-await).
- **A fixture that returns a closure works as a stepping clock**, and the edge of a half-open
  range needs its own test:
  [07 §7 test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **Parametrize to add a meaningful case**, not to repeat the same one (code review N6):
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Read consistency without locks.** The in-memory unit of work is read committed, not a
  snapshot: [architecture: Sync core, async shell](../../architecture.md#sync-core-async-shell).
- **Mutation checks**, that is, breaking the code on purpose to prove a test catches it. Two
  calculations built on the same helper (`is_credit`) can't catch a bug in that helper (plan
  review S1), and stale `.pyc` files can give false results (S6). This is not in the guide yet;
  see follow-ups.
- **mypy narrows `Optional` after an `==` assertion** (code review N5), and a format can be shared
  with `f"{x:{fmt}}"` (N1). Neither is in the guide yet; see follow-ups.
- **AI workflow:** to check the plan, the reviewer built the planned code as a throwaway
  prototype outside the repository (plan review 1). Under autopilot, feature branches were
  stacked:
  [claude-guide 05 branches](../../../claude-guide/05-feature-workflow.md#branches-and-pull-requests).

## Follow-ups

- **Share the UTC time format:** add a `UTC_TIME_FORMAT` constant in `transaction.py` and use it in
  `Transaction.__str__` and `statement._utc_text` (code review N1).
- **Share the naive test datetime:** replace `NAIVE_TIME` (`tests/test_bank.py`) and `NAIVE`
  (`tests/test_statement.py`) with one `NAIVE_FIXED_TIME` in `tests/helpers.py`, derived from
  `FIXED_TIME` (code review N2).
- **Owner decision (N7):** add `Statement`, `BalancesReport` and `ClientBalances` to the
  sync-class list in `CLAUDE.md` (Async conventions).
- **Guide update:** add a section on mutation checks to `docs/python-guide/07-testing.md`
  (purpose, `PYTHONDONTWRITEBYTECODE=1`, and why two checks that share a helper can't test it).
- **Guide update:** cover mypy `Optional` narrowing and nested format specs (`f"{x:{fmt}}"`) in
  `docs/python-guide/06-pythonic-practices.md` §8 / §9.
- **CR 10 (API):** the statement query schema must reject naive datetimes (`AwareDatetime`) and
  `from > to` with 422, and map `AccountNotFoundError` to 404.
- **CR 15 (privacy):** the generated `repr` of `Statement` is large and contains personal data
  (client names in transactions). Take this into account for logging.
- **Rebase:** rebase `feature/008-statements-and-reports` onto `main` after the CR 06 and CR 07
  PRs merge.
- `docs/project/architecture.md` was updated in this CR, so there is no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner, via `/implement-cr`), 2026-12-13 05:04

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/008-statements-and-reports` created from `feature/007-transfers` at `cf0c807` (`feat: add transfers between accounts (CR-007)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/08-statements-and-reports.md` to `request.md` (staged as a rename, 0 lines changed).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
  - `request.md` does not mention CR 16 (SQLite persistence, dropped by the owner); it depends on CR 06, with CR 07 optional (transfers simply appear in statements).
- **Decisions:** Owner's autopilot instruction: each CR is stacked on the previous feature branch, because CR 06 and CR 07 are not merged into `main` yet. All agent steps still run. The branch will need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 05:13

- **Outcome:** `plan.md` revision 1 written, status Draft; 15 open questions (Q1 to Q15) answered with defaults the owner pre-approved on autopilot.
- **What happened:**
  - Domain (sync): `Transaction` gains a read-only `is_credit` property (`DEPOSIT`, `TRANSFER_IN`), and `signed_amount` uses it. New `src/banking/statement.py` holds `Statement`, a frozen, slotted, `kw_only` dataclass with fields `account` (snapshot), `start`, `end` (UTC, half-open `[start, end)`), `opening_balance` and `transactions` (a tuple, oldest first). `total_in`, `total_out` and `closing_balance` are computed properties. `closing_balance` is summed from `signed_amount` onto the opening balance, not computed as `opening + in - out`, so the invariant test compares two independent calculations and can fail. `__post_init__` rejects another account's transaction (`ValueError`), an opening balance in another currency (`CurrencyMismatchError`) and non-UTC bounds (`ValueError`).
  - New `src/banking/report.py` holds `BalancesReport` (main class) and its row type `ClientBalances` (rejects another client's account). `BalancesReport.totals` returns a new `dict[Currency, Money]` per call, built with `defaultdict(Decimal)`, listing only currencies the bank holds, in `Currency` order. There is no grand total. Both classes have hand-written `__str__` that reuses `str(client)`, `str(account)` and `str(transaction)`.
  - Service (async): `Bank.statement(account_id, *, start=None, end=None)` reads in one unit of work. The order is account lookup, then the period query (so a bad bound is reported under its own name), then a second ledger query with `end=start` for the earlier entries. The opening balance is the sum of those entries' `signed_amount`s, zero without a `start`. `_as_utc()` converts the bounds after the ledger has validated them. `Bank.balances_report()` reads `clients.list_all()` plus `accounts.list_by_client()` per client in one unit of work, with no locks, using an awaiting list comprehension (not `tuple(<generator>)`, which would be an async generator).
  - Consistency caveat in Reasoning: the in-memory unit of work reads committed data live (read committed, not a snapshot). The reads are consistent only because the in-memory repositories' `await`s never suspend, so no commit can run between two reads in one block. A database adapter would need snapshot isolation (for example `REPEATABLE READ`). This is to be documented in `architecture.md`.
  - Five mutation checks planned. A: earlier query before the period query (the error names the wrong bound). B: `total_in` sums every transaction (the invariant test fails). C: drop `_as_utc` (the `Statement` UTC check fails). D: build the report from `list_clients()` / `list_accounts()` (the one-unit-of-work test fails). E: `end=start + 1 µs` in the earlier query (an entry is counted twice).
  - 13 implementation steps, test-first. New tests in `tests/test_statement.py` and `tests/test_report.py`. `tests/test_bank.py` gains `stepping_clock` (one day per clock call), `dated_bank` and `counting_bank` fixtures. Doc updates planned for `architecture.md`, python-guide 06 §3/§9, 07 §7 and 08 §2.
- **Decisions:**
  - Q1/Q2: bounds are keyword-only, timezone-aware datetimes, half-open, as the ledger query takes them. Turning dates into bounds is left to CR 10.
  - Q5: totals are derived properties, so a statement with inconsistent totals can't be built. `cached_property` is rejected because a `slots=True` dataclass has no `__dict__`.
  - Q4: the opening balance comes from the ledger invariant, not from the last earlier entry's `balance_after`.
  - Q9: reports go in their own module (one main class per module).
  - Q12: no locks for reads, because locking would block money movement for no gain in memory.
  - Q13: `Statement`, `BalancesReport` and `ClientBalances` are exported.
  - Q15: totals above `MAX_AMOUNT` raise `InvalidAmountError`. Accepted as a risk.
  - CR 16 (dropped) is out of scope, so nothing is designed for a database.
- **Artifacts:** [plan.md](plan.md). Working tree: `request.md` (staged rename from the inbox), `notes.md`, `plan.md`, `reviews/` (empty) and the backlog `README.md`. No code changed.

### 3. Plan review 1 (python-reviewer), 2026-12-13 05:19

- **Outcome:** Approved with changes. No Must-fix, six Should-fix (S1 to S6), seven Nice to know (N1 to N7).
- **What happened:**
  - The reviewer built the planned code as a throwaway prototype in the session scratchpad (outside the repository), with about 30 tests that follow the test plan. mypy strict is clean on `src` and `tests`. `ruff check` is clean after `ruff format`: the `totals` comprehension is 103 characters (E501), which is cosmetic. Coverage is 99.76%.
  - Checked: the periods are half-open and tile with no overlap (`first.closing == second.opening`), `start == end` gives an empty statement, and bounds in UTC+2 are stored as the same instants in UTC. `tuple(await ... for ...)` is a real trap: mypy reports `arg-type` and at runtime it raises `TypeError: 'async_generator' object is not iterable`. The list comprehension is right.
  - Mutations A to E are each caught by the test the plan names. Extra mutation F (`is_credit` misses `TRANSFER_IN`) passes both invariant tests and is caught only by value tests. G (`closing = opening + in - out`) behaves the same, as expected. B+G passes both invariant tests too, which shows why the plan rejects G.
  - Should-fix: **S1** Reasoning overstates the invariant test. It catches totals that disagree with `signed_amount` (B), not a type misclassified everywhere (F), because both sides use `is_credit`. Correct the wording, and have the Bank transfer test also assert `closing_balance == account.balance`. **S2** A wrong-currency opening balance is a programming error, so it should raise `ValueError`, not `CurrencyMismatchError` (that maps to 422 in CR 10). Rename the test. **S3** Add to the CR 10 note: the query schema must reject naive datetimes (`AwareDatetime`) and `from > to` (a model validator) with 422; CR 08's only domain error is `AccountNotFoundError` (404). **S4** Pin the test setups. For E, `start` must be exactly an entry's timestamp. For D, arrange through `bank` / `dated_bank` over the same `storage`, act only through `counting_bank`, with at least two clients, one with an account. **S5** Add a test that the account lookup comes before the bound checks (unknown account plus a naive bound raises `AccountNotFoundError`). **S6** Run mutation tests with `PYTHONDONTWRITEBYTECODE=1` (or clear `__pycache__`). In the prototype, stale `.pyc` files gave false failures, because the cache check uses mtime in whole seconds plus size.
  - Nice to know: N1 mypy infers `parts = []` from a later `append`, so the annotation is "clearer", not "needed". N2 the async generator trap is worth showing in 08 §2, with `[x async for x in agen]` (PEP 530). N3 "value equality" doesn't fit `Statement` / `ClientBalances`, which hold entities with identity equality, so two statements for the same account compare unequal. N4 the generated `repr` of a `Statement` is large and holds personal data, which matters for CR 15. N5 "oldest first" is the repository's contract and is tested in CR 04. N6 show an `itertools.groupby` counter-example in 06 §9. N7 the owner may want `Statement` / `BalancesReport` added to the CLAUDE.md sync-class list (the owner's file), and the docs should use different sample UUIDs for an account and a client.
- **Decisions:** None by the owner. The reviewer says S1 to S6 don't change the design, so one revision round should be enough. Next, the architect revises the plan to revision 2.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md) (verbatim), [plan.md](plan.md) (revision 1, unchanged). No code changed; the working tree holds only feature docs and the backlog `README.md`.

### 4. Plan revision 2 (architect), 2026-12-13 05:22

- **Outcome:** `plan.md` revision 2 addresses S1 to S6 and the Nice-to-know items. The design is otherwise unchanged.
- **What happened:**
  - S1: the invariant wording is corrected. The invariant test catches totals that disagree with `signed_amount` (mutation B), not a type misclassified everywhere (mutation F), and the plan names the three tests that do catch F. The Bank transfer invariant test also asserts `closing_balance == account.balance`. Mutation F is added, with an Alternatives row.
  - S2: a wrong-currency opening balance raises `ValueError` (Q14, docstring, snippet, step 3). The test is renamed `..._raises_value_error` and the `CurrencyMismatchError` import is dropped. S3: the CR 10 note now says the query schema rejects naive datetimes (`AwareDatetime`) and `from > to` with 422, and that CR 08's only domain error is `AccountNotFoundError` (404).
  - S4: the setups for mutations D and E are pinned in the test plan and steps 6, 9 and 11. S5: new test `test_statement_of_unknown_account_with_naive_bound_raises_account_not_found` checks that the account lookup comes before the bound checks. S6: step 11 runs mutations with `PYTHONDONTWRITEBYTECODE=1` (PEP 552), plus a Risks line.
  - N1 to N6 applied: the annotation is "clearer", not required; `[x async for x in agen]` goes into the 08 §2 change; no value-equality claim for the read models; `repr` and personal data go into the Privacy risk and the CR 15 note; "oldest first" is noted as the repository's contract; a `groupby` counter-example goes into 06 §9. Distinct sample IDs are used for the account and the client. Formatting fixes: the `totals` comprehension is split (E501), the period query is on one line, and `_as_utc` has a one-line docstring summary.
- **Decisions:**
  - `ValueError` instead of `CurrencyMismatchError` for the opening balance, because that is a programming error. `CurrencyMismatchError` would become a 422 in CR 10.
  - There is no second review round. Review 1 had no Must-fix, and every Should-fix was applied as proposed.
  - N7, adding `Statement` and the report classes to the sync-class list in `CLAUDE.md`, is left to the owner as a follow-up. The plan does not edit `CLAUDE.md`.
- **Artifacts:** [plan.md](plan.md) (revision 2, with a revision-history row), [reviews/plan-review-1.md](reviews/plan-review-1.md). No code changed.

### 5. Plan approved (owner), 2026-12-13 05:22

- **Outcome:** Plan approved. Status set to In progress.
- **What happened:**
  - The plan was pre-approved by the owner under autopilot. The orchestrator set the `plan.md` status to Approved.
  - The next step is implementation by the developer, test-first, following plan revision 2.
- **Decisions:** None beyond approving revision 2 as written.
- **Artifacts:** [plan.md](plan.md) (Approved)

### 6. Implementation (developer), 2026-12-13 05:29

- **Outcome:** All 13 plan steps done, test-first. 430 tests pass (+47) at 100% coverage (708 statements, 140 branches). `ruff check`, `ruff format --check`, `mypy` and `mypy --no-incremental` are clean on 32 files. Status stays In progress, pending code review.
- **What happened:**
  - Domain (sync): `Transaction.is_credit` added in `src/banking/transaction.py`. New `src/banking/statement.py` (108 lines) holds `Statement`. New `src/banking/report.py` (70 lines) holds `ClientBalances` and `BalancesReport`.
  - Service (async): `Bank.statement`, `Bank.balances_report` and the `_as_utc` helper added in `src/banking/bank.py` (+71 lines). `Statement`, `BalancesReport` and `ClientBalances` exported from `src/banking/__init__.py`, checked in `tests/test_package.py`.
  - Tests: new `tests/test_statement.py` (222 lines) and `tests/test_report.py` (132 lines); `tests/test_transaction.py` +19 lines; `tests/test_bank.py` +303 lines, with the fixtures `stepping_clock`, `dated_bank`, `dated_account`, `opened_units`, `counting_bank` and a `day(n)` helper.
  - Mutation checks, run with `PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider` (plan review S6), all reverted afterwards: A 2 failed; B 5 failed, including both invariant tests; C 1 failed; D 1 failed; E 5 failed; F left the pure invariant test green, as predicted, while the Bank `closing_balance == account.balance` assertion and other value tests failed.
  - Docs: `docs/project/architecture.md` (+57/-), python-guide 06 §3/§9, 07 §7 and 08 §2 updated. `git diff --stat`: 11 tracked files, 571 insertions, 12 deletions, plus 4 new untracked source/test files.
- **Decisions (deviations from plan revision 2):**
  1. A shared `dated_account` fixture replaces building a timeline in each test.
  2. `stepping_clock` is a fixture that returns a closure.
  3. The non-UTC bound test uses four explicit cases, because mypy rejects `replace(**{field: ...})` with a variable field name.
  4. The opening-balance test is parametrized on day 1 and day 3.
  5. `ruff format` joined the `totals` comprehension back onto one line (the plan had split it for E501).
  6. One extra test: a currency with a zero balance still appears in `totals`.
  - Open: N7 (adding the new classes to the sync-class list in `CLAUDE.md`) is left to the owner.
- **Artifacts:** [plan.md](plan.md); `src/banking/statement.py`, `src/banking/report.py`, `src/banking/bank.py`, `src/banking/transaction.py`, `src/banking/__init__.py`; `tests/test_statement.py`, `tests/test_report.py`, `tests/test_bank.py`, `tests/test_transaction.py`, `tests/test_package.py`; `docs/project/architecture.md`, `docs/python-guide/06-pythonic-practices.md`, `docs/python-guide/07-testing.md`, `docs/python-guide/08-async.md`.

### 7. Code review 1 (python-reviewer), 2026-12-13 05:31

- **Outcome:** Verdict **ready**. No Must-fix, no Should-fix; six Nice to know (N1 to N6).
- **What happened:**
  - Checks re-run from the project `.venv`: 430 tests pass at 100% coverage (708 statements, 140 branches, 0 missed); `ruff check`, `ruff format --check` (39 files), `mypy` and `mypy --no-incremental` (32 files) are clean. A private-data scan of `src`, `tests`, the feature folder, `architecture.md` and the python guide found nothing.
  - The reviewer re-ran mutations B (`total_in` sums everything), C (`end` not converted to UTC) and E (`end=start + 1 µs` in the earlier query) on a scratch copy with `PYTHONDONTWRITEBYTECODE=1`; each makes a test fail, confirming the developer's results.
  - Every acceptance criterion is implemented and mapped to named tests. All six plan deviations from step 6 are assessed as justified.
  - Nice to know: **N1** `_utc_text` in `statement.py` repeats `Transaction.__str__`'s time format; a shared `UTC_TIME_FORMAT` constant (`f"{x:{fmt}}"`) would keep them in step. **N2** `NAIVE_TIME` (`tests/test_bank.py`) and `NAIVE` (`tests/test_statement.py`) are the same naive datetime; one `NAIVE_FIXED_TIME` in `tests/helpers.py` would do. **N3** one 163-character unwrapped line in `architecture.md` (the "Domain classes are synchronous" bullet). **N4** why `kw_only=True` lets defaulted fields come before required ones. **N5** `assert statement.start == day(1)` narrows `datetime | None` for mypy, so no cast is needed. **N6** the `day_3` case of the parametrized opening-balance test adds a real second edge.
- **Decisions:** None by the owner. N1 and N2 proposed as follow-ups; N3 is a small doc fix; N4 to N6 are teaching notes only.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md) (verbatim). Working tree unchanged since step 6: 11 tracked files changed (572 insertions, 12 deletions) plus the new `src/banking/statement.py`, `src/banking/report.py`, `tests/test_statement.py`, `tests/test_report.py`.

### 8. Review fixes (orchestrator), 2026-12-13 05:31

- **Outcome:** N3 fixed; doc-only change. N1 and N2 left as follow-ups.
- **What happened:**
  - The "Domain classes are synchronous" bullet in `docs/project/architecture.md` (Sync core, async shell) is now wrapped over three lines after "arithmetic.", like the rest of the paragraph. Checked: no line in that section is over 120 characters; the long lines that remain (476 onward) are from earlier CRs.
  - No code or test changed, so the step 7 check results still apply.
- **Decisions:** N1 (shared `UTC_TIME_FORMAT`) and N2 (shared naive datetime in `tests/helpers.py`) are deferred to follow-ups rather than fixed here, because neither is a defect and both touch code outside this CR's plan. No second review round, since there were no Must-fix or Should-fix findings.
- **Artifacts:** `docs/project/architecture.md`.

### 9. Commit approved (owner), 2026-12-13 05:31

- **Outcome:** Commit pre-approved by the owner under autopilot. Status set to Done.
- **What happened:**
  - Commit message: `feat: add statements and balances report (CR-008)`, on `feature/008-statements-and-reports`.
  - The branch is stacked on `feature/007-transfers` (`cf0c807`), not on `main`; it needs a rebase onto `main` once the CR 06 and CR 07 PRs merge.
  - The scribe summary was written before the commit, so it is committed with the code.
- **Decisions:** Open for the owner: N7 from plan review 1, adding `Statement`, `BalancesReport` and `ClientBalances` to the sync-class list in `CLAUDE.md` (the owner's file; no agent edited it).
- **Artifacts:** this `notes.md`, [backlog README](../README.md).
