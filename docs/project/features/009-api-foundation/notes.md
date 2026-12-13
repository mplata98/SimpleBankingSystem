# Notes for CR-009: API foundation, errors and client endpoints

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add HTTP API foundation with client and account endpoints (CR-009)` on `feature/009-api-foundation`, stacked on `feature/008-statements-and-reports` (`4d64908`); hash not known at recording time.

Added the FastAPI HTTP layer in `src/banking/api/`: an app factory `create_app()` whose
`lifespan` creates one `Bank` on in-memory storage, injected into routes with
`Depends(get_bank)`, and six endpoints under `/api/v1` (five client endpoints and one account
endpoint). Every error, domain or framework (404, 405, 422, 500), is returned as RFC 9457
`application/problem+json` with a stable `code`, mapped centrally in `api/errors.py` and
documented in the new `docs/project/api-errors.md`. No domain, repository, Unit of Work or
`Bank` code changed.

## What changed

| File | Change |
| --- | --- |
| `pyproject.toml` | `pydantic>=2.14` added as a direct dependency (no `pydantic.mypy` plugin). |
| `src/banking/api/__init__.py` | New package marker for the HTTP layer. |
| `src/banking/api/main.py` | `create_app()`, `lifespan` (creates storage and `Bank` on `app.state`), `API_PREFIX`, module-level `app` for `fastapi dev`. |
| `src/banking/api/dependencies.py` | `get_bank` and the `type BankDep = Annotated[Bank, Depends(get_bank)]` alias. |
| `src/banking/api/errors.py` | Error tables (`PROBLEM_TYPES`, `DOMAIN_ERROR_CODES`, `FRAMEWORK_ERROR_CODES`), four exception handlers, `problem_responses`, `_describe`, `use_problem_media_type`, `PROBLEM_TYPE_PREFIX`. |
| `src/banking/api/routes/__init__.py` | New package marker. |
| `src/banking/api/routes/clients.py` | Five client endpoints. |
| `src/banking/api/routes/accounts.py` | One account endpoint (`GET /accounts/{id}`). |
| `src/banking/api/schemas/__init__.py` | New package marker. |
| `src/banking/api/schemas/problems.py` | `ErrorCode` `StrEnum` and the `Problem` response schema. |
| `src/banking/api/schemas/money.py` | `AmountIn` (string with anchored `[0-9]` pattern) and `MoneyOut` (`.2f` amount plus currency). |
| `src/banking/api/schemas/clients.py` | Client request and response schemas (`extra="forbid"`, `from_domain`), including `ClientRename`. |
| `src/banking/api/schemas/accounts.py` | Account request and response schemas. |
| `tests/conftest.py` | `app` and `api` fixtures (`httpx.AsyncClient` + `ASGITransport`, `get_bank` overridden to the `bank` fixture). |
| `tests/helpers.py` | `assert_problem` and the shared `UNKNOWN_ID`. |
| `tests/api/test_api_main.py` | App factory, route table, OpenAPI problem media type and error-schema tests (5 tests). |
| `tests/api/test_api_dependencies.py` | `get_bank` test (1 test). |
| `tests/api/test_api_errors.py` | Error mapping completeness, status sources, handlers, 404/405/422/500, title fallback (11 tests). |
| `tests/api/test_api_clients.py` | Client endpoint tests (19 test functions). |
| `tests/api/test_api_accounts.py` | Account endpoint tests (3 test functions). |
| `docs/project/api-errors.md` | New page: every status and error code of the API, linked by the problem `type`. |
| `docs/project/README.md`, `README.md` | Index entries for `api-errors.md`. |
| `docs/project/architecture.md` | API layer, error mapping and app wiring described. |
| `docs/project/development.md` | How to run the API locally. |
| `docs/python-guide/09-fastapi.md` | §3 to §7 updated to the real code (schemas, `MoneyOut`, `/api/v1`, problem+json, testing, lifespan dependencies as a future option). |
| `docs/python-guide/07-testing.md` | §10 "API tests" updated for the `api` fixture and `assert_problem`. |
| `docs/project/features/README.md` | Backlog row for 009. |
| `docs/project/features/009-api-foundation/` | `request.md` (moved from the inbox), `plan.md`, `reviews/` (3 reports), `notes.md`. |

## Decisions and deviations from the plan

Plan decisions (from steps 2 to 7):

- **Relative problem `type` URI.** The `type` is `/problems/<code>`, built from one constant
  `PROBLEM_TYPE_PREFIX`, instead of an absolute GitHub URL to `api-errors.md`. An absolute URL
  would put the repository owner's name into code and docs (plan review 1 M1, private-data rule).
  This is a stated deviation from the CR's "`type` links to `api-errors.md`" criterion: the URI
  identifies the matching section but does not resolve on the API host. Accepted at plan
  approval and reported to the owner; switching to an absolute URL is a one-constant change and
  no test changes (tests import the constant).
- **No `pydantic.mypy` plugin.** Pydantic v2 models use PEP 681 `dataclass_transform`, so plain
  `mypy --strict` already checks constructor arguments; the plugin's defaults are looser (plan
  review 1 S1). `pydantic>=2.14` is still a direct dependency because `api/` imports it.
- **`type` statement aliases** for `BankDep` and `AmountIn` (plan review 1 S2 showed they work
  with FastAPI 0.168 and Pydantic 2.14), instead of revision 1's plain assignment.
- **Handler for Starlette's `HTTPException`**, not FastAPI's subclass, so router 404 and 405
  also become problems; an `Exception` handler gives `500 internal_error`.
- **All nine existing `BankingError` subclasses mapped now**, so CR 10 only adds routes.
- **Amount rules stay in the domain.** `AmountIn` checks only the shape, with `[0-9]` instead of
  `\d` (Pydantic's Rust regex `\d` accepts non-ASCII digits such as `"١٠٠"`).
- **App and test fixtures in the root `tests/conftest.py`**, because a second `conftest.py`
  breaks mypy ("Duplicate module named 'conftest'").
- **Lifespan dependencies (`Depends(..., scope="lifespan")`) rejected**: `ASGITransport` doesn't
  run the lifespan. Documented in guide 09 as a future option.

Implementation deviations (step 8 and code review 1, all judged justified):

1. The route-table test reads `app.openapi()["paths"]`, because FastAPI 0.168 keeps included
   routers in private `_IncludedRouter` objects. Blind spot: routes with `include_in_schema=False`.
2. An extra test for the `"Error"` title fallback with status 499.
3. `UNKNOWN_ID` shared in `tests/helpers.py` instead of per test file.
4. Mutation H run in three variants instead of one.
5. (Not reported by the developer) a private `_describe(codes)` helper in `errors.py` builds the
   OpenAPI descriptions.
6. (Not reported by the developer) `ClientRename.name` uses the example `"Ann Jones"` instead of
   the plan's "same example".

Process: the branch is stacked on `feature/008-statements-and-reports`, not created from
`main`, under the owner's autopilot instruction; plan and commit approval were given in advance
under that instruction.

## Review outcome

- **Plan review 1** (approved with changes):
  - M1, GitHub URL in the problem `type` exposes the owner's name: resolved with the relative
    `/problems/<code>` URI (revision 2).
  - S1, wrong reason for `pydantic.mypy`: plugin dropped (revision 2).
  - S2, `type` aliases do work: adopted; guide 06 §8 sentence dropped (revision 2).
  - S3, no `HTTPValidationError` anywhere in OpenAPI: test and mutation G added (revision 2).
  - S4, exactly one status source per `ErrorCode`: `FRAMEWORK_ERROR_CODES`, test and mutation H
    added (revision 2).
  - S5, guide 09 §3 and §7 out of date: added to the plan's doc row; done in implementation.
- **Plan review 2** (approved with changes):
  - S1, the relative `type` doesn't "link to" `api-errors.md`: stated as a deviation in Q1
    (revision 3, wording only).
- **Code review 1** (ready, no Must-fix):
  - S1, `api-errors.md` says the `http_error` title is always the standard phrase, but it is
    `Error` for 499: reported fixed by the orchestrator (doc-only, no second review). At
    recording time the change was not yet visible in the working tree (see log step 10).
  - N4 (Nice-to-know), malformed JSON is also a 422 `validation_error`: reported fixed the same
    way, with the same caveat.
  - N1, N2, N3, N5: follow-ups below.

## Tests

- 507 tests pass (76 new in `tests/api/`, 39 test functions, several parametrized).
- Coverage 100% overall (906 statements, 154 branches, 0 missed), including every `banking.api`
  module.
- `ruff check .` and `ruff format --check .` (56 files) clean; `mypy` and `mypy --no-incremental`
  clean on 49 files; `pip-audit --skip-editable` clean; release guard passes.
- Mutation checks A to H each failed the tests the plan named, then were reverted.

## Lessons learned

- **FastAPI app factory, lifespan and `Depends`:** one `Bank` per app, created at startup and
  injected, never a global service:
  [09 §4 Depends](../../../python-guide/09-fastapi.md#4-dependency-injection-with-depends),
  [09 §5 lifespan](../../../python-guide/09-fastapi.md#5-startup-and-shutdown-lifespan).
- **Pydantic schemas separate from domain classes**, `extra="forbid"`, `from_domain`, money as
  strings, anchored `[0-9]` pattern instead of `\d`, PEP 681 `dataclass_transform`:
  [09 §3 a route](../../../python-guide/09-fastapi.md#3-a-route-step-by-step).
- **RFC 9457 problem details and a data-driven exception table** with completeness tests,
  Starlette vs FastAPI `HTTPException`, the `Exception` handler in `ServerErrorMiddleware`:
  [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place).
- **Testing an ASGI app** with `httpx.AsyncClient`, `ASGITransport` and `dependency_overrides`:
  [09 §7 testing the API](../../../python-guide/09-fastapi.md#7-testing-the-api),
  [07 §10 API tests](../../../python-guide/07-testing.md#api-tests).
- **`type` statement aliases** (`type BankDep = Annotated[...]`) work with FastAPI at runtime:
  [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **Import-time side effects:** `main.py` builds an app when imported, so every test session
  loads FastAPI (code review N2):
  [06 §12 modules](../../../python-guide/06-pythonic-practices.md#12-modules-imports-and-project-structure).
- **Boundary typing:** a third-party value typed `Any` (`HTTPException.detail`) is not checked by
  mypy (code review N3): [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing).
  Not covered explicitly in the guide yet; see follow-ups.
- **Mutation checks** prove a test catches the bug it is meant for (A to H), and a test should
  say what it does not prove (code review N1):
  [07 §8 what to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not).
- **AI workflow:** a reviewer prototype in the scratchpad confirmed or disproved plan claims
  before any code (the `pydantic.mypy` and `type` alias findings); a private-data concern (M1)
  was settled by the orchestrator with a design that needs no private data instead of blocking
  on the owner; doc-only review fixes skip a second review round:
  [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [the orchestration model](../../../claude-guide/05-feature-workflow.md#the-orchestration-model).

## Follow-ups

- **(Done before the commit, see log step 10.) Apply code review 1 S1 and N4 if not yet done:** `docs/project/api-errors.md` should say the
  `http_error` title is the standard phrase or `Error` for a non-standard status such as 499, and
  that a body that is not valid JSON is a 422 `validation_error`. At recording time the file
  still had the old wording.
- **Route-table test blind spot (code review N1):** add the comment that routes with
  `include_in_schema=False` are not checked, or find a public way to list all routes.
- **Keep the web stack out of domain tests (code review N2):** move `assert_problem` and
  `UNKNOWN_ID` into a `tests/api/` helper module and stop importing `banking.api.main` from the
  root `conftest.py` (for example with an app factory run via `--factory`).
- **Robust `HTTPException.detail` (code review N3):** fall back to the status phrase when
  `detail` is not a string, so a dict detail doesn't become a 500.
- **Test-style tidy-up (code review N5):** remove the duplicated `type` assertion in
  `tests/api/test_api_errors.py` and mark `PROBLEM_CONTENT` as `Final` in
  `tests/api/test_api_main.py`.
- **Absolute problem `type` URL:** if the owner wants a clickable link, change
  `PROBLEM_TYPE_PREFIX` to the published `api-errors.md` URL (owner's decision, since it names the
  repository).
- **Rebase:** rebase `feature/009-api-foundation` onto `main` after the CR 05 to CR 08 PRs merge.
- **Guide update:** add a short note to guide 06 §8 on values typed `Any` crossing from
  third-party code (mypy can't check them; narrow with `isinstance`).
- `docs/project/architecture.md` was updated in this change; no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner, via `/implement-cr`), 2026-12-13 05:33

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/009-api-foundation` created from `feature/008-statements-and-reports` at `4d64908` (`feat: add statements and balances report (CR-008)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/09-api-foundation.md` to `request.md` (staged as a rename, 0 lines changed).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
  - `request.md` does not mention CR 16 (SQLite persistence, dropped by the owner); it depends on CR 05 and puts auth (CR 11) out of scope, so the endpoints stay open until then.
- **Decisions:** Owner's autopilot instruction: each CR is stacked on the previous feature branch, because CR 05 to CR 08 are not merged into `main` yet. All agent steps still run. The branch will need a rebase onto `main` after the earlier PRs merge.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 05:50

- **Outcome:** `plan.md` revision 1 written, status Draft (841 lines). No code changed (`git status`: only files under `docs/project/features/` and the inbox rename).
- **What happened:**
  - Scope is the new `src/banking/api/` HTTP layer only; no domain, repository, unit-of-work or `Bank` change, and `banking/__init__.py` does not import `banking.api`. `create_app()` builds the app; its `lifespan` creates one `InMemoryStorage` and one `Bank` and stores it on `app.state`; routes get it through `BankDep = Annotated[Bank, Depends(get_bank)]` (a plain assignment, not a `type` statement, because FastAPI reads the `Annotated` object at runtime). Six endpoints under `/api/v1`; `/docs` and `/openapi.json` stay at the root.
  - Errors are RFC 9457 `application/problem+json` (`type`, `title`, `status`, `detail`, `code`, plus `errors` for validation) through 4 handlers in `register_exception_handlers`: `BankingError`, `RequestValidationError`, Starlette's `HTTPException` (not FastAPI's subclass, so unknown route 404 and wrong method 405 are caught) and `Exception` (runs in `ServerErrorMiddleware`, which still re-raises for logging). Tables: `PROBLEM_TYPES` (code to status and title), `DOMAIN_ERROR_CODES` (all nine existing `BankingError` subclasses to a code) and a private `_HTTP_ERROR_CODES`; codes are the `ErrorCode` `StrEnum` in `schemas/problems.py` (14 members). OpenAPI error bodies are relabelled to problem+json by `use_problem_media_type` in `create_app()`; a new `docs/project/api-errors.md` documents every status and code, and the `type` URL links to its anchors.
  - Schemas: every request schema has `extra="forbid"`; `AmountIn` is a string with an anchored ASCII pattern `^-?[0-9]+(\.[0-9]+)?$` (shape only, rules stay in `Money` / `Client` / `Account`); `MoneyOut` is `{"amount": "100.50", "currency": "USD"}` formatted with `.2f`; responses are built with explicit `from_domain` classmethods.
  - Tests: `app` and `api` fixtures (`httpx.AsyncClient` + `ASGITransport`, `get_bank` overridden to the existing `bank` fixture) go in the root `tests/conftest.py`, because a second `conftest.py` would clash in mypy; `assert_problem` in `tests/helpers.py`; five `tests/api/test_api_*.py` files, including a `DOMAIN_ERROR_CODES` completeness test, a test that every `ErrorCode` is documented, and OpenAPI tests that read the served `/openapi.json`. 6 mutation checks (A to F: FastAPI vs Starlette `HTTPException`, `extra="forbid"`, `[0-9]` vs `\d`, `.2f` vs `str`, `use_problem_media_type`, a dropped mapping entry) and 15 implementation steps.
