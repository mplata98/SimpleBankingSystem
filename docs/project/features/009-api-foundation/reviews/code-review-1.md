# Code review

> Reviewer: python-reviewer agent (code mode), round 1.
> Scope: uncommitted working tree on `feature/009-api-foundation`, compared with
> [plan.md](../plan.md) revision 3 (Approved) and [request.md](../request.md).
> Files reviewed: `git diff` (README.md, docs/project/README.md, architecture.md, development.md,
> features/README.md, python-guide/07-testing.md and 09-fastapi.md, pyproject.toml,
> tests/conftest.py, tests/helpers.py) plus the untracked `src/banking/api/`, `tests/api/` and
> `docs/project/api-errors.md`. The feature folder's own files were read for context only.

## Checks run (project `.venv`: Python 3.14, FastAPI 0.168.0, Starlette 1.10.0, Pydantic 2.14.4)

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **507 passed**, coverage **100.00%** (906 statements, 154 branches, 0 missed). No untested lines in changed code. |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 56 files already formatted |
| `mypy` | Success: no issues found in 49 source files |
| `mypy --no-incremental` | Success: no issues found in 49 source files |
| `python scripts/release_guard.py` | Passed |
| `pip-audit --skip-editable` | No known vulnerabilities found |

**Private-data rule.** I grepped every changed and new file for `github.com/<owner>`, home paths,
email addresses, private IPs and key/token/secret patterns. **No repository owner or repo URL
was added:** `git diff | grep '^+.*github\.com'` finds nothing. The only `github.com` links in the
new and changed files point to other projects' sources (FastAPI, Starlette, httpx, gitleaks,
release-please), which plan step 15 allows. The repository URL in the CI badges on lines 3 and 4 of
`README.md` dates from the first commit and is not part of this change. Test data uses
placeholder names ("Ann Smith", "Bob Jones") and fixed placeholder UUIDs. Nothing to fix.

**Extra behaviour I checked by hand** (in a scratch copy outside the repository, deleted afterwards):

- `app.routes` in FastAPI 0.168 holds only `Route` (docs) and `_IncludedRouter` objects, and no
  `APIRoute`. This confirms why the developer changed the route-table test.
- A body that is not valid JSON gives a 422 `validation_error` problem
  (`errors: [{"loc": ["body", 1], "msg": "JSON decode error", "type": "json_invalid"}]`). The
  same goes for `text/plain`, form-encoded, a missing content type, `[1,2]` and `null`.
- An `HTTPException` whose `detail` is a dict returns a 500 `internal_error` problem, not a crash
  (see N3).
- Mutations **A** (handler registered for FastAPI's `HTTPException`), **G** (no
  `validation_error` on `GET /accounts/{id}`) and **H** (`HTTP_ERROR` removed from both groups)
  each fail the tests the plan names. A route added with `include_in_schema=False` is **not**
  caught by the route-table test (see N1).

---

## Must fix

None. Every acceptance criterion is implemented and tested, all checks pass, and no private
data was added.

## Should fix

### S1. `api-errors.md` says an `http_error` title is always the standard phrase, but unusual codes get `"Error"`

- **Location:** `docs/project/api-errors.md`, line 199 to 200 (`### http_error`).
- **What is wrong:** the page says "the `title` is the status's standard phrase". But
  `handle_http_error` (`src/banking/api/errors.py`, line 150) uses `"Error"` for a status that
  is not an `HTTPStatus` member, such as 499, and
  `test_http_exception_with_unusual_status_gets_a_generic_title` pins exactly that. So the page
  contradicts the code and a test.
