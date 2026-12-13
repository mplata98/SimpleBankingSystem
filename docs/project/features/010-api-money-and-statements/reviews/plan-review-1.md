# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `request.md` and `plan.md` revision 1.
> Checked against: the CR, `CLAUDE.md`, `docs/project/architecture.md`, `docs/project/api-errors.md`,
> `docs/python-guide/06`/`07`/`08`/`09`, the current code on `feature/010-api-money-and-statements`,
> and the later CRs in `docs/project/inbox/` (11 auth, 12 idempotency, 13 audit log, 14 closing,
> 15 hard close). CR 16 was dropped by the owner and is ignored.

## How the plan was verified

The risky claims were checked with a throwaway prototype: a copy of `src/` and `tests/` outside
the repository, run with the project's `.venv` (FastAPI **0.168.0**, Pydantic **2.14.4**,
Starlette 1.10.0, httpx 0.29.0, Python 3.14). The prototype implemented the plan's `Bank` change,
`MoneyIn`, `TransactionOut`, `TransferCreate`, `StatementQuery` / `StatementOut`,
`ClientBalancesOut` / `BalancesReportOut`, and the deposit, statement, transfer and admin routes
exactly as written in the plan. Results:

| Claim in the plan | Result |
| --- | --- |
| `Annotated[StatementQuery, Query()]` with `Field(alias="from")` / `alias="to"` works | **Confirmed.** `?from=...&to=...` fill `start` / `end`. OpenAPI shows query parameters named `from` and `to` with their descriptions; the route's `period` name never appears. The step 5 fallback is not needed. |
| `extra="forbid"` on the query model rejects unknown parameters | **Confirmed.** `?form=...` gives 422 with `loc ["query", "form"]`, `type extra_forbidden`. The field name also counts as unknown: `?start=...` gives 422 (`loc ["query", "start"]`). Mutation E (no `extra="forbid"`) returns **200** for `?form=`, so Q11 matters. |
| `AwareDatetime` rejects naive and date-only bounds with a field `loc` | **Confirmed.** `from=2026-01-15T09:30:00` and `from=2026-01-01` both give `loc ["query", "from"]`, `type timezone_aware`, msg `Input should have timezone info`. `from=yesterday` and `from=` (empty) give `datetime_from_date_parsing`. A raw `+01:00` (decoded as a space) gives `datetime_from_date_parsing`, as the Risks section says. |
| The `model_validator` error is a 422 `value_error` with a less specific `loc` | **Confirmed.** `loc ["query"]`, `type value_error`, msg `Value error, from must not be after to` (Pydantic adds the `Value error, ` prefix, so "message contains" is the right assertion). |
| UTC datetimes serialize with a trailing `Z` | **Confirmed.** `timestamp` is `"2026-01-15T09:30:00Z"`. A `from=2026-01-15T10:30:00+01:00` bound comes back as `"start": "2026-01-15T09:30:00Z"`. The Pydantic-parsed `TzInfo` objects pass the ledger's bound checks, and `Bank._as_utc` turns them into `datetime.UTC`. |
| `dict[Currency, MoneyOut]` serializes keyed by currency, in `Currency` order | **Confirmed.** `{"USD": {...}, "EUR": {...}}` even when the EUR account was opened first. An empty bank gives `{}`. OpenAPI: `additionalProperties: MoneyOut`, `propertyNames: $ref Currency` (valid OpenAPI 3.1 / JSON Schema 2020-12). |
| Existence check before locking leaves no lock entries | **Confirmed.** The new `test_operation_on_unknown_account_leaves_no_lock_behind` (deposit, withdraw, unknown sender, unknown receiver) is red on the current `bank.py` (all four cases) and green with the change. |
| `test_operation_on_another_account_does_not_wait_for_a_locked_account` needs a four-unit iterator: plain, gated, plain, plain | **Confirmed.** With the change and the old two-unit iterator it fails with `StopIteration` inside the deposit, as the plan says. With plain, gated, plain, plain it passes and still proves the point: the gate is the withdrawal's *locked* unit. All other `test_bank.py` tests pass unchanged, including the race, deadlock and write-counting atomicity tests (five repeated runs, 105 passed). |
| `"10.001"` → `invalid_amount`; `"-1.00"` from and to the same account → `same_account_transfer`; transfer 201 body shape | **Confirmed.** |
| Mutations C and D fail the planned tests | **Confirmed.** C (`datetime` instead of `AwareDatetime`): `ValueError: start must be timezone-aware`, re-raised into the test. D (no validator): `ValueError: start must not be after end`. |
| No new error codes; existing OpenAPI tests stay green | **Confirmed.** Full suite: only the CR 09 route-table test fails, as the plan expects (it renames and extends that test). `test_every_error_code_is_documented` passes. No `HTTPValidationError` appears in the document. |
| `ruff check`, `ruff format --check`, `mypy` (strict) | **Clean** on the prototype's `src/` and the changed `tests/test_bank.py` (mypy: no issues in 55 source files). |

