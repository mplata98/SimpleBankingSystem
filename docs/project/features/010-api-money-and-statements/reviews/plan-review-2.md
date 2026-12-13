# Plan review

> Reviewer: python-reviewer agent, plan mode, round 2 (focused). Reviewed: `plan.md` revision 2
> against [plan review 1](plan-review-1.md). Scope: (1) does revision 2 resolve M1, S1, S2 and the
> Nice-to-know items, and (2) do the changes introduce new problems. The rest of the plan was
> approved in round 1 and was not re-reviewed.

## How revision 2 was verified

The round-1 prototype (a throwaway copy of `src/` and `tests/` outside the repository, run with the
project's `.venv`: FastAPI 0.168.0, Pydantic 2.14.4, Python 3.14) was brought in line with
revision 2's `schemas/statements.py`. That includes the docstring under the `type UtcBound`
statement. Then a parametrized API test was run against `GET /api/v1/accounts/{id}/statement`:

| Query | Status | Error `loc` / `type` (or response) |
| --- | --- | --- |
| `from=0001-01-01T00:00:00+01:00` | 422 | `["query", "from"]`, `value_error`, msg `Value error, must be a moment between the years 1 and 9999 in UTC` |
| `to=9999-12-31T23:59:59-01:00` | 422 | `["query", "to"]`, `value_error` |
| `to=9999-12-31T23:59:59Z` | 200 | `end == "9999-12-31T23:59:59Z"` |
| `from=0001-01-01T00:00:00Z` | 200 | `start == "0001-01-01T00:00:00Z"` |
| `from=2026-01-01` / `from=2026-01-01T00:00:00` | 422 | `["query", "from"]`, `timezone_aware` |
| `from=` (empty) / `from=yesterday` | 422 | `["query", "from"]`, `datetime_from_date_parsing` |
| `start=2026-01-01T00:00:00Z` | 422 | `["query", "start"]`, `extra_forbidden` |
| `from=2026-02-01...Z&to=2026-01-01...Z` | 422 | `["query"]`, `value_error`, msg `Value error, from must not be after to` |
| `from=2026-01-15T10:30:00+01:00` (httpx `params=`) | 200 | `start == "2026-01-15T09:30:00Z"` |

All 11 cases pass. The other checks:

- **mypy strict** on `schemas/statements.py` and `routes/accounts.py`: no issues.
  `UtcBound | None` (a PEP 695 alias in a union) and the `AfterValidator` signature
  `(datetime) -> datetime` type-check cleanly.
- **ruff check** and **ruff format --check**: clean, including the string literal used as a
  docstring under the `type` statement.
- **OpenAPI:** the parameters are named `from` / `to`, each `anyOf: [{$ref: UtcBound}, {type: null}]`
  with its description. The `UtcBound` component is `{"type": "string", "format": "date-time"}`,
  as N5 predicted.
- **Mutation G** (`type UtcBound = AwareDatetime`, without the `AfterValidator`): both
  out-of-range cases fail with `OverflowError: date value out of range` from `bank.py`, raised
  into the test. The in-range case still passes. Mutation G behaves as the plan says.

Every fact in the plan's "Facts verified in plan review 1" bullet matches what the prototype
produced.

## Must fix

None.

## Should fix

### 1. Moving `other_account` to `tests/conftest.py` gives one fixture name two meanings (new in revision 2)

- **Where:** plan.md "Test fixtures and helpers (plan review 1, S1)", the `tests/conftest.py` and
  `tests/test_bank.py` rows in Changes by file, Implementation step 1 ("This is a pure refactor").
- **What is wrong:** `other_account` is already a fixture in **two other test modules**, and there
  it means something different:
  - `tests/test_account.py:437` and `tests/test_statement.py:27`: a **sync, unstored** domain
    `Account` of `other_client`, built with `Account.open(..., clock=fixed_clock)`. It is the
    partner of conftest's unstored `account`.
  - `tests/test_bank.py:935` (the one being moved): an **async, stored** account opened through
    `bank`.

  After the move, pytest's override rule (a fixture defined in a test module wins over one in
  `conftest.py`) keeps every test green, so step 1 really stays green. But `other_account` in
  `conftest.py` would then mean "stored, through `bank`", and two modules would silently redefine
  it as "unstored domain object". A reader of `test_account.py` who looks in `conftest.py` first
  finds the wrong definition. That is the "same name, different meaning" ambiguity S1 set out to
  remove. Plan review 1 recommended moving `other_account` without checking for this clash, so
  this is the reviewer's gap, carried into revision 2 in good faith.

  `opened_account` has no clash: it is defined only in `test_bank.py`. It also fits the existing
  naming in `conftest.py`, where `account` is unstored and `opened_account` is stored through
  `bank`.
- **Standard:** 07-testing.md §4 (shared fixtures in `conftest.py`, so a fixture's name tells
  the reader what it is) and the point of S1 (one name for one setup).