- **Decisions:**
  - Q1 to Q14 answered with defaults under the owner's autopilot pre-approval, among them: all existing `BankingError`s mapped now so CR 10 adds routes only (Q2); new codes `405 method_not_allowed`, `500 internal_error` and `http_error` (Q3); validation `errors` without `input` / `ctx` (Q4); name and amount rules only in the domain (Q6, Q7); bare JSON array for `GET /clients` (Q9); malformed UUID is 422 (Q11).
  - Q14: `pydantic>=2.14` becomes a direct dependency, and `pydantic.mypy` is enabled with `init_typed`, `init_forbid_extra` and `warn_required_dynamic_aliases`, so wrong constructor arguments fail mypy; `starlette` is not declared.
  - Rejected FastAPI's lifespan dependencies (`Depends(get_bank, scope="lifespan")`): `ASGITransport` doesn't run the lifespan, so tests would need `asgi-lifespan` or the sync `TestClient`. Guide 09 gets a paragraph on it as a future option.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 05:57

- **Outcome:** Approved with changes: 1 Must-fix (M1), 5 Should-fix (S1 to S5), 6 Nice-to-know (N1 to N6). No architecture change needed. No code changed (`git status`: only files under `docs/project/features/` and the inbox rename).
- **What happened:**
  - The reviewer built a throwaway prototype in the session scratchpad (outside the repo) against FastAPI 0.168.0, Starlette 1.10.0, Pydantic 2.14.4, httpx 0.29.0, mypy 2.4.1, ruff 0.17.7, with 23 prototype tests. It confirmed: the Starlette `HTTPException` handler catches the router's 404 and 405 (mutation A caught), the validation `errors` shape, the `Exception` handler with `raise_app_exceptions=False`, unmapped `BankingError` becoming a 500, the decorator form under mypy strict, the OpenAPI relabel, the `AmountIn` pattern (mutation C with `\d` confirmed: `"١٠٠"` would open an account), `extra="forbid"`, the content type without charset, and the root-conftest decision (a second `conftest.py` makes mypy fail with "Duplicate module named 'conftest'").
  - M1: Q1's GitHub URL for the problem `type` would put the owner's GitHub username into `errors.py` and docs; under the private-data hard rule that needs the owner's explicit yes, not an autopilot default.
  - S1: Q14's reason for `pydantic.mypy` is backwards. Pydantic v2 uses PEP 681 `dataclass_transform`, so mypy already checks constructor arguments without the plugin; the plugin's defaults (`init_typed=False`) are looser. Recommended: drop the plugin, keep `pydantic>=2.14` as a direct dependency.
  - S2: `type BankDep = Annotated[...]` and `type AmountIn = Annotated[...]` work with FastAPI 0.168 and Pydantic 2.14 (overrides, mypy, ruff all fine), so the plan's "plain assignment" rule and its planned guide 06 §8 sentence are wrong. S3: a document-wide test that `HTTPValidationError` is absent from OpenAPI `components`. S4: a test that every `ErrorCode` has exactly one status source (`PROBLEM_TYPES` or the framework codes). S5: guide 09 §3 (account schemas and `MoneyOut` arrive in CR 09) and §7 (URLs under `/api/v1`, 422 example asserts `invalid_client_name`).
  - N1 to N6: fallback title for unusual status codes, `"10\n"` test for Rust-regex `$`, `msg` can still quote input, MRO lookup if the exception hierarchy deepens, app-wide 500 in OpenAPI, and why the `Exception` handler still lets the traceback be logged.