One claim did **not** hold up: "bad statement bounds return `422 validation_error` before
`Bank` is called, so `Bank`'s errors never become 500s". See Must fix 1.

## Must fix

### 1. A valid, timezone-aware bound near year 1 or 9999 returns `500 internal_error`

- **Where:** plan.md, "`schemas/statements.py`" (lines ~207 to 225, `StatementQuery`), Q3 (line 75), Test plan row "Every error ...", Implementation step 5.
- **What is wrong:** `AwareDatetime` accepts `9999-12-31T23:59:59-01:00` and
  `0001-01-01T00:00:00+01:00`. Both are valid ISO 8601 and timezone-aware, but they have no UTC
  equivalent inside `datetime`'s range. `Bank.statement` calls `_as_utc(start)`, which does
  `bound.astimezone(UTC)` and raises **`OverflowError: date value out of range`**. Reproduced in the
  prototype for `from` and for `to`: all five cases answered `500 internal_error`, and the server logs
  a traceback. Anyone can trigger it with one unauthenticated `GET`. It breaks the plan's own goal for
  Q3 ("so `Bank`'s `TypeError` / `ValueError` ... never become 500s") and the CR 09 error contract
  (`internal_error` means a bug, not bad input; `docs/project/api-errors.md` §500).
- **Standard:** guide 09 §6 (map every client error to a 4xx problem; 500 only for bugs); the plan's
  Q3 and "Statement bounds" note from CR 08.
- **Fix:** normalise each bound to UTC in the schema, and turn the overflow into a `ValueError`, which
  Pydantic reports as a field error. Verified in the prototype: it gives
  `422 validation_error`, `loc ["query", "from"]`, `type value_error`. In-range edges such as
  `9999-12-31T23:59:59Z` still return 200, and ruff and mypy strict stay clean.

  ```python
  from datetime import UTC, datetime
  from typing import Annotated, Self

  from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator


  def _to_utc(moment: datetime) -> datetime:
      """Convert a bound to UTC here: out of range is then a 422, not an OverflowError (a 500)."""
      try:
          return moment.astimezone(UTC)
      except OverflowError:
          raise ValueError("must be a moment between the years 1 and 9999 in UTC") from None


  type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]


  class StatementQuery(BaseModel):
      ...
      start: UtcBound | None = Field(default=None, alias="from", description=...)
      end: UtcBound | None = Field(default=None, alias="to", description=...)
  ```

  Add a test, `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error`,
  parametrized over `from=0001-01-01T00:00:00+01:00` and `to=9999-12-31T23:59:59-01:00`, and add a
  mutation to step 9: remove the `AfterValidator`, and the new test must fail with `OverflowError`.
  Mention the range in `api-errors.md`'s `validation_error` examples.