- **Standard:** `CLAUDE.md`, Documentation rules ("When you add a tool, convention or design
  decision, update the matching page"). The page is the API's public error contract.
- **Fix:**

  ```markdown
  An HTTP error raised by the framework that has no code of its own. It keeps the framework's
  status. The `title` is the status's standard phrase, or `Error` for a non-standard status
  such as 499. Our endpoints don't produce it today; it exists so that *every* error still has
  the problem shape.
  ```
- **Why:** clients read this page to decide what to rely on. Documentation that disagrees with a
  test is a small bug in the contract. It is cheap to fix now and easy to miss later.

## Nice to know

### N1. The route-table test cannot see routes hidden from OpenAPI (the deviation is justified, but know its blind spot)

- **Location:** `tests/api/test_api_main.py`, lines 20 to 34.
- **What:** the test reads `app.openapi()["paths"]`. A route registered with
  `include_in_schema=False` doesn't appear there, so a hidden route outside `/api/v1` would pass.
  I confirmed this with a mutation. FastAPI 0.168 wraps included routers in the private
  `_IncludedRouter`, and its only route iterator, `fastapi.routing.iter_route_contexts`, is
  undocumented, so reading the OpenAPI document is the most stable public option today.
- **Suggestion (optional):** keep the test, and say what it covers in its comment:

  ```python
  # Read from the OpenAPI document: FastAPI 0.168 keeps included routers in private objects,
  # so app.routes has no public list of them. Routes with include_in_schema=False are not in
  # "paths"; this project has none, so don't add one without changing this test.
  ```
- **Why:** a test should state what it does *not* prove. Otherwise it gives more confidence
  than it has. Compare a Java test that checks `@RequestMapping` annotations by reflection and
  misses programmatically registered handlers.

### N2. Importing `banking.api.main` builds an app as a side effect, in every test session

- **Location:** `tests/conftest.py` (`from banking.api.main import create_app`),
  `src/banking/api/main.py` line 56.
- **What:** `app = create_app()` runs when the module is imported, and that includes
  `app.openapi()`. Because `conftest.py` imports `create_app` from `main`, every pytest run
  (including domain-only runs such as `pytest tests/test_money.py`) builds one unused app.
  Through `helpers.py` (`assert_problem` imports `banking.api.errors`), every domain test file now
  loads FastAPI and Pydantic too.
- **Why this is acceptable:** it does no I/O and takes milliseconds. The plan chose it on purpose,
  so `fastapi dev src/banking/api/main.py` keeps working. If the domain tests ever need to run
  without the web stack, there are two options. You can move `assert_problem` into a
  `tests/api/` helper module, or point `fastapi dev` at a factory with
  `fastapi dev --factory`-style tooling, if FastAPI supports it then. Uvicorn already supports
  `uvicorn banking.api.main:create_app --factory`.
- **Teaching point:** Python runs a module's top-level code on first import, so module-level
  objects are created at import time. A Java `static` field is similar: it is created when the
  class loads. Keep import-time work cheap and free of side effects (guide 06 §12).

### N3. A non-string `HTTPException.detail` becomes a 500

- **Location:** `src/banking/api/errors.py`, line 148 (`detail = exc.detail`).
- **What:** FastAPI's `HTTPException(detail=...)` accepts any JSON value, but `Problem.detail` is
  a `str`. So `raise HTTPException(400, detail={"why": "x"})` makes `Problem(...)` raise a
  Pydantic `ValidationError` inside the handler. `ServerErrorMiddleware` then answers
  `500 internal_error`. That is still a well-formed problem, so nothing leaks, and the plan's rule
  "routes never raise `HTTPException`" makes this unreachable today. CR 11's
  `OAuth2PasswordBearer` raises `HTTPException(401, detail="Not authenticated")`, which is a
  string, so it is fine too.
- **If you ever want it to hold up:** `detail = exc.detail if isinstance(exc.detail, str) else
  HTTPStatus(status).phrase` (with the same fallback as the title). Not needed now.
- **Why:** the type annotations promise `str`, but the runtime value comes from a third-party
  object typed `Any`. When data crosses a boundary from untyped code, mypy can't check it for you.

### N4. The 422 "standard meaning" paragraph says the request "is valid JSON"

- **Location:** `docs/project/api-errors.md`, lines 112 to 114 and 120 to 123.
- **What:** a body that is not JSON at all also comes back as `422 validation_error`
  (`type: json_invalid`), so the intro is slightly too narrow, and the list of examples doesn't
  mention it. Optional wording: add "the body is not valid JSON" to the examples under
  `validation_error`, and say "the server understood which endpoint you called" in the intro.
- **Why:** strict RFC 9110 readers would expect 400 for unparseable syntax. FastAPI chooses 422
  for every request-parsing failure, and saying so avoids that surprise.

### N5. Small test-style points

- `tests/api/test_api_errors.py`, line 68: `assert body["type"] == f"{PROBLEM_TYPE_PREFIX}{code}"`
  repeats a check that `assert_problem` already makes on line 65. You can delete it. It is
  harmless, but duplicated assertions make a reader wonder whether they test different things.
- `tests/api/test_api_main.py`, line 10: `PROBLEM_CONTENT: dict[str, Any]` is a module constant.
  The rest of the suite marks those `Final` (`SOME_ID`, `API_ERRORS_PAGE`, `FIXED_TIME`).
  `PROBLEM_CONTENT: Final[dict[str, Any]] = ...` keeps one style (guide 06 §8).
- `SOME_ID` in `test_api_errors.py` next to `UNKNOWN_ID` in `helpers.py` is fine: the first is
  "an ID to build an exception with", the second "an ID that is never stored". Different names
  for different roles are a good habit.

### N6. Things done well (worth remembering as patterns)

- **Data-driven error mapping with completeness tests.** `DOMAIN_ERROR_CODES`, `PROBLEM_TYPES`
  and `FRAMEWORK_ERROR_CODES` are plain mappings, and tests check them as data. This is what
  makes a table better than nine `@ExceptionHandler` methods: you can test the table itself for
  completeness.
- **`match` on a `StrEnum`** in `handle_http_error` reads clearly. The `case _:` default keeps
  `detail` always bound, and mypy can see that.
- **Every malformed-amount case also asserts `loc`.** This proves that the 422 comes from the
  field you meant, not from some other validation failure that happens to give the same code.
- **`assert_problem` imports `PROBLEM_JSON` and `PROBLEM_TYPE_PREFIX` from production code**,
  so switching to an absolute `type` URL changes no test, as Q1 intended.

---

## Plan deviations

| # | Deviation | Verdict |
| --- | --- | --- |
| 1 | `test_api_routes_are_exactly_the_cr_09_endpoints` reads `app.openapi()["paths"]` instead of collecting `APIRoute`s from `app.routes`, because FastAPI 0.168 wraps included routers in the private `_IncludedRouter` (confirmed: `app.routes` holds no `APIRoute`). | **Justified.** The only public alternative is undocumented. Blind spot: routes with `include_in_schema=False` (N1). |
| 2 | Extra test `test_http_exception_with_unusual_status_gets_a_generic_title` (status 499, title `"Error"`). | **Justified.** It covers the fallback branch that plan step 5 asked for and plan review 1 N1 proposed; without it that branch would be untested. It also shows the doc mismatch in S1. |
| 3 | `UNKNOWN_ID` lives in `tests/helpers.py` rather than in each test file. | **Justified.** Two API test files use it, and `helpers.py` is the agreed home for shared plain values (it already holds `FIXED_TIME`). |
| 4 | Mutation H was run in three variants (code moved into `PROBLEM_TYPES`, code dropped from both groups, and a third variant). | **Justified.** That is broader than the plan's "or". I reran the "dropped from both" variant: `test_every_error_code_has_exactly_one_status_source` fails as expected. |
| 5 | (Not reported) A private helper `_describe(codes)` in `errors.py` builds each OpenAPI description. | **Justified.** It is a small extraction inside `problem_responses`, and its output is tested by `test_openapi_lists_error_codes_per_route`. |
| 6 | (Not reported) `ClientRename.name` uses the example `"Ann Jones"`, where the plan said "same description and example". | **Justified.** The description is the shared `_NAME_DESCRIPTION`. A different example reads better for a rename in `/docs`. |

All 15 plan steps are done. Every test named in the test plan exists with the planned name, and
each acceptance criterion maps to passing tests:

- app factory, lifespan and `Depends(get_bank)`;
- routes under `/api/v1`;
- `problem+json` for domain and framework errors, including 404, 405, 422 and 500;
- central mapping in `api/errors.py`;
- `api-errors.md` plus OpenAPI codes (the `type` "links to" reading is the deviation the owner
  accepted in plan Q1);
- money as strings;
- the six endpoints;
- `httpx.AsyncClient` + `ASGITransport`.

The docs (architecture.md, guides 07 and 09, development.md, both indexes, `api-errors.md`
footer) match the plan's file table.

## Verdict

**ready.** No Must-fix items. S1 is a one-sentence documentation correction, and you can apply
it before the commit without another review round.
