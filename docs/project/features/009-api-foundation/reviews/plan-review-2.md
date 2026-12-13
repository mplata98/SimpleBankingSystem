# Plan review

> Reviewer: python-reviewer agent, plan mode, round 2 (focused re-review). Reviewed: `plan.md`
> revision 2 against [plan review 1](plan-review-1.md) (M1, S1 to S5, N1 to N6), `request.md`
> and the current code. Scope: check that each finding is resolved and that revision 2 adds no
> new problems.

## How this was checked

Revision 2 was read in full and compared with each finding of review 1. The two claims that
revision 2 now relies on were re-run in the session scratchpad (outside the repository), with
the project's `.venv` (FastAPI 0.168.0, Pydantic 2.14.4, mypy 2.4.1, ruff 0.17.7):

| Claim | Result |
| --- | --- |
| `type SvcDep = Annotated[Svc, Depends(get_svc)]` works with FastAPI | **Yes.** The route gets the real dependency from `app.state`, and `app.dependency_overrides[get_svc]` replaces it (`"override:5"`). |
| `type AmountIn = Annotated[str, StringConstraints(...), Field(...)]` keeps its rules | **Yes.** The `"0.00"` default applies, `"1e5"` and `"10\n"` give 422, and OpenAPI has one `components/schemas/AmountIn` (`type: string`, the pattern, `maxLength: 32`, description, example), referenced from `AccountOpen` with `default: "0.00"` and `additionalProperties: false`. |
| No `pydantic.mypy` plugin still catches wrong constructor arguments | **Yes.** `mypy --strict` with no config and no plugin: `Out(nmae="x")` gives `call-arg`, `Out(name=1)` gives `arg-type`, and `Problem(code="zz")` for an `ErrorCode`-style `StrEnum` field gives `arg-type`. |
| App-wide `FastAPI(responses=...)` (N5) reaches routes added with `include_router` | **Yes.** `GET /api/v1/accounts/{aid}` lists `200, 422, 500`; a route without parameters lists `200, 500`. |
| Mutation G is still caught with the app-wide 500 in place | **Yes.** A routed operation with a path parameter and no declared 422 puts `HTTPValidationError` into `components/schemas`. |
| N1 fallback `HTTPStatus(code).phrase if code in HTTPStatus else "Error"` | **Yes.** `404` gives "Not Found", `499` gives "Error"; mypy strict and ruff accept `code in HTTPStatus`. |

## Review 1 findings

| Finding | Status | Where in revision 2 |
| --- | --- | --- |
| **M1** owner URL in the problem `type` | **Resolved** (orchestrator decision) | Q1, `PROBLEM_TYPE_PREFIX = "/problems/"`, `Problem.type` comment, `assert_problem` imports the constant, `api-errors.md` and `architecture.md` rows, Reasoning, Alternatives, Risks, step 15 grep. No repository owner or URL is planned anywhere. See S1 below for the one consequence. |
| **S1** wrong reason for the mypy plugin | **Resolved** | Q14 now gives the PEP 681 reason correctly and drops the plugin; the plugin risk is gone; guide 09 gets the one sentence; Reasoning ("mypy needs no plugin for that") and Alternatives match. Re-confirmed above. |
| **S2** `type` statement for `BankDep` / `AmountIn` | **Resolved** | `dependencies.py`, `schemas/money.py`, Changes by file, guide 09 §4 row; the guide 06 §8 sentence and the `UP040` paragraph are gone; Alternatives records the old choice and why it was wrong. Re-confirmed above. |
| **S3** whole-document OpenAPI guard | **Resolved** | Q12, `test_openapi_has_no_fastapi_default_error_schemas`, the media-type test over every 4xx/5xx `content`, mutation G, the CR 10 note. |
| **S4** every `ErrorCode` has one status source | **Resolved** | `FRAMEWORK_ERROR_CODES` as a named constant, `test_every_error_code_has_exactly_one_status_source` (union and disjointness), mutation H, the CR 11 / CR 12 notes. |
| **S5** stale guide 09 §3 / §7 | **Resolved** | Guide 09 row: §3 sentence replaced, §7 URLs under `/api/v1` and the 422 example asserting `invalid_client_name`. |
| **N1** title fallback | Taken | `handle_http_error` comment, step 5, Risks; no test pins an `http_error` title. |
| **N2** `"10\n"` and Rust `$` | Taken | Q6, the money-schema note, the malformed-amount parametrization. |
| **N3** `msg` may quote input | Taken | Q4 and the `api-errors.md` row. |
| **N4** `__mro__` lookup | Taken | Alternatives (with the honest typing cost), Risks, CR 14 note. |
| **N5** app-wide 500 | Taken | `create_app()`, `test_openapi_lists_error_codes_per_route`. Verified above. |
| **N6** why the `Exception` handler doesn't hide bugs | Taken | Guide 09 §6 row, with the Spring analogy. |

