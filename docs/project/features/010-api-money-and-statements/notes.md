# Notes for CR-010: API for money operations, statements and reports

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add API endpoints for money operations, statements and reports (CR-010)` on `feature/010-api-money-and-statements`, stacked on `feature/009-api-foundation` (`388991c`); hash not known at recording time.

Added five HTTP endpoints under `/api/v1`: deposits and withdrawals on an account, `POST
/transfers`, an account statement with optional `from` / `to` query bounds (timezone-aware,
half-open, validated by a `StatementQuery` model), and `GET /admin/balances` with per-currency
totals (open until CR 11). Every money `POST` returns `201` with the `TransactionOut` it wrote on
the account acted on. The only change outside `api/` is `Bank._require_accounts_exist`, an
existence check before the locks, so unknown IDs no longer grow the lock registry.

## What changed

| File | Change |
| --- | --- |
| `src/banking/bank.py` | New private `_require_accounts_exist(*account_ids)`, a read-only unit of work run before the locks in `_change_balance` and `transfer` (Q2). |
| `src/banking/api/main.py` | Includes the new `transfers` and `admin` routers. |
| `src/banking/api/routes/accounts.py` | New `deposit`, `withdraw` (`POST .../deposits`, `.../withdrawals`) and `get_statement` (`GET .../statement`) routes. |
| `src/banking/api/routes/transfers.py` | New router: `POST /transfers`, returns the sender's `TRANSFER_OUT` (Q1). |
| `src/banking/api/routes/admin.py` | New router: `GET /admin/balances` (CR 11 adds the admin role here). |
| `src/banking/api/schemas/money.py` | New `MoneyIn` request schema, reusing CR 09's `AmountIn`. |
| `src/banking/api/schemas/transactions.py` | New `TransactionOut` (no `client_name`, `client_id` or `performed_by`, Q5). |
| `src/banking/api/schemas/transfers.py` | New `TransferCreate` request schema. |
| `src/banking/api/schemas/statements.py` | New `UtcBound` alias with `_to_utc`, `StatementQuery` (aliases `from` / `to`, `extra="forbid"`, order validator) and `StatementOut`. |
| `src/banking/api/schemas/reports.py` | New `ClientBalancesOut` and `BalancesReportOut` (totals keyed by `Currency`). |
| `tests/conftest.py` | `opened_account` and `opened_other_account` moved here from `test_bank.py` (renamed receiver, plan review 2 S1). |
| `tests/helpers.py` | New `close_in_storage` helper, replacing two inline closes in `test_bank.py`. |
| `tests/test_bank.py` | Uses the shared fixtures and helper; gated-iterator test moved to four units; new lock-registry test for unknown IDs. |
| `tests/api/test_api_accounts.py` | Tests for deposits, withdrawals and the statement, including all error codes and the query validation cases. |
| `tests/api/test_api_transfers.py` | New: transfer endpoint tests (body, receiver link, errors per side, privacy of the response). |
| `tests/api/test_api_admin.py` | New: balances report tests (empty bank, exact JSON, key order). |
| `tests/api/test_api_main.py` | Route-table test renamed and extended with the five new endpoints. |
| `docs/project/api-errors.md` | Endpoint lists updated; `UtcBound` note; accuracy edits to `validation_error`, `invalid_amount` and `invalid_transfer_title`. |
| `docs/project/architecture.md` | New endpoints, HTTP check order, existence check before locking, extra read-only unit of work, statement takes datetimes. |
| `docs/python-guide/07-testing.md` | `opened_account` now said to live in `tests/conftest.py`. |
| `docs/python-guide/08-async.md` | New DON'T on unbounded lock registries; deadlock-test snippet updated to `opened_other_account` (code review S1). |
| `docs/python-guide/09-fastapi.md` | New subsection "Query parameters as a model" (`StatementQuery`, aliases, `AfterValidator`, `extra="forbid"`). |
| `docs/project/features/010-api-money-and-statements/` | `request.md` (moved from the inbox unchanged), `plan.md`, `reviews/`, `notes.md`. |
| `docs/project/features/README.md` | Backlog row 010. |

## Decisions and deviations from the plan

Design decisions (plan Q1 to Q12, pre-approved under the owner's autopilot instruction):

- **Q1, transfer response:** `POST /transfers` returns `201` with only the sender's `TRANSFER_OUT`;
  its `transfer_id` is the "transfer ID" of the AC, and a test proves it matches the receiver's
  `TRANSFER_IN`. Returning both entries was rejected because it would show the sender the
  receiver's balance. Flagged to the owner; no owner reply recorded.
- **Q2, existence check before locking:** `Bank._require_accounts_exist` runs in its own short
  read-only unit of work before the locks, so the lock registry is bounded by the number of
  accounts. Safe only because accounts are never deleted. One unit of work around the lock was
  rejected because snapshot isolation would read a stale balance. Error order unchanged; cost is
  one extra read per operation. Flagged to the owner; no owner reply recorded.
- **Q3, Q4, Q11, statement bounds:** optional timezone-aware datetimes, half-open `[from, to)`,
  declared as a `StatementQuery` query model with `from` / `to` aliases and `extra="forbid"`;
  naive datetimes, bare dates, `from > to`, unknown parameters (including `?start=`) give `422`;
  `from == to` is allowed. Response fields stay `start` / `end`.
- **Plan review 1 M1:** each bound is `UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]`,
  which turns `OverflowError` into `ValueError`, so an aware bound with no UTC equivalent is a 422,
  not a 500. Caught at the API edge, not in `Bank._as_utc` (alternative rejected in the plan).
- **Plan review 2 S1:** the stored receiver fixture was renamed `opened_other_account` (rather
  than documenting a pytest fixture override), so `other_account` keeps one meaning.
- **Q5 to Q10, Q12:** `TransactionOut` leaves out personal and internal fields; totals keyed by
  currency with `MoneyOut` values; routers own URL prefixes; `performed_by=SYSTEM_USER_ID` until
  CR 11; no `Location` header.
- **Branching:** stacked on `feature/009-api-foundation`, not created from `main`, because earlier
  CRs are not merged yet (owner's autopilot instruction).

Deviations during implementation (all judged justified in code review 1):

1. OpenAPI checked through the generated document, not in the browser at `/docs`.
2. Guide 07 corrected to say `opened_account` lives in `tests/conftest.py`.
3. Extra accuracy edits in `architecture.md` and `api-errors.md` beyond the endpoint lists.
4. Small test helpers not in the plan (`transfer_body`, `_AccountCall` lambdas, `MONEY_PATHS`
   mark) and extra `detail` assertions.
5. After code review 1, the orchestrator fixed S1 (guide 08 snippet) itself, without a developer
   round or a second review, because it was doc only.

## Review outcome

- **Plan review 1 M1** (out-of-range aware bound gives a 500): resolved in revision 2 with
  `UtcBound` and `_to_utc`, a parametrized test and mutation G.
- **Plan review 1 S1** (duplicate `funded_account` fixture): resolved; `opened_account` and the
  receiver moved to `conftest.py`, `close_in_storage` added, citation fixed to guide 07 §4.
- **Plan review 1 S2** (unverified "check first" paragraph and fallback): resolved; replaced with
  the verified facts, `?start=` case added.
- **Plan review 2 S1** (`other_account` name clash with unstored fixtures): resolved in revision 3
  by renaming to `opened_other_account`.
- **Code review 1:** verdict ready, no Must fix. **S1** (guide 08 deadlock-test snippet still used
  `other_account`): fixed by the orchestrator before the commit; the snippet now matches the real
  test. Nice to know N1 to N4 and N6 kept as follow-ups; N5 needs no change.

## Tests

- 584 tests pass (+77 in this CR); coverage 100% (1016 statements, 158 branches, 0 missing),
  including all changed modules.
- `ruff check .` clean, `ruff format --check .` clean (64 files), `mypy` and
  `mypy --no-incremental` clean (57 source files); release guard passes; private-data grep clean.
- Mutations A to G all failed the tests as predicted and were reverted.
- The S1 fix touched only a guide page, so the checks were not re-run after it (not recorded).

## Lessons learned

- **Query parameters as a Pydantic model:** `Annotated[StatementQuery, Query()]`, `alias="from"`
  for a Python keyword, `extra="forbid"` on query strings, `@model_validator(mode="after")` for a
  cross-field rule:
  [09 query parameters as a model](../../../python-guide/09-fastapi.md#query-parameters-as-a-model).
- **Only `ValueError` / `AssertionError` in a validator become a validation error;** an
  `OverflowError` escapes as a 500, hence `_to_utc` (plan review 1 M1):
  [09 query parameters as a model](../../../python-guide/09-fastapi.md#query-parameters-as-a-model).
- **`AwareDatetime` and UTC serialization** (`Z` suffix), timezone-aware bounds:
  [09 query parameters as a model](../../../python-guide/09-fastapi.md#query-parameters-as-a-model).
- **Unbounded lock registries and safe check-then-act (TOCTOU):** the existence check is safe only
  because accounts are never deleted (code review N5):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **Testing concurrency with a gated unit of work** and a hang guard (`asyncio.timeout`); the gated
  iterator depends on the number of units:
  [08 §9 testing async code](../../../python-guide/08-async.md#9-testing-async-code).
- **Sharing fixtures through `conftest.py` and fixture name clashes** (pytest's override rule,
  plan review 2 S1): [07 §4 fixtures](../../../python-guide/07-testing.md#4-fixtures).
- **Parametrized values are typed `Any`,** so mypy does not check the `_AccountCall` lambdas
  (code review N1): [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing),
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
  Not covered explicitly in the guide; see follow-ups.
- **`type` alias as an OpenAPI component** (`UtcBound`) and API tests with `ASGITransport`:
  [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing),
  [07 §10 API tests](../../../python-guide/07-testing.md#api-tests).
- **Mutation checks** prove each test catches the bug it targets (A to G):
  [07 §8 what to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not).
- **AI workflow:** the reviewer's throwaway prototype verified the risky plan claims (aliases on
  query models, `extra="forbid"`, `OverflowError`) before any code; a reviewer's own advice caused
  a round-2 finding, caught in the focused re-review; guide snippets drift after a rename (S1,
  check with `grep -rn old_name docs/`); doc-only fixes skip a second review round:
  [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [the orchestration model](../../../claude-guide/05-feature-workflow.md#the-orchestration-model).
  Snippet drift is not in the claude guide yet; see follow-ups.

## Follow-ups

- **`Bank.statement` `OverflowError` (plan review 1 N7, code review N6):** make `Bank.statement`
  raise a domain error (or a documented `ValueError`) for an aware bound with no UTC equivalent,
  and list it in its `Raises` section; the HTTP path is already safe through `UtcBound`.
- **Pin the HTTP check order and in-range edges (code review N2):** add a `200` case for
  `to=9999-12-31T23:59:59Z` next to the out-of-range test, and a test that `"-5.00"` sent to an
  unknown account gives `404 account_not_found`.
- **Naming in `StatementOut.from_domain` (code review N3):** rename the comprehension variable `t`
  to `transaction`.
- **Guide 09 snippet formatting (code review N4):** use two spaces before the inline comment in
  the "Query parameters as a model" snippet, matching `ruff format`.
- **Typing note (code review N1):** document in guide 06 §8 or 07 §6 that `parametrize` values are
  typed `Any`, so mypy does not check them against an annotated parameter.
- **Claude guide update:** document in `docs/claude-guide/` (05 or 06) the practice of grepping
  `docs/` for old names after a rename so guide snippets stay accurate, and the stacked-branch
  autopilot mode used for CRs 009 and 010.
- **Owner decisions Q1 and Q2:** confirm or change the transfer response shape and the existence
  check before locking; no owner reply recorded yet.
- **Rebase:** rebase `feature/010-api-money-and-statements` onto `main` after the earlier stacked
  PRs merge.
- `docs/project/architecture.md` was updated in this CR; no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator, via `/implement-cr` under the owner's autopilot instruction), 2026-12-13 10:03

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/010-api-money-and-statements` created from `feature/009-api-foundation` at `388991c` (`feat: add HTTP API foundation with client and account endpoints (CR-009)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/10-api-money-and-statements.md` to `request.md` (staged as a rename, 0 lines changed).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
  - `request.md` does not mention CR 16 (SQLite persistence, dropped by the owner); it depends on CR 06, 07, 08 and 09 and puts auth (CR 11) and idempotency (CR 12) out of scope.
- **Decisions:** Owner's autopilot instruction: the CR is stacked on the previous feature branch, because earlier CRs are not merged into `main` yet. All agent steps still run. The branch will need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 10:14

- **Outcome:** `plan.md` revision 1 written, status Draft; ready for plan review.
- **What happened:**
  - Five routes under `/api/v1`: `POST /accounts/{account_id}/deposits`, `POST /accounts/{account_id}/withdrawals`, `POST /transfers`, `GET /accounts/{account_id}/statement?from=&to=` and `GET /admin/balances` (open until CR 11).
  - New schemas: `MoneyIn` (reuses CR 09's `AmountIn`), `TransactionOut` (`id`, `account_id`, `type`, `amount`, `balance_after`, `timestamp`, `transfer_id`, `title`; leaves out `client_name`, `client_id` and `performed_by`, Q5), `TransferCreate`, `StatementQuery` / `StatementOut`, and `ClientBalancesOut` / `BalancesReportOut`. No new error codes; `api-errors.md` only gets its endpoint lists updated.
  - The only change outside `api/` is a private `Bank._require_accounts_exist(*account_ids)`, a read-only unit of work run before the locks in `_change_balance` and `transfer`, so unknown IDs no longer leave entries in the lock registry (Q2). Step 1 adjusts the iterator in `test_operation_on_another_account_does_not_wait_for_a_locked_account` to four units because of the extra yield point.
  - `StatementQuery` is a query model with `AwareDatetime` fields `start` / `end` aliased to `from` / `to`, `extra="forbid"` and a `from > to` model validator. A naive datetime, a bare date, non-datetime text, `from` after `to` and unknown query parameters all return `422 validation_error`; `from == to` is allowed (Q3, Q11). Response fields stay `start` / `end` (Q4).
  - Early checks named in the plan: step 5 first verifies that `Field(alias="from")` works on a FastAPI query model with `extra="forbid"` (fallback: two `Query(alias=...)` parameters plus a dependency that raises `RequestValidationError`, recorded as a deviation); the UTC `Z` suffix on serialized timestamps rests on Pydantic's own serialization tests and is pinned by a test (`timestamp == "2026-01-15T09:30:00Z"`).
- **Decisions:** Q1 to Q12 defaults, pre-approved under the owner's autopilot instruction. Two are flagged to the owner in the plan:
  - Q1: `POST /transfers` returns `201` with only the sender's `TRANSFER_OUT` as a `TransactionOut`, whose `transfer_id` meets the "transfer ID" AC; a test proves it matches the receiver's `TRANSFER_IN`. Returning both entries was rejected because it would show the sender the receiver's balance (decides CR 07 Q3).
  - Q2: the existence check before locking, which changes `Bank` (decides CR 06 Q4 / CR 07 follow-up 4). Cost: one extra read per operation; error order unchanged.
  - Others: `performed_by=SYSTEM_USER_ID` until CR 11 (Q10); no `Location` header (Q12).
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 10:21

- **Outcome:** Approved with changes: 1 Must fix, 2 Should fix, 8 Nice to know. The architect revises the plan to revision 2.
- **What happened:**
  - The reviewer checked the plan's risky claims with a throwaway prototype outside the repository (FastAPI 0.168.0, Pydantic 2.14.4, Python 3.14). Confirmed: the `from` / `to` aliases on the query model (OpenAPI lists `from` / `to`); `extra="forbid"` (`?form=` and `?start=` give 422 `extra_forbidden`); `AwareDatetime` gives 422 `timezone_aware` at `["query", "<name>"]`; the `from > to` validator gives `value_error` at `["query"]`; UTC timestamps serialize with `Z`; totals are keyed and ordered by `Currency`; the new lock test fails before the `Bank` change and passes after it; the four-unit `GatedUnitOfWork` iterator (plain, gated, plain, plain); mutations C, D and E fail the planned tests; `ruff` and `mypy --strict` are clean.
  - **Must fix 1:** a timezone-aware bound near year 1 or 9999 (for example `9999-12-31T23:59:59-01:00`) passes `AwareDatetime`, then `Bank._as_utc` raises `OverflowError` in `astimezone(UTC)`, giving `500 internal_error`. Fix (prototyped): a `type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]` that converts to UTC and turns `OverflowError` into `ValueError`, so it becomes a 422 at `["query", "from"]`. Add a parametrized test, a step 9 mutation (remove the `AfterValidator`), and a note in `api-errors.md`.
  - **Should fix 1:** the planned `funded_account` fixture duplicates `test_bank.py`'s `opened_account`. Move `opened_account` and `other_account` to `tests/conftest.py` unchanged, replace `test_bank.py`'s two inline closes with `close_in_storage`, and cite guide 07 §4, not §5.
  - **Should fix 2:** replace step 5's "check first" paragraph, its fallback, and the alias Risk with the verified facts. Add a `?start=` case to the unknown-query-parameter test.
  - Nice to know: why there are two units of work rather than one around the lock (snapshot isolation would read a stale balance); the gated iterator now depends on the number of units; query-string details (a repeated parameter uses the last value, an empty `?from=` is a 422); `propertyNames` in OpenAPI; the `UtcBound` alias becomes an OpenAPI component; notes for CR 11, 12 and 13; `Bank.statement` still raises `OverflowError` for Python callers; what the plan gets right.
- **Decisions:** None by the owner. The reviewer recommends no fallback for query aliases, because they are verified on the pinned versions and the tests would catch an upgrade that breaks them.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, not changed in this step)

### 4. Plan revision 2 (architect), 2026-12-13 10:26

- **Outcome:** `plan.md` revision 2 written; it addresses M1, S1, S2 and N1 to N7 from plan review 1.
- **What happened:**
  - **M1:** statement bounds become `type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]`. `_to_utc` converts to UTC and turns `OverflowError` into `ValueError`, so an aware bound with no UTC equivalent is `422 validation_error`, not a 500. New test `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error` and mutation G (remove the `AfterValidator`).
  - **S1:** `funded_account` dropped; `opened_account` and `other_account` move from `test_bank.py` to `tests/conftest.py`; `close_in_storage` replaces `test_bank.py`'s two inline closes; citation corrected to guide 07 §4.
  - **S2:** the step 5 "check first" paragraph, the fallback and the alias risk replaced by the facts verified in plan review 1; a `?start=` case added to the unknown-query-parameter test (and to mutation E).
  - N1 to N7 applied (two-units-of-work explanation, gated-test coupling, query-string details, `propertyNames`, `UtcBound` OpenAPI component, CR 11 / 12 / 13 notes, `Bank.statement` follow-up). Exact error `type`s pinned in the test plan.
- **Decisions:** The `OverflowError` is caught at the API edge, not in `Bank._as_utc` (alternative recorded as rejected in the plan). Design otherwise unchanged.
- **Artifacts:** [plan.md](plan.md) (revision 2, Revision history row 2)

### 5. Plan review 2 (python-reviewer), 2026-12-13 10:26

- **Outcome:** Approved with changes: 0 Must fix, 1 Should fix, 3 Nice to know. No further round needed.
- **What happened:**
  - Focused round: checked only whether revision 2 resolves plan review 1 and whether the changes add problems.
  - The round-1 prototype (outside the repository; FastAPI 0.168.0, Pydantic 2.14.4, Python 3.14) was updated to revision 2's `schemas/statements.py`; all 11 `UtcBound` query cases pass (out-of-range bounds give 422 `value_error` at `["query", "from"]` / `["query", "to"]`; `Z` boundary values give 200). mypy strict, ruff check / format and OpenAPI (`from` / `to` parameters, `UtcBound` component) are clean. Mutation G behaves as planned.
  - **Should fix 1:** moving `other_account` to `conftest.py` clashes with the unstored, sync `other_account` fixtures in `tests/test_account.py` and `tests/test_statement.py`; pytest's override rule keeps tests green but gives one name two meanings. Fix: rename the stored receiver to `opened_other_account` (34 occurrences in `test_bank.py`), or state the override explicitly. The reviewer notes this gap came from its own round-1 advice.
  - Nice to know: the string under `type UtcBound` is an attribute docstring; `AfterValidator` runs after the timezone check (so `_to_utc` never sees a naive datetime); mutation C now overlaps with G, harmlessly.
  - Resolution table: M1, S1 (apart from the clash), S2 and N1 to N7 resolved.
- **Decisions:** None by the owner.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 6. Plan revision 3 (orchestrator edit), 2026-12-13 10:26

- **Outcome:** `plan.md` revision 3; plan review 2's Should fix applied.
- **What happened:**
  - Step 1 now renames the stored receiver fixture to `opened_other_account` in `conftest.py` and `test_bank.py`, so `other_account` keeps its single meaning (unstored domain account).
  - Revision history row 3 added; it says wherever the plan mentions the moved `other_account`, read `opened_other_account`.
- **Decisions:** Rename chosen over the documented-override fallback. No design change, so no third review round (the reviewer said none is needed).
- **Artifacts:** [plan.md](plan.md) (Revision history row 3)

### 7. Plan approved (owner), 2026-12-13 10:26

- **Outcome:** Plan approved; implementation can start.
- **What happened:**
  - Pre-approved under the owner's autopilot instruction; no separate owner message for this step.
  - Two decisions are flagged to the owner in the thread: Q1 (`POST /transfers` returns only the sender's `TRANSFER_OUT`) and Q2 (existence check before locking, a change to `Bank`).
- **Decisions:** Plan revision 3 approved as written, including the Q1 and Q2 defaults. Any owner reply to the flagged Q1 / Q2 is not recorded yet.
- **Artifacts:** [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 8. Implementation (developer), 2026-12-13 10:34

- **Outcome:** All plan steps implemented test-first; checks green. Status stays In progress, pending code review.
- **What happened:**
  - Fixtures: `opened_account` and `opened_other_account` moved to `tests/conftest.py`; `close_in_storage` added and used in `test_bank.py`. `Bank._require_accounts_exist(*account_ids)` added and called before the locks in `_change_balance` and `transfer` (sender checked first); the gated-iterator test now uses 4 units (run 5 times, all green).
  - New routes: `POST /accounts/{account_id}/deposits` and `/withdrawals` (in `routes/accounts.py`), `POST /transfers` (`routes/transfers.py`), `GET /accounts/{account_id}/statement` with `StatementQuery` and `UtcBound`, and `GET /admin/balances` (`routes/admin.py`). New schemas: `transactions.py`, `transfers.py`, `statements.py`, `reports.py`, plus `MoneyIn` in `money.py`. Docs updated: `api-errors.md`, `architecture.md`, guides 07, 08 and 09.
  - Mutations A to G all failed the tests as predicted and were reverted (files byte-identical, checked with `cmp`). Mutation C also breaks the out-of-range bound cases, as plan review 2 predicted.
  - Results (as reported): 584 tests (+77), 100% coverage (1016 statements, 158 branches); `ruff check`, `ruff format --check`, `mypy` and `mypy --no-incremental` clean on 57 files; release guard passes; private-data grep clean.
  - `git diff --stat` (tracked files): 15 files, 784 insertions, 106 deletions, the largest being `tests/api/test_api_accounts.py` (385 lines changed) and `tests/test_bank.py` (152). Untracked new files: 2 modules under `routes/`, 4 under `schemas/`, and `tests/api/test_api_admin.py`, `tests/api/test_api_transfers.py` (578 lines across the 8 new files).
- **Decisions:** Deviations from the plan, as reported by the developer:
  1. The OpenAPI output was checked directly (the generated schema), not in the browser at `/docs`.
  2. The guide 07 text about where `opened_account` lives was corrected, since the fixture moved to `conftest.py`.
  3. Two extra accuracy edits, in `architecture.md` and `api-errors.md`, beyond the planned endpoint-list updates. Not recorded which sentences.
  4. Small test helpers not in the plan (`transfer_body`, `_AccountCall` lambdas) and one extra assert on the error `detail`.
  - Still open: `Bank.statement` raises `OverflowError` for direct Python callers with out-of-range aware bounds (the API edge now returns 422); left as a follow-up, as plan review 1 noted.
- **Artifacts:** [plan.md](plan.md); changed: `src/banking/bank.py`, `src/banking/api/main.py`, `src/banking/api/routes/accounts.py`, `src/banking/api/schemas/money.py`, `tests/conftest.py`, `tests/helpers.py`, `tests/test_bank.py`, `tests/api/test_api_accounts.py`, `tests/api/test_api_main.py`, `docs/project/api-errors.md`, `docs/project/architecture.md`, `docs/python-guide/07-testing.md`, `docs/python-guide/08-async.md`, `docs/python-guide/09-fastapi.md`; new: `src/banking/api/routes/admin.py`, `src/banking/api/routes/transfers.py`, `src/banking/api/schemas/reports.py`, `src/banking/api/schemas/statements.py`, `src/banking/api/schemas/transactions.py`, `src/banking/api/schemas/transfers.py`, `tests/api/test_api_admin.py`, `tests/api/test_api_transfers.py`

### 9. Code review 1 (python-reviewer), 2026-12-13 10:37

- **Outcome:** Verdict ready: 0 Must fix, 1 Should fix, 6 Nice to know.
- **What happened:**
  - Checks re-run by the reviewer: 584 passed, 100% coverage (1016 statements, 158 branches); `ruff check`, `ruff format --check` (64 files), `mypy` and `mypy --no-incremental` (57 files) clean; release guard passes; private-data grep clean.
  - A throwaway probe against the real app (outside the repository) confirmed the documented HTTP check order, the raw `+` in a query string giving 422, in-range edges giving 200, last-value-wins for repeated parameters, and an empty `bank._locks` after requests for unknown IDs. OpenAPI shows `from` / `to` as `$ref: UtcBound`.
  - All six acceptance criteria implemented and tested; the four declared deviations judged justified; no undeclared deviations.
  - **S1:** the guide 08 snippet of `test_concurrent_opposite_transfers_do_not_deadlock` still used `other_account` after the rename to `opened_other_account`.
  - Nice to know: N1 `_AccountCall` lambdas are not checked by mypy (parametrize values are `Any`); N2 HTTP check order and in-range edges are not pinned by a test; N3 `t` in `StatementOut.from_domain`; N4 inline-comment spacing in a guide 09 snippet; N5 the existence check is safe only because accounts are never deleted (no change); N6 `Bank.statement` `OverflowError` stays open.
- **Decisions:** None. N2 recorded as a follow-up.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Review fixes (orchestrator), 2026-12-13 10:37

- **Outcome:** S1 fixed; no developer round and no second code review.
- **What happened:**
  - `docs/python-guide/08-async.md`: the deadlock-test snippet now uses `opened_other_account` in the signature, the `pairs` tuple and the final assert, wrapped over several lines like the real test in `tests/test_bank.py` (checked in `git diff`).
  - `git diff --stat HEAD`: 16 tracked files, 793 insertions, 109 deletions (guide 08 now 19 lines changed); untracked new files unchanged (578 lines across 8 files).
- **Decisions:** Doc-only fix, so no developer round and no second review. N1 to N4 and N6 kept as follow-ups.
- **Artifacts:** `docs/python-guide/08-async.md`

### 11. Commit approved (owner), 2026-12-13 10:37

- **Outcome:** Commit approved under the owner's autopilot instruction; status Done.
- **What happened:**
  - Pre-approved under autopilot; no separate owner message for this step.
  - Commit message: `feat: add API endpoints for money operations, statements and reports (CR-010)` on `feature/010-api-money-and-statements`, stacked on `feature/009-api-foundation` (`388991c`).
  - Q1 (`POST /transfers` returns only the `TRANSFER_OUT`) and Q2 (existence check before locking) are reported to the owner.
- **Decisions:** Commit as is; the owner pushes and opens the PR. Any owner reply on Q1 / Q2 is not recorded.
- **Artifacts:** [notes.md](notes.md) summary sections filled in; [../README.md](../README.md) row 010 set to Done.