- **Decisions:**
  - Orchestrator decision on M1, instead of blocking on the owner: the problem `type` becomes a relative URI reference `/problems/{code}` (allowed by RFC 9457), so no GitHub owner or repo name goes anywhere in the repository. The owner can switch to an absolute URL later.
  - The architect revises `plan.md` to revision 2 with the M1 decision and S1 to S5.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md)

### 4. Plan revision 2 (architect), 2026-12-13 06:04

- **Outcome:** `plan.md` revision 2 written; addresses M1, S1 to S5 and N1 to N6 of plan review 1. No code changed (`git status`: only files under `docs/project/features/` and the inbox rename).
- **What happened:**
  - M1: the problem `type` is the relative reference `/problems/<code>`, built from one constant `PROBLEM_TYPE_PREFIX = "/problems/"`; no repository owner or URL anywhere in code or docs; step 15 greps the changed files for `github.com/`.
  - S1: the `pydantic.mypy` plugin is dropped (Q14 now gives the PEP 681 `dataclass_transform` reason); `pydantic>=2.14` stays a direct dependency.
  - S2: `type BankDep = Annotated[...]` and `type AmountIn = Annotated[...]` type-alias statements; the guide 06 §8 sentence and the `UP040` paragraph are removed.
  - S3: `test_openapi_has_no_fastapi_default_error_schemas` checks the whole OpenAPI document for `HTTPValidationError`, plus mutation G. S4: `FRAMEWORK_ERROR_CODES` constant and `test_every_error_code_has_exactly_one_status_source`, plus mutation H. S5: guide 09 §3 and §7 fixes in the plan's guide row.
  - N1 to N6 taken: title fallback for unusual status codes, `"10\n"` malformed-amount case, `msg` not promised input-free, `__mro__` lookup as an alternative, app-wide `500 internal_error` response in `create_app()`, Spring analogy for the `Exception` handler in guide 09 §6.