- **Why:** Pydantic only turns `ValueError`, `AssertionError` and its own `PydanticCustomError` raised in
  a validator into validation errors. Any other exception, such as `OverflowError`, escapes as a bug
  ([Pydantic: raising validation errors](https://docs.pydantic.dev/latest/concepts/validators/#raising-validation-errors)).
  Converting at the edge also means `Bank` always gets UTC bounds, so its `_as_utc` becomes a no-op on
  the HTTP path, and `check_period_order` compares two UTC values. (`Bank.statement` still raises
  `OverflowError` for a *Python* caller that passes such a bound; see Nice to know 7.)

## Should fix

### 1. `funded_account` is a twin of `test_bank.py`'s `opened_account`; `close_in_storage` leaves two inline copies behind

- **Where:** plan.md "Test fixtures and helpers" (lines ~359 to 367), Changes by file rows for
  `tests/conftest.py` and `tests/helpers.py`.
- **What is wrong:** `funded_account` is defined exactly like the existing `opened_account` in
  `tests/test_bank.py` (line 607): Ann Smith, USD, `100.00`, opened through `bank`. Two fixtures with
  different names and the same meaning is the copy-paste the guide warns against, and a reader can't
  tell whether the difference in name means something. In the same way, `close_in_storage` is a good
  helper, but `test_bank.py` keeps its two inline copies (lines 764 to 767 and 1083 to 1086), so there
  would be three ways to do one thing. API transfer tests also need a receiver, and `test_bank.py`
  already has `other_account` (Ben Jones, USD, `100.00`); the plan doesn't say where the API's
  receiver comes from. Also, the plan cites "guide 07 §5" for shared fixtures; §5 is "Testing errors
  with `pytest.raises`", and the rule is in §4 ("Fixtures").
- **Standard:** 07-testing.md §4 ("DO put fixtures used by several files in `tests/conftest.py`"),
  §6 (no copy-paste).
- **Fix:** move `opened_account` (and `other_account`, if the transfer API tests use it) from
  `test_bank.py` to `tests/conftest.py` unchanged, and use them in the API tests. Replace the two
  inline closes in `test_bank.py` with `close_in_storage`. Update the Changes-by-file rows and the
  citation:

  > **`tests/conftest.py`:** `opened_account` and `other_account` move here from `test_bank.py`
  > unchanged, because the API tests use them too (guide 07 §4). **`tests/helpers.py`:**
  > `close_in_storage`, also used by `test_bank.py`'s two closed-account tests instead of their
  > inline copies.
- **Why:** pytest finds fixtures by name, so one name for one setup lets every test file read the same
  way. Moving a fixture to `conftest.py` changes no test, because it is looked up by name, not imported.

### 2. Replace the unverified "query model + alias" risk and the step 5 fallback with the verified facts

- **Where:** plan.md step 5 ("**Check first:** ..." at line 423, and the fallback), Risks "FastAPI
  query models and aliases" (line 593), Design note on the model-validator `loc`.
- **What is wrong:** the plan leaves the developer to verify the alias and, if it fails, to build a
  dependency that turns a `ValidationError` into a `RequestValidationError`. The prototype shows it
  works on the pinned versions, so the fallback is dead weight and a tempting detour. The plan is also
  vague about the facts the tests should pin.
- **Fix:** replace the "Check first" paragraph and the Risk with:

  > Verified in plan review on FastAPI 0.168.0 / Pydantic 2.14.4: the aliases work, OpenAPI lists
  > `from` / `to`, `?start=` and `?form=` are rejected as `extra_forbidden`, a naive or date-only
  > bound is `timezone_aware` at `["query", "<name>"]`, and the `from > to` error is `value_error` at
  > `["query"]` with msg `Value error, from must not be after to`. No fallback is planned; if a
  > FastAPI upgrade breaks this, the statement tests fail.

  Add `?start=...` as a case of `test_statement_with_unknown_query_parameter_returns_422_validation_error`.
  It pins that the parameter names are `from` / `to`, never the Python field names.
- **Why:** a plan should carry decisions, not open experiments, once they are settled. And pinning
  `?start=` stops a future `populate_by_name=True` (or Pydantic 2.11's `validate_by_name`) from
  quietly opening a second spelling of the API.

## Nice to know

1. **Why two units of work and not one around the lock (Q2).** It's tempting to open one unit of
   work, check the account, *then* take the lock and keep reading in the same unit. With the in-memory
   storage that would work. With a database at snapshot isolation (`REPEATABLE READ`, which
   architecture.md names), the snapshot starts at the first read, *before* the lock wait, so the locked
   section would read a stale balance, which is a lost update. The plan's shape is right: a short
   read-only unit, then the lock, then a fresh unit inside it. The check-then-act is safe only because
   the fact it checks can't become false ("accounts are never deleted"; CR 14 closes and CR 15
   anonymises, but both keep the ID). In Java terms, it is like a double-checked lookup that is safe
   only because the value is never removed. The plan states this; it is worth keeping word for word in
   architecture.md.
2. **The gated test's iterator is now tied to how many units each operation opens.** That's fine,
   and the plan updates the comment. If it changes again, a factory that hands out the gate only for
   the *n*-th unit (or `itertools.chain([plain, gated], iter(lambda: InMemoryUnitOfWork(storage), None))`)
   makes the count explicit in one place. Not needed now.
3. **Query-string details the prototype found, all acceptable:** a repeated parameter
   (`?from=a&from=b`) silently uses the **last** value (FastAPI's rule for scalar parameters); an empty
   `?from=` is a 422, not "no bound"; `?from=0` is 1970-01-01 UTC (already in Risks). One sentence in
   `api-errors.md` about the repeated parameter is enough.
4. **`propertyNames` in OpenAPI.** `dict[Currency, MoneyOut]` documents its keys with
   `propertyNames: {$ref: Currency}`, a JSON Schema 2020-12 keyword that OpenAPI 3.1 allows. Swagger UI
   shows it as a plain object, but the schema is precise. This is the Python counterpart of a
   `Map<Currency, MoneyDto>` in Java, and `StrEnum` keys serialize as their values.
5. **The PEP 695 `type` alias becomes an OpenAPI component.** With `type UtcBound = Annotated[...]`
   (Must fix 1), the `from` / `to` schemas become `$ref: UtcBound`, just as `AmountIn` is already a
   component. This is consistent and harmless; it is mentioned so nobody is surprised at `/docs`.
6. **Notes for later CRs, small additions:**
   - **CR 11:** the ownership check ("another customer's account → 404, identical to non-existent")
     fits naturally into the pre-lock lookup: the owner of an account never changes, so checking it
     there is as safe as the existence check, and a probe of foreign IDs then creates no lock entries
     either. Changing `_require_accounts_exist` to return the accounts it loaded would let CR 11 do
     that without a second read.
   - **CR 12:** the sentence "Since the existence check now runs before the lock, CR 12's per-key lock
     question (CR 06 note) doesn't change" is hard to follow. Suggested wording: "CR 06's open question
     (a per-key lock in the idempotency layer, or the key passed into `Bank`) stays open; Q2 doesn't
     affect it. The three money `POST`s return a plain `TransactionOut`, which is easy to store and
     replay."
   - **CR 13:** `GET /admin/audit-log` goes in the new `routes/admin.py`, and its `limit` / `offset`
     can use the same query-model pattern as `StatementQuery` (`extra="forbid"`, rules across fields in
     a `model_validator`).
7. **`Bank.statement` and extreme bounds for Python callers.** After Must fix 1 the HTTP path is safe,
   but `await bank.statement(id, start=datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))))` still
   raises `OverflowError`, which its docstring's `Raises` doesn't list. It is a programming error at
   that level, like the naive-bound `ValueError`, so a follow-up is enough (list it, or catch it in
   `_as_utc` and raise `ValueError`). The scribe can record it as a follow-up.
8. **What the plan gets right** (worth keeping in the notes as lessons):
   - Q1: returning only the `TRANSFER_OUT` keeps CR 07's privacy decision, and the reasoning about
     CR 11 (transfers to strangers) is exactly the kind of forward check a plan should do.
   - Q5: a response schema is an allow-list, so leaving out `client_name` and `performed_by` is a real
     guarantee that helps CR 11 and CR 15.
   - Q3 and Q11 put the cross-field rule in a `model_validator`, so routes still never raise HTTP
     errors themselves (guide 09 §6).
   - The amount split (schema checks the shape, domain checks the rules) is reused unchanged from
     CR 09, so `"10.001"` keeps the domain's `invalid_amount` message.
   - Mutation checks A to F are well chosen; the prototype confirmed C, D and E behave as described.
   - No private data, secrets or local paths in `request.md`, `plan.md`, `notes.md` or the backlog row.

## Completeness check (AC → tests)

| Acceptance criterion | Covered | Notes |
| --- | --- | --- |
| Deposits / withdrawals return the created transaction (201) | Yes | Full body pinned, including `timestamp == "2026-01-15T09:30:00Z"` (verified). |
| `POST /transfers` returns both transactions / the transfer ID (201) | Yes, with Q1's reading | Owner-facing callout is in place; `transfer_id` link to the `TRANSFER_IN` is tested. |
| `GET /accounts/{id}/statement?from=&to=` | Yes | Add the out-of-range test (Must fix 1) and `?start=` (Should fix 2). |
| `GET /admin/balances` with per-currency totals | Yes | Empty report and full report with `Currency` order (verified). |
| Every error from CR 06 to CR 08, one test each | Yes | All seven domain codes, per route; statement bounds as `validation_error`. |
| Amounts: strings in, at most 2 decimals; strings out | Yes | JSON number, Arabic-Indic digits, `"1e5"`, padding `"10"` → `"10.00"`. |

Architecture: respected. The domain, repositories and unit of work are untouched. The only service
change is the private, justified `_require_accounts_exist`, and routes stay one `Bank` call each.
Docs: `api-errors.md`, `architecture.md` and guides 07, 08 and 09 are all listed; no new pages, so no
footer or index changes.

## Verdict

**approved with changes**: fix Must fix 1 (normalise statement bounds to UTC in the schema, plus its
test and mutation) and the two Should-fix items, then the plan is ready for the owner.
