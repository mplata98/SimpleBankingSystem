# Code review

> Reviewer: python-reviewer (code mode), round 1. Feature: CR-010, API for money operations,
> statements and reports. Compared against [plan.md](../plan.md) revision 3 (Approved) and
> [request.md](../request.md). Reviewed: the uncommitted working tree on
> `feature/010-api-money-and-statements` (`git diff` plus the untracked files under
> `src/banking/api/` and `tests/api/`).

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 584 passed; **100%** coverage (1016 statements, 158 branches, 0 missing) |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 64 files already formatted |
| `mypy` / `mypy --no-incremental` | Success: no issues found in 57 source files (both) |
| `python scripts/release_guard.py` | Passed |
| Private-data grep (changed and new files: local paths, emails, names, secrets, IPs, repository URL) | Clean. The only hits are pre-existing public links in guide 08 (CPython source) and guide 09 (`127.0.0.1:8000/docs`, the local dev server), on unchanged lines |

I also ran a throwaway probe against the real app (outside the repository, in the scratchpad), to
confirm behaviour that the docs state but no test pins:

- `"10.001"` sent to an unknown account gives `422 invalid_amount`; `"-5.00"` sent to an unknown
  account gives `404 account_not_found`; a transfer between the same unknown ID twice gives `422
  same_account_transfer`. This matches the "HTTP check order" paragraph in `architecture.md`.
- A raw `+` in `?from=2026-01-15T10:30:00+01:00` gives `422` (read as a space), as
  `api-errors.md` says.
- The in-range edges `9999-12-31T23:59:59Z` and `0001-01-01T00:00:00Z` give `200`.
- `?from=a&from=b` uses the last value; `?from=0` is 1970-01-01 UTC (plan Risks, N3).
- After all of these, including several requests for unknown IDs, `bank._locks` is empty.
- OpenAPI: the statement lists `from` / `to` query parameters as `$ref: UtcBound`; every new route
  lists the status codes of its documented errors; `totals` is `additionalProperties: MoneyOut`
  with `propertyNames: Currency`.

## Acceptance criteria

| Criterion | Implemented | Tested |
| --- | --- | --- |
| Deposits and withdrawals with `{"amount": "10.00", "currency": "USD"}` return the created transaction (201) | `routes/accounts.py` `deposit`, `withdraw`; `MoneyIn`; `TransactionOut` | `test_deposit_returns_201_with_the_transaction`, `test_withdraw_returns_201_with_the_transaction` (whole body except `id`), `test_money_operation_changes_the_balance`, `test_money_operation_is_performed_by_the_system_user` |
| `POST /transfers` returns the transfer ID (201), as the `TRANSFER_OUT` (Q1) | `routes/transfers.py`; `TransferCreate` | `test_transfer_returns_201_with_the_senders_transaction`, `test_transfer_id_links_to_the_receivers_entry`, `test_transfer_moves_money_between_the_accounts`, `test_transfer_without_title_has_null_title`, `test_transfer_response_shows_nothing_of_the_receiver` |
| `GET /accounts/{id}/statement?from=&to=` returns the statement | `get_statement`; `UtcBound`, `StatementQuery`, `StatementOut` | full history, after last transaction, other time zone, equal bounds |
| `GET /admin/balances` with per-currency totals | `routes/admin.py`; `ClientBalancesOut`, `BalancesReportOut` | empty report; exact JSON with EUR opened first and a client without accounts; key order checked separately |
| Every error from CR 06 to CR 08 returns the documented status and `code` (per error) | No new mapping needed (CR 09) | Every code listed in the plan's test plan has a test, per route and, where relevant, per side and per path |
| Request amounts only as strings with at most 2 decimals; responses as strings | `AmountIn` reused; `Money.parse` in the routes | malformed amount (number, text, exponent, Arabic-Indic digits), unknown field, `"10.001"` as `invalid_amount`, `"10"` padded to `"10.00"` |

All six criteria are implemented and tested. All ten plan steps were done, and the mutation
checks A to G were reported as run and reverted (notes.md, step 8).

## Must fix

None.

## Should fix

### S1. Guide 08 still shows the old fixture name `other_account`