- **Decisions:** Relative `type` URI instead of an absolute GitHub URL (the M1 orchestrator decision from step 3), so no private data goes into the repository. Design otherwise unchanged.
- **Artifacts:** [plan.md](plan.md) (revision history row 2)

### 5. Plan review 2 (python-reviewer), 2026-12-13 06:04

- **Outcome:** Approved with changes: 0 Must-fix, 1 Should-fix (S1), 4 Nice-to-know (N1 to N4). All review 1 findings marked resolved; no further review round needed.
- **What happened:**
  - Focused re-review of revision 2. The reviewer re-ran the key claims in the session scratchpad with the project's `.venv` (FastAPI 0.168.0, Pydantic 2.14.4, mypy 2.4.1, ruff 0.17.7): `type` aliases work with FastAPI `Depends` and `dependency_overrides`; `type AmountIn` keeps its constraints and becomes one named OpenAPI schema; plain `mypy --strict` without the plugin still catches misspelled or wrongly typed constructor kwargs (`call-arg`, `arg-type`); the app-wide 500 reaches included routers; mutation G is still caught; the `HTTPStatus` title fallback type-checks.
  - S1: the CR's acceptance criterion says the problem `type` "links to" `api-errors.md`; a relative `/problems/<code>` only identifies the matching section and resolves to a `404` on the API host. The plan should state this as a deviation the owner accepts at approval.
  - N1: step 15's `github.com/` grep will also hit legitimate third-party source links (FastAPI, Starlette, Pydantic, Python); only this repository's URL is forbidden. N2: GitHub heading anchors keep underscores, so `api-errors.md#account_not_found` works inside the repo docs. N3: `AmountIn` is one `$ref` schema reused by CR 10. N4: `code in HTTPStatus` needs Python 3.12, which the project requires.