- **Fix:** move `opened_account` as planned. Give the stored receiver its own name in the same
  `opened_` family, and rename it in `test_bank.py` (34 occurrences, a mechanical rename in the
  same pure-refactor step):

  > **`tests/conftest.py`:** `opened_account` (Ann Smith, USD, `100.00`) and
  > `opened_other_account` (Ben Jones, USD, `100.00`), both opened through `bank`, move here from
  > `test_bank.py`. `opened_other_account` is `test_bank.py`'s `other_account`, renamed, because
  > `test_account.py` and `test_statement.py` already use `other_account` for an *unstored*
  > domain account. In `conftest.py`, the `opened_` prefix means "stored through `bank`",
  > matching `account` / `opened_account`.

  If the owner prefers not to touch the 34 references, the acceptable fallback is to keep the
  name. In that case the plan must say so explicitly, and the conftest docstring must say "stored
  through `bank`; `test_account.py` and `test_statement.py` override it with an unstored domain
  account". Silent shadowing is the only option that isn't acceptable.
- **Why:** pytest resolves fixtures by name, from the closest scope outward
  ([pytest: overriding fixtures on various levels](https://docs.pytest.org/en/stable/how-to/fixtures.html#overriding-fixtures-on-various-levels)).
  Overriding is meant for deliberately specialising a fixture, not for two unrelated setups that
  happen to share a name. In Java terms, it is like a subclass field hiding a superclass field
  with a different type: it compiles, and it misleads.

## Nice to know

1. **Why the docstring under `type UtcBound` is fine.** Python has no docstring slot for a
   `type` statement. The string literal right after it is an "attribute docstring" (PEP 257,
   PEP 224 style). The interpreter ignores it, but Sphinx and IDEs show it, and ruff doesn't flag
   it. The project already uses the same style for `LATER` in `tests/test_statement.py`.
2. **The `AfterValidator` runs after the timezone check.** `Annotated[AwareDatetime, AfterValidator(f)]`
   runs Pydantic's own parsing and `timezone_aware` check first, and only then `f`. So `_to_utc`
   never sees a naive datetime, and `astimezone(UTC)` never has to guess a local zone. A
   `BeforeValidator` would get the raw string instead. That is why "After" is the right choice
   here.
3. **Mutation C now overlaps with mutation G.** Replacing `UtcBound` with `datetime` (C) also
   removes the UTC conversion, so the out-of-range test fails under C as well, besides the
   naive-bound test the plan names. That's harmless: each mutation still has the specific test
   it targets.

## Resolution of plan review 1

| Item | Resolved | Where in revision 2 |
| --- | --- | --- |
| **M1** out-of-range aware bound → 500 | **Yes** | `_to_utc` / `type UtcBound` in Design, Q3, Understanding, Reasoning, Alternatives (including "catch in `Bank._as_utc`", rejected with a sound reason), the `api-errors.md` row, the test `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error` (both bounds, `loc` and `type` pinned), mutation G, and the guide 09 row (why only `ValueError` / `AssertionError` become validation errors). Verified in the prototype. |
| **S1** twin fixture, inline closes | **Yes**, with one new issue | `funded_account` dropped; `opened_account` moved; `close_in_storage` replaces both inline closes (`test_bank.py` lines 764 to 767 and 1083 to 1086); citation corrected to §4; step 1 starts with the refactor. Moving `other_account` collides with two existing fixtures (Should fix 1). |
| **S2** unverified alias risk and fallback | **Yes** | "Check first" and the fallback removed; the Design bullet and Risks state the verified facts (all re-confirmed above); `?start=` is in the unknown-parameter test, in mutation E, and explained in Q11 and the test details. |
| N1 two units of work | Yes | Design, Reasoning, Alternatives, and the `architecture.md` row ("word for word"). |
| N2 gated-test coupling | Yes | Risks. |
| N3 query-string details | Yes | Risks and the `api-errors.md` row (repeated and empty parameters, `%2B`). |
| N4 `propertyNames` | Yes | Reports section. |
| N5 `UtcBound` component | Yes | Design bullet and step 7 (`/docs` check). Confirmed in OpenAPI. |
| N6 CR 11 / 12 / 13 notes | Yes | Notes for later CRs, with the suggested CR 12 wording. |
| N7 `Bank.statement` and Python callers | Yes | Follow-up in Notes for later CRs. |
| N8 lessons | n/a | Nothing to act on. |

No new problems in the other revision 2 changes. Exact error types are pinned and match the
prototype. `check_period_order` now compares two UTC values. The Revision history row is accurate.
No secrets, private data or local paths appear in `plan.md`, `request.md` or `notes.md`.

## Verdict

**approved with changes**: one Should fix (rename the stored receiver to `opened_other_account`
when it moves to `conftest.py`, or state the override explicitly). It is a one-paragraph plan
edit, and no further review round is needed. M1, S1 (apart from that clash) and S2 are resolved,
and every N item is applied.