- **Location:** `docs/python-guide/08-async.md`, lines 559 to 577, the
  `test_concurrent_opposite_transfers_do_not_deadlock` snippet ("The transfer test from
  `tests/test_bank.py` (shortened)").
- **What is wrong:** step 1 renamed the stored receiver fixture to `opened_other_account` and
  moved it to `conftest.py`. The real test in `tests/test_bank.py` now reads
  `opened_other_account` (and `pairs` is wrapped over several lines). The guide still quotes the
  old signature and body, so a reader who searches `test_bank.py` for `other_account` finds
  nothing, or finds the *unstored* `other_account` of `test_account.py` / `test_statement.py`,
  which is the very ambiguity plan review 2 S1 removed. The developer fixed the same kind of
  stale reference in guide 07 (deviation 2) but missed this one.
- **Standard:** `CLAUDE.md`, Documentation rules: "Explain concepts using this repo's real files",
  and "When you add a tool, convention or design decision, update the matching page".
- **Fix:**

  ```python
  async def test_concurrent_opposite_transfers_do_not_deadlock(
      bank: Bank, racing_bank: Bank, opened_account: Account, opened_other_account: Account
  ) -> None:
      pairs = (
          (opened_account.id, opened_other_account.id),
          (opened_other_account.id, opened_account.id),
      )
      ...
      assert (await bank.get_account(opened_other_account.id)).balance == usd("100.00")
  ```

  A shorter variable in the snippet only (for example `ann, ben`) would also be fine, as long as
  the parameter names match the real fixtures.
- **Why:** guide snippets that say "from `tests/test_bank.py`" are a promise that the code is
  there. Once a snippet drifts, the learner can't trust the others. A quick check after any rename
  is `grep -rn old_name docs/`.

## Nice to know

### N1. The `_AccountCall` annotation is documentation, not a check

- **Location:** `tests/test_bank.py`, `type _AccountCall = ...` and the four lambdas in
  `test_operation_on_unknown_account_leaves_no_lock_behind`.
- **Point:** the values in `@pytest.mark.parametrize` are typed `Any` by pytest's stubs, so mypy
  never checks the lambdas against `Callable[[Bank, UUID, UUID], Awaitable[Transaction]]`. The
  annotation on `call` is still worth it: it tells the reader the shape, and mypy checks how the
  test *body* uses `call`. A lambda that took the arguments in the wrong order would only be
  caught at run time. In Java terms, it is like a raw `List` in a JUnit `@MethodSource`: the
  compiler trusts you. No change needed. (`_` for the unused parameter is idiomatic.)

### N2. Two documented behaviours are verified but not pinned by a test

- **Location:** `docs/project/architecture.md`, "HTTP check order"; plan Design, "Facts verified
  in plan review 1" (the in-range edges return 200).
- **Point:** the probe above confirms both. The plan didn't ask for tests, and the domain tests
  already pin `Bank`'s order. If you want the HTTP docs to be guarded, two small cases would do:
  add `("to", "9999-12-31T23:59:59Z")` as a `200` case next to the out-of-range test (it shows
  that `_to_utc` rejects only what it must), and one test for `"-5.00"` to `UNKNOWN_ID` giving
  `404`. Optional; a candidate for a later CR's test pass.

### N3. A spelled-out name reads better than `t` in `StatementOut.from_domain`

- **Location:** `src/banking/api/schemas/statements.py`, line 78:
  `[TransactionOut.from_domain(t) for t in statement.transactions]`.
- **Point:** every other comprehension in these schemas uses a full name (`entry`, `account`,
  `currency, total`). `transaction` keeps that pattern and still fits in 100 characters:

  ```python
  transactions=[TransactionOut.from_domain(transaction) for transaction in statement.transactions],
  ```

  If `ruff format` wraps it, that is fine too. One-letter names are acceptable in a short
  comprehension (PEP 8 doesn't forbid them), so this is taste, not a rule.

### N4. Cosmetic: the comment spacing in guide 09's snippet

- **Location:** `docs/python-guide/09-fastapi.md`, the new "Query parameters as a model" snippet:
  `model_config = ConfigDict(extra="forbid")        # ?form=...`.
- **Point:** `ruff format` would put two spaces before an inline comment. Code in the guides is
  not formatted by the tools, so it drifts silently. Matching the formatter's style keeps snippets
  copy-paste clean.

### N5. What the existence check teaches (no change)

- `_require_accounts_exist` is a good example of a check-then-act (a TOCTOU pattern) that is
  *safe* only because of an invariant: accounts are never deleted. The docstring, the comment and
  `architecture.md` all state that invariant, which is exactly where a future CR (account deletion,
  or a database purge) would have to look. If such a CR ever comes, this method is the first thing
  to revisit.
- The two separate units of work (a short read-only one, then the locked one) are the right call
  for snapshot isolation, and the comment explains why in two lines. The gated test's four-unit
  iterator and its comment were updated to match (plan Risks, review N2).

### N6. Follow-up still open (from the plan, not this round)

- `Bank.statement` still raises `OverflowError` for a *Python* caller that passes an aware bound
  with no UTC equivalent, and its `Raises` section doesn't list it (plan, Notes for later CRs,
  review N7). The HTTP path is safe through `UtcBound`. It is recorded in notes.md step 8; keep it
  in the backlog.

## Standards check (summary)

- **Thin routes (09 §2, §3):** each route makes one `Bank` call; `Money.parse` is input
  conversion; no `HTTPException`; `from_domain` classmethods returning `Self`; `extra="forbid"` on
  every request model, including the query model.
- **Errors (09 §6):** no new codes, no new mappings; `problem_responses(...)` on every route with
  parameters or a body, `validation_error` included; `GET /admin/balances` correctly has none.
- **Money:** `Decimal` through `Money`; JSON amounts are strings in both directions.
- **Async (08 §5):** locks still taken in sorted order and around the commit; the registry is now
  bounded by the number of accounts; no blocking calls.
- **Typing (06 §8):** full hints, `type UtcBound = Annotated[...]`, `X | None`, no `Any`; mypy
  strict passes.
- **Tests (07):** fixtures shared through `conftest.py`, `close_in_storage` in `helpers.py`,
  parametrize instead of copies, Arrange / Act / Assert, behaviour names, no current-time asserts
  (fixed clock), the white-box `bank._locks` assert is explained in a comment as a stated
  exception.
- **Personal data:** `TransactionOut` leaves out `client_name` and `performed_by`, and a test
  pins the exact key set of the transfer response.

## Plan deviations

| # | Deviation | Verdict |
| --- | --- | --- |
| 1 | Step 7: the OpenAPI output was checked directly (the generated document), not by opening `/docs` in a browser. | **Justified.** `/docs` renders exactly `app.openapi()`, and the existing whole-document tests cover the new routes. I confirmed the `from` / `to` parameters, the `UtcBound` component and each route's status codes in the generated document. |
| 2 | Guide 07 (line 405): `opened_account` now said to live in `tests/conftest.py`, not `tests/test_bank.py`. | **Justified** (it follows from step 1). The same fix is still needed in guide 08 (S1). |
| 3 | Two extra accuracy edits: `architecture.md` (the "One unit of work per method" bullet now mentions the extra read-only block; the statement section says the API takes datetimes, not dates) and `api-errors.md` (`validation_error` "path or query parameters"; `invalid_amount` includes a deposit or transfer above the maximum; `invalid_transfer_title` "or send `null`"). | **Justified.** Each sentence would otherwise have been false or incomplete after this CR, and each matches the code and tests. |
| 4 | Small test helpers not in the plan: `transfer_body(...)` in `test_api_transfers.py`, the `_AccountCall` alias with lambdas in `test_bank.py`, the `MONEY_PATHS` mark, and extra `detail` assertions. | **Justified.** They remove copy-paste without hiding logic (guide 07 §6), and the extra assertions make the tests stricter. |

No undeclared deviations found: every row of the plan's "Changes by file" table matches the diff.

## Verdict

**ready.** No Must-fix items. All acceptance criteria are implemented and tested, and every check
is green at 100% coverage. S1 (the stale guide 08 snippet) is a small documentation fix, best
made before the commit so the guide matches the code.