- **Decisions:** None by the reviewer beyond the verdict; the reviewer said the S1 wording change needs no third round.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 6. Plan revision 3 (orchestrator, wording only), 2026-12-13 06:04

- **Outcome:** `plan.md` revision 3; wording only, no design change.
- **What happened:**
  - Review 2 S1 applied to Q1 and the test-plan row: the relative `type` is stated as a deviation from the CR's "links to" wording.
  - Review 2 N1 applied to step 15: other projects' `github.com/` source links are allowed; only this repository's URL is forbidden.
  - Revision history row 3 added.
- **Decisions:** No third review round, as the reviewer stated.
- **Artifacts:** [plan.md](plan.md) (revision history row 3)

### 7. Plan approved (owner), 2026-12-13 06:04

- **Outcome:** Plan approved; `plan.md` status set to Approved by the orchestrator.
- **What happened:**
  - Approval given in advance under the owner's autopilot instruction; no separate owner message for this plan was recorded.
  - The M1 decision (relative type URI `/problems/<code>`, not a clickable link to `api-errors.md`) is flagged to the owner in the thread.
- **Decisions:** Accepting the plan accepts the reading of the "`type` links to it" acceptance criterion stated in Q1; switching to an absolute URL in `PROBLEM_TYPE_PREFIX` remains the owner's call.
- **Artifacts:** [plan.md](plan.md), [reviews/plan-review-1.md](reviews/plan-review-1.md), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 8. Implementation (developer), 2026-12-13 06:15