## Must fix

None.

## Should fix

### S1. The CR's "the problem `type` links to it" is now met only by convention; say so for the owner

- **Where:** Understanding (the "Documented errors" bullet), Q1, Test plan row "`api-errors.md`
  explains each status and code; `type` links to it; codes in OpenAPI".
- **What is wrong:** the acceptance criterion in `request.md` says "the problem `type` **links**
  to it" (to `api-errors.md`). With the M1 decision, `type` is `/problems/account_not_found`. A
  client resolves that against the request URL to `http://<host>/problems/account_not_found`,
  which is a `404 route_not_found` (the plan says this itself under Risks). So the `type` no
  longer links to the page; it *names* a heading in it. That is a sound decision (it is the only
  way to keep the repository URL out without serving docs from the API), but it reinterprets an
  acceptance criterion. The Test plan row maps "links to it" to `test_every_error_code_is_documented`,
  which checks the headings exist, not a link. The owner should see this when approving the
  plan, not discover it later when ticking the AC.
- **Standard:** the agent's plan checklist ("every acceptance criterion is addressed"); CLAUDE.md
  feature workflow (the owner approves the plan; deviations are noted).
- **Fix (plan wording), in Q1 and the Test plan row:**

  ```markdown
  **AC deviation for the owner to accept:** the CR says the `type` "links to" `api-errors.md`.
  With a relative reference it identifies the matching section instead (`/problems/<code>`
  ↔ ``### `<code>` ``) but is not a clickable link to the page. Accepting this plan accepts that
  reading; a real link needs an absolute URL in `PROBLEM_TYPE_PREFIX` (the owner's call).
  ```

  and in the Test plan row: "`type` identifies its section (AC reading agreed in Q1)".
- **Why:** an acceptance criterion is the owner's contract. Changing what it means is fine when
  the owner agrees, which here costs one sentence at approval time. It also keeps the code
  review honest: the reviewer will check this AC against the plan's stated reading, not the
  CR's literal words.

## Nice to know

- **N1. Step 15's `github.com/` grep will have false positives.** Guide 09 §6 is likely to cite
  Starlette's `middleware/errors.py` or FastAPI's sources, which the plan itself links on
  `github.com/encode/...` and `github.com/fastapi/...`. Those are fine. Word the step as
  "grep the changed files for `github.com/` and check that every hit is a third-party project
  (`fastapi`, `encode`, `pydantic`, `python`), never this repository", so the developer doesn't
  strip useful source links to make a grep quiet.
- **N2. How the anchor works.** A GitHub heading ``### `account_not_found` `` gets the anchor
  `#account_not_found`: GitHub drops the backticks and keeps underscores. So
  `api-errors.md#account_not_found` works as a link inside the repo docs (for example from
  `architecture.md`). That is a nice way for `api-errors.md`'s intro to show the
  `type` ↔ heading convention.
- **N3. `AmountIn` as a named OpenAPI schema.** Confirmed: the `type` alias becomes
  `#/components/schemas/AmountIn`, and `AccountOpen.initial_balance` is a `$ref` plus
  `default: "0.00"`. CR 10's deposit and withdrawal bodies will reference the same schema, so
  `/docs` shows the amount rules once. This is one more reason to keep the `type` form; a plain
  assignment inlines the constraints into every field instead.
- **N4. `code in HTTPStatus` needs Python 3.12.** Before 3.12, `in` on an `Enum` class with a
  plain value raised `TypeError` (3.8 to 3.11 deprecation path). The project's
  `requires-python = ">=3.12"` makes it safe, and mypy strict accepts it.

## Verdict

**approved with changes.** Every finding of review 1 is resolved, and the two runtime claims
revision 2 rests on (`type` aliases with FastAPI and Pydantic, mypy without the plugin) hold.
No new design or architecture problem. The one Should-fix is wording: make the reinterpretation
of the "`type` links to it" acceptance criterion explicit, so the owner accepts it when approving
the plan. No further review round is needed for that change.
