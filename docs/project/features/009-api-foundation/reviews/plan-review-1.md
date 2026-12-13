# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `plan.md` revision 1 against
> `request.md`, `architecture.md`, `CLAUDE.md` (API conventions), python-guide pages 06 to 09,
> the current code (CRs 01 to 08) and the later CRs 10 to 15 that build on the API. CR 16 is
> dropped.

## How this was checked

The risky parts of the plan were built as a throwaway prototype in the session scratchpad,
outside the repository, against the installed `banking` package. It used the project's `.venv`
(Python 3.14, FastAPI 0.168.0, Starlette 1.10.0, Pydantic 2.14.4, httpx 0.29.0, mypy 2.4.1,
ruff 0.17.7) and a copy of the project's ruff and mypy settings plus the planned
`pydantic.mypy` settings. The prototype had the plan's `errors.py` (four handlers,
`ProblemResponse`, `PROBLEM_TYPES`, `DOMAIN_ERROR_CODES`, `problem_responses`,
`use_problem_media_type`), `schemas/problems.py`, `AmountIn` / `MoneyOut` / `AccountOpen`,
`get_bank` / `BankDep`, `lifespan`, `create_app()`, a few routes, the root-conftest `app` /
`api` fixtures and 23 prototype tests.

| Claim | Result |
| --- | --- |
| Starlette `HTTPException` handler catches the router's 404 and 405 | **Yes.** `GET /nope` gives 404 `route_not_found`, `DELETE /api/v1/clients` gives 405 `method_not_allowed` with an `Allow` header, both `application/problem+json`. A route raising FastAPI's `HTTPException(400)` gives 400 `http_error`. |
| Mutation A (handler on `fastapi.HTTPException`) is caught | **Yes.** The 404 and 405 tests fail; the 400 test still passes (FastAPI's class is the subclass). |
| `RequestValidationError` handler and the `errors` shape | **Yes.** `{}` gives exactly `[{"loc": ["body", "name"], "msg": "Field required", "type": "missing"}]`. A malformed UUID gives `loc == ["path", "client_id"]`. Broken JSON gives `loc == ["body", 1]` (an `int`, so `list[str \| int]` is right). |
| `Exception` handler + `raise_app_exceptions=False` | **Yes.** With the default transport the `RuntimeError` reaches the test (`pytest.raises` passes). With `raise_app_exceptions=False` the response is a 500 `internal_error`, `application/problem+json`, and the body does not contain `"internal detail"`. |
| Unmapped `BankingError` subclass becomes a 500 | **Yes.** The `KeyError` raised inside the `BankingError` handler reaches the `Exception` handler: 500 `internal_error`. |
| Decorator form passes mypy strict | **Yes**, no errors in `src` or `tests`. `app.add_exception_handler(BankingError, handler)` fails exactly as the plan says (`arg-type`, Starlette expects `Exception`). |
| `pydantic.mypy` settings | **Work** with mypy 2.4.1, and the existing 32 project files stay clean with the plugin on. **But the reason given in Q14 is wrong** (S1). |
| `BankDep` must be a plain assignment | **Not true for this FastAPI version** (S2). `type BankDep = Annotated[Bank, Depends(get_bank)]` works at runtime, with `dependency_overrides`, under mypy strict and ruff. The ruff part of the claim is right: the plain form does not trigger `UP040`. |
| OpenAPI relabel | **Works.** The served `/openapi.json` shows the 404 and 422 of `GET /clients/{client_id}` as `application/problem+json` with `$ref: Problem`, and no `HTTPValidationError` for that route. **But** a route that does not list `validation_error` keeps FastAPI's `HTTPValidationError` schema, now wrongly labelled `application/problem+json` (S3). |
| `AmountIn` pattern | **Confirmed.** JSON number `100.5` → `string_type`; `"abc"`, `"1e5"`, `" 10"`, `""`, `"١٠٠"`, `"10\n"` → `string_pattern_mismatch`; `"10.001"`, `"-1.00"`, `"1000000000000000.00"` → 422 `invalid_amount` with the domain message; `"100"` → `"100.00"`. |
| Mutation C (`\d` instead of `[0-9]`) | **Caught.** Pydantic's Rust regex treats `\d` as any Unicode digit: `"١٠٠"` opens an account at `"100.00"` with 201. The plan's "most likely" can become "confirmed". |
| `extra="forbid"` | **Confirmed.** A misspelled `initial_balanse` gives 422. |
| Content type without `; charset=utf-8` | **Confirmed**: exactly `application/problem+json`. |
| `async with app.router.lifespan_context(app)` + `get_bank` without an override | **Works**; also passes mypy. A `POST` then `GET` through a fresh `AsyncClient` returns the stored client. |
| Root-conftest decision | **Confirmed.** A second `tests/api/conftest.py` makes mypy stop with "Duplicate module named 'conftest'". |
| ruff | **Clean** for the planned code shapes (no `B008`, `UP040` or `PT` findings). The only findings in the prototype came from its own layout (import grouping, long lines in throwaway tests). |
| `HTTPStatus.UNPROCESSABLE_ENTITY` | Exists on 3.14 with no deprecation warning (`-W error`); it is the same member as `UNPROCESSABLE_CONTENT`. Its `.phrase` is "Unprocessable Content" on 3.13+, which is one more reason to take titles from `PROBLEM_TYPES`. |
| `Allow` header with two routes on one path | **Confirmed**: `DELETE /api/v1/clients` answers `Allow: POST` only. The plan is right not to pin the value. |

Overall the plan is very strong. Every acceptance criterion is mapped to named tests. The
layering is respected (nothing below `api/` changes, and `banking/__init__.py` does not import
`banking.api`). The error design is table-driven and testable, and the later CRs fit it: CR 10
only adds routes, CR 11's `OAuth2PasswordBearer` 401 keeps its `WWW-Authenticate` header
through `headers=exc.headers`, CR 12's missing `Idempotency-Key` header becomes a
`validation_error` without extra code, and CR 14's new 409 codes go into the two tables. The
findings below are one decision the owner must take explicitly, and some corrections to the
reasoning that the guides would otherwise teach wrongly.

## Must fix

### M1. Q1 needs the owner's explicit yes, not the autopilot default (private-data hard rule)

- **Where:** plan, Open questions Q1; Design `errors.py` (`PROBLEM_TYPE_BASE_URL`); step 12;
  Changes by file (`architecture.md`, `api-errors.md`).
- **What is wrong:** Q1 makes the problem `type` a GitHub URL with `<owner>/<repo>` copied from
  the README badge. The plan itself is clean: it only writes placeholders. But the implementation
  would put the repository owner's GitHub username into `src/banking/api/errors.py`, and possibly
  into `architecture.md` and `api-errors.md`. The username is a personal identifier. It is
  already public in the two `README.md` badges, so this is not a new leak, but `CLAUDE.md`
  makes private information a **hard rule**. "Already committed somewhere else" is a reason the
  owner can accept; it is not a default an agent should take on autopilot. gitleaks would not
  catch it either (`.gitleaks.toml` has no rule for usernames).
- **Standard:** `CLAUDE.md`, Git: "Hard rule: never put secrets or private information in the
  repository ... personal names".
- **Fix (plan wording):**

  ```markdown
  | Q1 | What URI is the problem `type`? | **Needs the owner's confirmation (private-data rule).**
  Proposed: the GitHub page of `docs/project/api-errors.md` on `main` plus `#code`. The
  `<owner>/<repo>` part is the repository's public URL, already in the README badges. If the
  owner agrees, it is written in exactly one place, `PROBLEM_TYPE_BASE_URL` in `errors.py`.
  Tests build expected values from that constant, and docs say "the GitHub page of this
  file" without spelling the URL. If the owner says no: `type` stays a relative reference
  `api-errors.md#<code>`, or the URL is read from a setting. |
  ```

- **Why:** RFC 9457 §3.1.1 wants a URI, but it does not have to be this one. The decision costs
  the owner one line, and the rule is one the owner set for themselves. Limiting it to one
  constant also makes a later move (repository rename, a docs site) a one-line change.

## Should fix

### S1. Q14's reason for the `pydantic.mypy` plugin is the wrong way round

- **Where:** Q14, Changes by file (`pyproject.toml`), Reasoning ("checked by mypy (with
  `init_typed`)"), Risks ("mypy plugin version coupling").
- **What is wrong:** the plan says that without the plugin Pydantic's `__init__` takes `Any` /
  `**kwargs`, so `ClientOut(id="x", nmae=...)` type-checks. Checked with mypy 2.4.1 and Pydantic
  2.14.4, **without** the plugin:

  ```
  Out(nmae="x")  ->  error: Unexpected keyword argument "nmae" for "Out"  [call-arg]
  Out(name=1)    ->  error: Argument "name" to "Out" has incompatible type "int"; expected "str"
  ```

  Pydantic v2's `BaseModel` uses `@dataclass_transform` ([PEP 681](https://peps.python.org/pep-0681/)),
  so mypy builds a typed `__init__` on its own. The plugin with its **default** settings is
  actually *looser*: `init_typed=False` lets `Out(name=1)` through, because Pydantic would
  coerce at runtime. The three "strict" settings mostly give back what `dataclass_transform`
  already gives. `warn_required_dynamic_aliases` only matters with alias generators, which this
  project doesn't use.
- **Standard:** 06 §8 typing (and `CLAUDE.md`: explain *why* correctly; the guides are what the
  owner learns from).
- **Fix:** pick one and write the true reason.
  - **Recommended:** drop the plugin. Keep `pydantic>=2.14` as a direct dependency. Delete the
    mypy-coupling risk, and in guide 09 say "Pydantic models are type-checked by mypy through
    PEP 681 `dataclass_transform`; no plugin needed".
  - Or keep it for its smaller extras (the typed `model_construct` signature, alias checks), and
    say that, plus "never enable it without `init_typed = true`, because the defaults are
    looser".
- **Why:** a learner who reads the current text would believe that Pydantic without a plugin is
  untyped, and might "fix" it with plugin defaults that weaken the checks.

### S2. `BankDep` (and `AmountIn`) can and should use the `type` statement; don't add the wrong rule to guide 06

- **Where:** Design `dependencies.py` (the `BankDep` paragraph); `schemas/money.py`; Changes by
  file, `docs/python-guide/06-pythonic-practices.md` ("framework aliases read at runtime stay
  plain assignments") and guide 09 §4.
- **What is wrong:** the plan says FastAPI needs the `Annotated[...]` object itself, so a
  `type BankDep = ...` statement would not work. With FastAPI 0.168 (the minimum the project
  pins) it does work. In the prototype, `type BankDep = Annotated[Bank, Depends(get_bank)]`:
  every route test passed, `dependency_overrides[get_bank]` still applied, and mypy strict and
  ruff were clean. A minimal app with `type DepAlias = Annotated[int, Depends(dep)]` answered
  `200 42`. Pydantic 2.14 handles `type AmountIn = Annotated[str, StringConstraints(...),
  Field(description=...)]` too, with the `"0.00"` default and the pattern still enforced. As a
  bonus, `AmountIn` then shows up in OpenAPI as one named schema (`$defs/AmountIn`), which CR
  10's request bodies can reuse.
- **Standard:** 06 §8: "DO use the 3.12 `type` statement for aliases".
- **Fix:**

  ```python
  # dependencies.py
  type BankDep = Annotated[Bank, Depends(get_bank)]

  # schemas/money.py
  type AmountIn = Annotated[
      str,
      StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?$", max_length=32),
      Field(description='Decimal amount as a string, e.g. "100.50" (at most 2 decimals).',
            examples=["100.50"]),
  ]
  ```

  Remove the `UP040` paragraph and the planned sentence for guide 06 §8. In guide 09 §4, show
  the `type` form, and if you like, note that FastAPI and Pydantic unwrap `TypeAliasType`.
- **Why:** the plan would add a rule to the coding standard that is false for the versions this
  project uses. Following 06 §8 also keeps one alias style across the repo.

### S3. The OpenAPI relabel can silently mislabel FastAPI's default 422; guard it with a document-wide test

- **Where:** Q12, `use_problem_media_type`, step 10 tests.
- **What is wrong:** `use_problem_media_type` moves *every* 4xx/5xx `application/json` body to
  `application/problem+json`. If a route with parameters ever forgets
  `problem_responses(..., ErrorCode.VALIDATION_ERROR)`, FastAPI adds its own 422 with
  `$ref: HTTPValidationError`. The relabel then labels that schema as `application/problem+json`,
  which documents a body the API never sends. The prototype showed exactly this on a route
  without `responses=`. The planned test
  `test_openapi_validation_response_is_problem_not_fastapi_default` checks one route, so CR 10's
  new routes could slip through.
- **Standard:** 07 (every behaviour pinned by a test); AC "the codes also appear in the OpenAPI
  responses shown at `/docs`".
- **Fix:** make that test cover the whole served document:

  ```python
  async def test_openapi_has_no_fastapi_default_error_schemas(api: httpx.AsyncClient) -> None:
      schemas = (await api.get("/openapi.json")).json()["components"]["schemas"]

      assert "HTTPValidationError" not in schemas
  ```

  (Optionally also check that every 4xx/5xx `content` is
  `{"application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}}`.)
- **Why:** FastAPI only adds `HTTPValidationError` to `components` when some route uses it, so
  one assertion covers every current and future route.

### S4. Pin that every `ErrorCode` has a status somewhere

- **Where:** `errors.py` tables; Test plan.
- **What is wrong:** `ErrorCode` is split across `PROBLEM_TYPES` (11 codes) and the framework
  codes (`route_not_found`, `method_not_allowed`, `http_error`). `_known_problem` and
  `problem_responses` do `PROBLEM_TYPES[code]`. For a code in neither group (for example CR 12's
  `idempotency_key_reused`, which may not be a `BankingError`, or CR 11's 401/403), the result is
  a `KeyError`: a 500 at request time, or an import-time crash in a router. The planned
  completeness test only walks `BankingError` subclasses.
- **Standard:** 07 §6 (parametrize), "every acceptance criterion needs a test" applied to the
  tables.
- **Fix:**

  ```python
  def test_every_error_code_has_exactly_one_status_source() -> None:
      framework_codes = {ErrorCode.ROUTE_NOT_FOUND, ErrorCode.METHOD_NOT_ALLOWED, ErrorCode.HTTP_ERROR}

      assert set(PROBLEM_TYPES) | framework_codes == set(ErrorCode)
      assert not set(PROBLEM_TYPES) & framework_codes
  ```

  (Better: make the framework set a named constant in `errors.py`, next to `_HTTP_ERROR_CODES`.)
- **Why:** the tables are data. That is the plan's own argument for them, so test them as data.

### S5. Guide 09 §3: the "account schemas come with CR 10" sentence

- **Where:** Changes by file, `docs/python-guide/09-fastapi.md`.
- **What is wrong:** §3 currently ends with "the account schemas come with CR 10". This CR adds
  `AccountOut` and `MoneyOut`. The plan rewrites §3, but the list doesn't mention this sentence,
  and §7's example URLs (`/clients` without `/api/v1`, `{"name": ""}` → plain 422) also become
  wrong.
- **Fix:** add to the guide 09 row: "§3: account schemas and `MoneyOut` arrive in CR 09; §7:
  example URLs under `/api/v1`, and the 422 example asserts `code == "invalid_client_name"`".
- **Why:** guide pages are the standard; stale examples teach the old contract.

## Nice to know

- **N1. `HTTPStatus(code).phrase` for unusual codes.** `HTTPException(499, "odd")` makes
  `HTTPStatus(499)` raise `ValueError` inside the handler, which then becomes a 500
  `internal_error` (seen in the prototype). Nothing in this CR raises such a code, but a
  one-line fallback is cheap: `title = HTTPStatus(code).phrase if code in HTTPStatus else
  "Error"`. Since Python 3.12, `in` on an enum class accepts plain values. Also, phrases change
  between Python versions (422 and 413 were renamed in 3.13), so tests for `http_error` should
  not pin `title`.
- **N2. `$` and the regex engine.** Pydantic uses Rust's regex engine, where `$` matches only at
  the very end. So `"10\n"` is rejected (verified). Python's `re` would let `$` match before a
  trailing newline, and `Decimal("10\n")` quietly strips it. Adding `"10\n"` to
  `test_open_account_with_malformed_amount_...` pins that behaviour if the engine ever changes
  (for example `regex_engine="python-re"`).
- **N3. `msg` is not guaranteed to be free of input.** Leaving out `input` and `ctx` (Q4) is
  right, and it will matter in CR 11, where the login form carries a password. Some Pydantic
  messages still quote parts of the input, though: a bad UUID gives "invalid character: found
  `n` at 0". That is harmless for IDs. Just don't describe `msg` as input-free in
  `api-errors.md`.
- **N4. Exact-type lookup vs class hierarchy.** `DOMAIN_ERROR_CODES[type(exc)]` plus
  `__subclasses__()` only works while the hierarchy is flat, as the Risks say. If CR 14 adds
  deeper subclasses, a lookup along `type(exc).__mro__` (first class found in the table) gives
  subclasses their parent's code by default. That is the same rule Starlette uses to pick a
  handler.
- **N5. Framework codes in OpenAPI.** `route_not_found`, `method_not_allowed` and
  `internal_error` appear in the `ErrorCode` enum (and in `api-errors.md`), not as per-route
  responses. That meets the AC. If you want `/docs` to show a 500 on every operation,
  `FastAPI(responses=problem_responses(ErrorCode.INTERNAL_ERROR))` adds it app-wide.
- **N6. Why the `Exception` handler doesn't hide bugs.** This is confirmed, and worth keeping in
  guide 09 §6. Starlette sends a handler for `Exception` (or 500) to `ServerErrorMiddleware`,
  which sends the response and then re-raises. That is why the default `ASGITransport` raises
  in the test, and why Uvicorn still logs the traceback. In Spring terms: a
  `@ControllerAdvice` for `Exception` that also lets the container log the stack trace.

## Verdict

**approved with changes.** M1 is a decision for the owner, not a design flaw: Q1 must be
confirmed explicitly before the GitHub URL goes into the code. S1 and S2 correct reasoning that
the guides would otherwise teach wrongly (and S2 brings the code in line with 06 §8). S3 and S4
are two cheap tests that protect the error contract for CRs 10 to 14. S5 is a docs line. No
architecture change is needed, and the prototype confirmed every other risky claim.