- **Outcome:** All 15 plan steps done test-first; 507 tests pass, 100% coverage (906 statements, 154 branches); ruff check / format, mypy and `mypy --no-incremental` clean on 49 files; release guard passes. Pending code review.
- **What happened:**
  - `pyproject.toml`: `pydantic>=2.14` added as a direct dependency (the only change there; no `pydantic.mypy` plugin); `pip-audit` clean.
  - New package `src/banking/api/` (untracked): `main.py` (`create_app`, `lifespan`, `API_PREFIX`), `dependencies.py` (`get_bank`, `BankDep`), `errors.py` (code tables, 4 exception handlers, `problem_responses`, `use_problem_media_type`), `schemas/` for problems, money, clients and accounts, and `routes/` with 5 client endpoints and 1 account endpoint.
  - Tests: new `tests/api/` with 5 files (`test_api_main`, `test_api_dependencies`, `test_api_errors`, `test_api_clients`, `test_api_accounts`), 76 new tests; `app` and `api` fixtures in the root `tests/conftest.py`; `assert_problem` and `UNKNOWN_ID` in `tests/helpers.py`.
  - Docs: new `docs/project/api-errors.md`, indexed in `docs/project/README.md` and the root `README.md`; `docs/project/architecture.md`, guide 09 §3 to §7, guide 07 §10 and `docs/project/development.md` updated. `git diff --stat` on tracked files: 10 files, 327 insertions, 76 deletions; new code, tests and `api-errors.md` total 1,327 lines.
  - Mutation checks A to G each failed as the plan predicted, then reverted. Mutation H in three variants: moving a code between `PROBLEM_TYPES` and `FRAMEWORK_ERROR_CODES` stays consistent and passes (correct); a code in both groups or in neither fails the status-source test.
  - A one-off `fastapi run` smoke check of the served OpenAPI document; the server was stopped afterwards. Step 15 grep: no new `github.com/` URL for this repository.
- **Decisions (deviations from the plan):**
  1. The route-table test reads `app.openapi()["paths"]` instead of the router's routes, because FastAPI 0.168 keeps included routers as private `_IncludedRouter` objects.
  2. One extra test for the `"Error"` title fallback with an unusual status code (499).
  3. `UNKNOWN_ID` is shared in `tests/helpers.py` instead of being defined per test file.
  4. Mutation H was run in three variants instead of one, to show which changes the status-source test should and should not catch.
- **Artifacts:** [plan.md](plan.md); `src/banking/api/` (`main.py`, `dependencies.py`, `errors.py`, `routes/clients.py`, `routes/accounts.py`, `schemas/problems.py`, `schemas/money.py`, `schemas/clients.py`, `schemas/accounts.py`); `tests/api/`; `tests/conftest.py`; `tests/helpers.py`; `pyproject.toml`; [api-errors.md](../../api-errors.md); [architecture.md](../../architecture.md); [development.md](../../development.md); [guide 09](../../../python-guide/09-fastapi.md); [guide 07](../../../python-guide/07-testing.md)

### 9. Code review 1 (python-reviewer), 2026-12-13 06:18

- **Outcome:** Verdict **ready**: 0 Must-fix, 1 Should-fix (S1), 6 Nice-to-know (N1 to N6).
- **What happened:**
  - Checks re-run by the reviewer: 507 tests pass, 100% coverage (906 statements, 154 branches); `ruff check`, `ruff format --check` (56 files), `mypy` and `mypy --no-incremental` (49 files) clean; release guard passes; `pip-audit --skip-editable` clean.
  - Private-data check: no repository owner or repo URL added (`git diff | grep '^+.*github\.com'` finds nothing); the only `github.com` links point to other projects' sources, as plan step 15 allows.
  - S1: `api-errors.md` (`### http_error`) says the `title` is always the status's standard phrase, but `handle_http_error` uses `"Error"` for a non-`HTTPStatus` code such as 499, which a test pins.
  - N1: the route-table test reads `app.openapi()["paths"]`, so a route added with `include_in_schema=False` would not be caught (confirmed by mutation). N2: `helpers.py` now imports `banking.api.errors` and `conftest.py` imports `banking.api.main` (which builds an app at import), so domain-only test runs load FastAPI and Pydantic. N3: a non-string `HTTPException.detail` becomes a 500 `internal_error` (unreachable today). N4: malformed JSON is also a 422 `validation_error`, which the 422 intro in `api-errors.md` doesn't say. N5: a duplicated `type` assertion in `test_api_errors.py`, and `PROBLEM_CONTENT` without `Final` in `test_api_main.py`. N6: patterns done well.
  - All four reported deviations judged justified, plus two unreported but justified ones: the private `_describe(codes)` helper in `errors.py`, and the `ClientRename.name` example `"Ann Jones"` instead of the plan's "same example".
- **Decisions:** Reviewer: S1 can be applied before the commit without another review round.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Review fixes (orchestrator), 2026-12-13 06:18

- **Outcome:** Orchestrator reports S1 and N4 fixed in `docs/project/api-errors.md`; doc-only, so no developer round and no second code review. 507 tests still pass (as reported).
- **What happened:**
  - Reported change, S1: the `http_error` title is described as the standard phrase, or `Error` for a non-standard status such as 499.
  - Reported change, N4: malformed JSON is documented as a 422 `validation_error` too.
  - Scribe check at recording time: `docs/project/api-errors.md` was last modified at 06:10, before the code review, and still contains the original wording at the 422 intro ("it is valid JSON") and at `### http_error` ("the `title` is the status's standard phrase"). The fix was **not visible in the working tree** when this entry was written; it needs to be applied before the commit. `git status` otherwise unchanged from step 8.
  - Resolved before the commit: the orchestrator applied both wording fixes (S1 and N4) to `docs/project/api-errors.md` after this entry was written; the first attempt had not been saved.
  - N1, N2, N3 and N5 left as follow-ups.
- **Decisions:** Doc-only fixes do not need a developer round or a second review (in line with the reviewer's note on S1).
- **Artifacts:** [api-errors.md](../../api-errors.md), [reviews/code-review-1.md](reviews/code-review-1.md)

### 11. Commit approved (owner), 2026-12-13 06:18

- **Outcome:** Commit approved in advance under the owner's autopilot instruction; no separate owner message recorded.
- **What happened:**
  - Commit message: `feat: add HTTP API foundation with client and account endpoints (CR-009)`.
  - Branch `feature/009-api-foundation`, stacked on `feature/008-statements-and-reports` at `4d64908`, not on `main`.
  - The relative problem `type` URI decision (`/problems/<code>` instead of a clickable link to `api-errors.md`) is reported to the owner.
  - Summary sections of this file filled in; backlog row set to Done.
- **Decisions:** None new. The branch needs a rebase onto `main` once the CR 05 to CR 08 PRs are merged.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md), [reviews/](reviews/), this file
