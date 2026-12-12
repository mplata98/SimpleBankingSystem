# Notes for CR-001: Money and currencies

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-12 / 2026-12-12
- **Commit:** `feat: add money and currencies (CR-001)` (on branch `feature/001-money-and-currencies`; the hash is in `git log` for this file)

Built the money foundation of the banking system: a `Currency` `StrEnum` (USD, EUR, PLN) and a frozen, slotted `Money` dataclass that accepts only a `Decimal` amount with at most 2 decimal places (never rounded, no `float`), rejects NaN/Infinity, and raises `CurrencyMismatchError` for arithmetic and ordering across currencies. Added the `BankingError` exception hierarchy (`InvalidAmountError`, `CurrencyMismatchError`), a `Money.parse` entry point for text input, a `require_positive` guard for operations, and re-exported the public names from `banking`.

The owner pushes the branch and opens the PR into `main`. CR 02 will be stacked on this branch (its branch is created from `feature/001-money-and-currencies`, not from `main`), so it may need a rebase onto `main` after this PR merges (log entry 6).

## What changed

| File | Change |
| --- | --- |
| `src/banking/money.py` (new, 173 lines) | `Currency` `StrEnum`, `Money` frozen slotted dataclass with validation, `__repr__`/`__str__`, `+`/`-` and ordering, `Money.parse`, `require_positive` |
| `src/banking/exceptions.py` (new, 32 lines) | `BankingError` base, `InvalidAmountError(amount, reason)`, `CurrencyMismatchError(left, right)`; `Money` imported under `TYPE_CHECKING` to avoid an import cycle |
| `src/banking/__init__.py` | Re-exports the six public names and lists them in `__all__` (plus `__version__`) |
| `tests/test_money.py` (new, 251 lines) | Tests for every acceptance criterion: construction, decimal places, non-finite values, type errors, `str`/`repr`, arithmetic, ordering, equality/hash, `parse`, `require_positive` |
| `tests/test_exceptions.py` (new, 31 lines) | Exceptions derive from `BankingError`; messages name the amount/reason and both currencies |
| `tests/test_package.py` | Replaces the placeholder docstring; adds a test that pins the exact `__all__` |
| `docs/project/architecture.md` | Status note now "in progress" with a link to the feature backlog; Money bullet expanded with construction, decimal-place, comparison and zero/negative rules |
| `docs/project/features/001-money-and-currencies/request.md` | CR moved unchanged from `docs/project/inbox/01-money-and-currencies.md` |
| `docs/project/features/001-money-and-currencies/plan.md`, `reviews/` (4 reports), `notes.md` | Feature record: plan (revision 2), plan reviews 1 and 2, code reviews 1 and 2, this log |
| `docs/project/features/README.md` | Backlog row for 001 added and kept current; now Done |

## Decisions and deviations from the plan

Design decisions (plan defaults for open questions, approved by the owner in entry 6):

- Q1: `==` across currencies returns `False`; only arithmetic and ordering raise `CurrencyMismatchError`, so `Money` stays usable in sets and dicts.
- Q2: `Decimal("10.500")` is rejected (decimal places are checked on the exponent, even for trailing zeros).
- Q3 / Q4: `float` and `int` amounts raise `TypeError` (programming error), not `InvalidAmountError`.
- Q5: text input goes through `Money.parse(str, Currency)`, which maps `decimal.InvalidOperation` to `InvalidAmountError` (chained with `from err`).
- Q6: `Money` may be zero or negative; positivity is checked by `require_positive` only.
- Q7: no maximum amount (deferred to CR 03/09).
- Q8: public names re-exported from `banking/__init__.py` with `__all__`.
- Q9: `__str__` format like `"-3.00 EUR"`; `__repr__` hand-written.
- Quoted forward references instead of `from __future__ import annotations` (PEP 749).
- Process: branching from local `main` without a successful `git pull` (no credentials; local `main` already had PRs #2 and #3), entry 1.
- Process: owner chose stacked branches (CR 02 from this branch, CR 03 from the CR 02 branch), a deliberate deviation from the "branch from up-to-date `main`" rule, entry 6.

Deviations from `plan.md` during implementation (entry 7), all judged justified by code reviews 1 and 2:

1. `test_public_names_are_importable_from_package` pins the exact `__all__` (six names plus `__version__`) instead of checking membership, because the alternatives either failed mypy strict or needed logic in the test.
2. `_require_same_currency` compares currencies with `is not` rather than `!=`, since `Currency` members are enum singletons.
3. Extra test cases beyond the plan: valid amounts `"0"`, `"-3.25"`, `"0.01"`, `"1E+2"`; `parse` failures `"abc"`, `""`, `"10,50"`, `"1.2.3"`; `"sNaN"` in the non-finite test (plan review 2, N2); the `TypeError` tests use `match="Decimal"` / `match="Currency"`.
4. Shorter `parametrize` ids in the ordering test, to stay within the line-length limit.
5. `value: object` annotation with a narrow `# type: ignore[arg-type]` in the non-`Decimal` amount test (from plan review 2, N1).

Review-driven changes, not in `plan.md` (entry 9; code review 2 judged both justified):

6. Runtime `isinstance(amount, str)` guard in `Money.parse` raising `TypeError`, plus `test_parse_non_string_raises_type_error` (float, int, `Decimal`). Source: code review 1, S1. Reason: `Decimal(10.5)` does not raise, so a `float` reached validation and gave a misleading "more than 2 decimal places" error; the guard closes the gap against the "float amounts are rejected" criterion.
7. `re.escape(amount)` in the decimal-places test's `match=`. Source: code review 1, N4. Reason: test-only precision fix.

Not applied: plan review 2 N2's `" 10.50 "` parse case (whitespace, underscores and non-ASCII digits accepted by `Decimal(str)` are left as they are, deferred to CR 09).

## Review outcome

No Must-fix findings in any round.

| Review | Finding | Resolution |
| --- | --- | --- |
| Plan review 1 | S1: mypy strict checks `tests/`; tests passing wrong types on purpose need guidance | Plan revision 2: narrow `# type: ignore[code]` with a reason, never bare; operator tests typed `Callable[[Any, Any], object]` |
| Plan review 1 | S2: `NotImplemented` branches of `<`, `<=`, `>`, `>=` uncovered | Plan revision 2: one parametrized `test_operations_with_non_money_raise_type_error` over all six operators |
| Plan review 1 | S3: "stored exactly" check used `==`, which ignores Decimal scale | Plan revision 2: compare `amount.as_tuple()` |
| Plan review 2 | No Must fix or Should fix | Approved; N1 and part of N2 applied during implementation |
| Code review 1 | S1: `Money.parse` accepted a `float` at runtime | Fixed in Fixes 1: `isinstance(amount, str)` guard raising `TypeError`, plus a parametrized test; N4 (`re.escape`) also applied |
| Code review 2 | No Must fix or Should fix | Confirmed S1 and N4 fixed; no further round |

## Tests

- 74 tests pass (28 test functions, parametrized: 23 in `test_money.py`, 3 in `test_exceptions.py`, 2 in `test_package.py`).
- Coverage 100% of `banking` (92 statements, 26 branches, 0 missed); required minimum is 90%.
- `ruff check .`: all checks passed. `ruff format --check .`: 14 files already formatted. `mypy` (strict): no issues in 7 source files. Re-run by the scribe at 2026-12-12 17:29.

## Lessons learned

- **Money as `Decimal`, never `float`:** `Decimal(0.1)` carries the binary expansion, and `Decimal(float)` does not raise, which is why `Money.parse` needed its own type guard. See [06 §10 Common traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
- **Frozen, slotted dataclasses for value objects**, with generated `__eq__`/`__hash__` and hand-written `__repr__`/`__str__`. See [06 §3 Data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **Enums for fixed choices** (`Currency`) and `@typing.override` on overridden dunder methods. See [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **Custom exception hierarchy** with one `BankingError` base, and exception chaining (`raise ... from err`) when translating `InvalidOperation`. See [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions).
- **Public API in `__init__.py` with `__all__`.** See [06 §12 Modules, imports and project structure](../../../python-guide/06-pythonic-practices.md#12-modules-imports-and-project-structure).
- **Testing errors and parametrizing:** `pytest.raises(..., match=re.escape(...))`, one parametrized test instead of copy-paste. See [07 §5 `pytest.raises`](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises) and [07 §6 Parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Branch coverage counts `NotImplemented` paths:** plan review 1 S2 found untested branches before any code existed. See [07 §9 Coverage](../../../python-guide/07-testing.md#9-coverage).
- **mypy strict covers tests too**, so deliberate wrong-type tests need narrow `# type: ignore[code]`, and `warn_unused_ignores` flags stale ones. See [04 mypy](../../../python-guide/04-dev-tools.md#mypy-static-type-checking) (the test-specific part is not in the guide yet; see follow-ups).
- **AI workflow: reviewing the plan pays off.** Three Should-fix items were caught at plan stage, before any code; code review then found one real gap (S1) against an acceptance criterion. See [Claude guide 05, The flow](../../../claude-guide/05-feature-workflow.md#the-flow).
- **AI workflow: stacked feature branches** chosen by the owner to keep working before PRs merge. See [Claude guide 05, Branches and pull requests](../../../claude-guide/05-feature-workflow.md#branches-and-pull-requests) (stacking itself is not described yet; see follow-ups).

## Follow-ups

1. CR 02 is stacked on `feature/001-money-and-currencies`; after this PR merges into `main`, rebase the CR 02 branch (and later CR 03) onto `main`.
2. Add an upper bound on amounts and a regression test for `Decimal` context rounding with huge values (for example `1E+30 + 0.01` loses the cent; `Money.parse("1E+1000000", ...)` is accepted). Inputs: plan review 2 N3, code review 1 N2; target CR 03 or CR 09.
3. Decide whether `Money.parse` should reject surrounding whitespace, underscores (`"1_000.5"`) and non-ASCII digits, which `Decimal(str)` accepts; pin the decision with tests. Inputs: plan review 2 N2, code review 1 N8; target CR 09 (HTTP boundary, Pydantic).
4. Map `TypeError` for float amounts at the API boundary deliberately (Pydantic should reject floats before they reach `Money`). Input: plan review 1 N2; target CR 09.
5. Python guide update: add a section on operator overloading in value objects (`__add__`, ordering methods, returning `NotImplemented`), not covered yet (plan review 1 N4).
6. Python guide update: add `Decimal` details (exponent/scale, `as_tuple()`, `==` ignoring scale, NaN/sNaN, `StrEnum`) to the money section of page 06.
7. Python guide update: explain `TYPE_CHECKING` imports for breaking import cycles, and using narrow `# type: ignore[code]` in tests under mypy strict (page 04 or 07).
8. Claude guide update: describe stacked feature branches (when the owner may choose them and the rebase that follows) in [05-feature-workflow.md](../../../claude-guide/05-feature-workflow.md).
9. `request.md` links to `../requirements.md`, which does not resolve from the feature folder (plan review 1 N5). CRs are not rewritten; consider having `/implement-cr` or the CR template use a path that works after the move.
10. Optional: custom exceptions with a custom `__init__` do not survive `copy`/`pickle` (code review 1 N3); revisit only if exceptions ever cross process boundaries.

`docs/project/architecture.md` was updated in this feature; no architecture follow-up needed.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner), 2026-12-12 17:08

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/001-money-and-currencies` created from local `main` at `6e793cf`.
  - `git pull --ff-only` failed because the shell has no GitHub credentials; local `main` already contained the merged requirements and release-please PRs (#2, #3).
  - CR moved unchanged from `docs/project/inbox/01-money-and-currencies.md` to `request.md` (staged as a 100% rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template.
- **Decisions:** Branching from local `main` without a successful pull was accepted, because local `main` already had PRs #2 and #3; the owner's run request was treated as approval to continue.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-12 17:14

- **Outcome:** `plan.md` written, status Draft; nine open questions listed, each with a default.
- **What happened:**
  - `Currency` designed as a `StrEnum` with explicit upper-case values `USD`, `EUR`, `PLN`.
  - `Money` designed as `@dataclass(frozen=True, slots=True)` with `amount: Decimal` and `currency: Currency`. `__post_init__` raises `TypeError` for a non-`Decimal` amount (float, int, bool, str) or a non-`Currency` currency, and `InvalidAmountError` for NaN/Infinity or more than 2 decimal places (exponent < -2). It never rounds.
  - Hand-written `__repr__` / `__str__`; `__add__`, `__sub__`, `__lt__`, `__le__`, `__gt__`, `__ge__` return `NotImplemented` for non-`Money` and raise `CurrencyMismatchError` on mismatched currencies; `__eq__` / `__hash__` come from the dataclass. `Money.parse(str, Currency)` classmethod maps `decimal.InvalidOperation` to `InvalidAmountError`. Module-level `require_positive(money)` for operations.
  - `exceptions.py`: `BankingError` base, `InvalidAmountError(amount, reason)`, `CurrencyMismatchError(left, right)`.
  - Planned files: new `src/banking/money.py`, `src/banking/exceptions.py`, `tests/test_money.py`, `tests/test_exceptions.py`; changed `src/banking/__init__.py`, `tests/test_package.py`, `docs/project/architecture.md`.
- **Decisions:** (proposed defaults, pending plan review and owner approval)
  - Quoted forward references instead of `from __future__ import annotations` (PEP 749).
  - Q1: `==` across currencies returns `False`; only ordering raises `CurrencyMismatchError`.
  - Q2: `Decimal("10.500")` rejected (more than 2 decimal places, even if trailing zero).
  - Q3: `float` amount raises `TypeError`. Q4: `int` amount also rejected.
  - Q5: text input goes through `Money.parse`.
  - Q6: `Money` may be zero or negative; positivity is checked only by `require_positive`.
  - Q7: no maximum amount.
  - Q8: re-export public names from `banking/__init__.py` with `__all__`.
  - Q9: `__str__` format like `"-3.00 EUR"`.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-12 17:17

- **Outcome:** Approved with changes; no Must fix, three Should fix (S1 to S3), seven Nice to know (N1 to N7).
- **What happened:**
  - Reviewer spot-checked the plan's key claims in a throwaway script with mypy --strict (hand-written `__repr__` survives `slots=True`, `Decimal("10.500")` exponent is -3, hash equal across scales, `NotImplemented` returns type-check); all held. Secrets/private-info check of the feature folder found nothing.
  - S1: mypy strict also checks `tests/`, so four planned tests that pass wrong types on purpose would fail (`[arg-type]`, `[operator]`, `[misc]`); plan needs guidance on narrow `# type: ignore[code]` with a reason, never a bare ignore.
  - S2: only `+` and `-` had a non-`Money` operand test; the `NotImplemented` branches of `__lt__`, `__le__`, `__gt__`, `__ge__` were uncovered (coverage counts branches). Fix: one parametrized test over all six operators.
  - S3: the "stored exactly, never normalised" check used `==`, which ignores Decimal scale; compare `amount.as_tuple()` (or `repr`) instead.
  - N1: `require_positive` message example (`0.00`) does not match the code (`Invalid amount 0: ...`, no currency). N5: the moved `request.md` links to `../requirements.md`, which no longer resolves from the feature folder. Other notes (N2 float/API mapping for CR 09, N3 `TYPE_CHECKING` cycle, N4 guide pages for operator overloading, N6 dataclass equality tests, N7 `Self` vs `"Money"`) need no plan change.
- **Decisions:**
  - Orchestrator: the architect revises the plan (revision 1) to fold in S1, S2, S3 and N1 before the plan goes to the owner, as the reviewer asked.
  - N5: `request.md` is not rewritten (CRs stay unchanged); the broken relative link to `requirements.md` is recorded here only.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md)

### 4. Plan revision 1 (architect), 2026-12-12 17:21

- **Outcome:** `plan.md` revised to revision 2, status Draft; Should fix S1 to S3 and notes N1, N5 addressed.
- **What happened:**
  - S1: test notes now require a narrow `# type: ignore[arg-type]` or `[misc]` with a written reason for tests that pass wrong types on purpose; operator tests type their parameter as `Callable[[Any, Any], object]` and need no ignore. mypy's `warn_unused_ignores` will flag any ignore that becomes stale.
  - S2: `test_add_or_subtract_non_money_raises_type_error` renamed `test_operations_with_non_money_raise_type_error`; it covers `add`/`sub` in step 6 and is extended to `lt`/`le`/`gt`/`ge` in step 7.
  - S3: the "stored exactly, never normalised" test compares `amount.as_tuple()` instead of `==`.
  - N1: `require_positive` raises `InvalidAmountError(str(money), "must be positive")`, so the message reads `Invalid amount 0.00 USD: must be positive`; example and `match=` aligned.
  - N5: the plan applies this to `architecture.md`: its status note will link to `features/README.md` for per-CR status. (The reviewer's N5 was about the broken `../requirements.md` link in `request.md`; that link stays as recorded in entry 3.) Two rows added to Alternatives and two to Risks; revision history updated.
- **Decisions:** Design, public signatures, defaults for Q1 to Q9 and step order unchanged. N2, N3, N4, N6, N7 need no plan change.
- **Artifacts:** [plan.md](plan.md) (revision 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan review 2 (python-reviewer), 2026-12-12 17:21

- **Outcome:** Approved; no Must fix, no Should fix, three Nice to know (N1 to N3). Plan status set to Reviewed; waiting for owner approval.
- **What happened:**
  - Reviewer confirmed round-1 items S1, S2, S3, N1 and N5 fixed in revision 2, and the revision history accurate.
  - Secrets/private-info check of the feature folder found nothing.
  - N1: the `# type: ignore[arg-type]` in `test_money_non_decimal_amount_raises_type_error` is only needed if the parametrized `value` is annotated `object`; annotated `Any`, the ignore becomes unused and `warn_unused_ignores` fails. Recommendation: annotate `value: object` and keep the ignore.
  - N2: `Decimal(str)` (so `Money.parse`) accepts surrounding whitespace (`" 10.5 "`), underscores (`"1_000.5"`), non-ASCII digits (Arabic-Indic) and `"sNaN"`; the exponent check still rejects `sNaN` (exponent `'N'`). Optional: add `"sNaN"` to `test_money_non_finite_amount_raises_invalid_amount` and a `" 10.50 "` parse case to pin behaviour.
  - N3: `Money.parse("1E+1000000", ...)` passes validation and its `str()` is about a million characters; relevant to an upper bound on amounts (Q7) in CR 09.
- **Decisions:** Orchestrator set `plan.md` status to Reviewed. No plan change required; N2 and N3 are inputs for the CR 09 plan, and tightening `parse` would be a new owner decision.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md) (revision 2, Reviewed)

### 6. Plan approved (owner), 2026-12-12 17:22

- **Outcome:** Plan approved by the owner ("Approve and stack"); `plan.md` status set to Approved; feature status In progress.
- **What happened:**
  - Owner approved `plan.md` revision 2 as reviewed, accepting the architect's defaults for all open questions Q1 to Q9 (see entry 2).
  - No plan changes were requested; the reviewer's round-2 Nice to know items (N1 to N3, entry 5) were not turned into plan changes.
  - Owner chose to stack the branches for CR 02 and CR 03 on the previous feature branches instead of waiting for each PR to merge into `main`.
- **Decisions:**
  - Open questions Q1 to Q9 settled with their defaults, as listed in entry 2.
  - Stacked branches: the CR 02 branch will be created from `feature/001-money-and-currencies` and the CR 03 branch from the CR 02 branch, so work can continue before earlier PRs merge. This deviates from the "branch from an up-to-date `main`" rule in `CLAUDE.md` by the owner's explicit choice; each stacked branch may need a rebase onto `main` after the earlier PR merges.
- **Artifacts:** [plan.md](plan.md) (revision 2, Approved), [reviews/plan-review-1.md](reviews/plan-review-1.md), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 7. Implementation (developer), 2026-12-12 17:25

- **Outcome:** Implemented test-first in the plan's 9 steps; 71 tests pass, coverage 100% (90 statements, 24 branches); `ruff check`, `ruff format --check` and `mypy` (strict) clean (as reported by the developer).
- **What happened:**
  - `Currency` `StrEnum`; `exceptions.py` with `BankingError`, `InvalidAmountError`, `CurrencyMismatchError` (`Money` imported under `TYPE_CHECKING` to avoid a cycle).
  - `Money` frozen slotted dataclass; `__post_init__` checks `Decimal` type, `Currency` type, non-finite values (including sNaN, detected by a non-int exponent) and exponent < -2. Hand-written `__repr__` / `__str__` marked `@override`; `__eq__` / `__hash__` from the dataclass; `__add__` / `__sub__` via `_require_same_currency`; four ordering methods.
  - `Money.parse` classmethod maps `decimal.InvalidOperation` to `InvalidAmountError(..., "not a number")` with `from err`; `require_positive` passes `str(money)`.
  - `banking/__init__.py` re-exports six names with `__all__` (plus `__version__`); `architecture.md` status note links `features/README.md` and the Money bullet is updated.
  - Plan review 2 optional notes applied: `value: object` annotation (N1) and an `"sNaN"` test case (part of N2). The `" 10.50 "` parse case from N2 was not added.
- **Decisions:** Four deviations from the plan, listed in "Decisions and deviations from the plan" above (exact `__all__` pin; `is not` for enum comparison; extra test cases; shorter parametrize ids). Plan review 2 N2 (`Decimal` accepts spaces, underscores, non-ASCII digits) and N3 (huge exponents) deferred to the CR 09 plan.
- **Artifacts:** new [money.py](../../../../src/banking/money.py), [exceptions.py](../../../../src/banking/exceptions.py), [test_money.py](../../../../tests/test_money.py), [test_exceptions.py](../../../../tests/test_exceptions.py); modified [`__init__.py`](../../../../src/banking/__init__.py), [test_package.py](../../../../tests/test_package.py), [architecture.md](../../architecture.md). `git diff --stat` (tracked): `architecture.md` +19/-5, `features/README.md` +1/-1, `__init__.py` +16/-2, `test_package.py` +23/-4; new files: `money.py` 169 lines, `exceptions.py` 32, `test_money.py` 238, `test_exceptions.py` 31.

### 8. Code review 1 (python-reviewer), 2026-12-12 17:27

- **Outcome:** Verdict ready; no Must fix, one Should fix (S1), eight Nice to know (N1 to N8).
- **What happened:**
  - Reviewer ran the checks: 71 tests pass, coverage 100% (90 statements, 24 branches), `ruff check`, `ruff format --check` and `mypy` (strict) clean; no secrets or private information found. Every acceptance criterion is implemented and tested, except a gap in the "float is rejected" criterion (S1).
  - S1: `Money.parse` accepts a `float` at runtime, because `Decimal(10.5)` does not raise `InvalidOperation`; `Money.parse(0.1, ...)` gives a confusing "more than 2 decimal places" error with the full binary expansion. Fix: an `isinstance(amount, str)` guard raising `TypeError`, plus a parametrized test (float, int, Decimal).
  - Nice to know: N1 `is not` for enum members is correct; N2 28-digit `Decimal` context rounding can lose a cent with huge amounts (`1E+30 + 0.01`), regression test for the upper bound in CR 03/09; N3 custom exception `__init__` breaks `copy`/`pickle` (irrelevant here); N4 the decimal-places test's `match=` should use `re.escape(amount)`; N5 exact `__all__` pin is fine; N6 `require_positive` success test without `assert` is idiomatic; N7 the `StrEnum` test pins behaviour correctly; N8 `parse` accepts whitespace and underscores (already deferred to CR 09).
  - All 5 plan deviations judged justified (exact `__all__` pin, `is not`, extra test cases, shorter ids, `value: object` annotation); no undocumented deviations; `architecture.md` updated as planned.
  - `git status` / `git diff --stat` unchanged since entry 7 (review made no code changes).
- **Decisions:** Orchestrator: a fix round (developer) applies S1 and N4, because S1 closes the only gap against the "float is rejected" criterion and N4 is a one-line consistency fix. N1 to N3 and N5 to N8 are left as they are; the upper bound on amounts (N2) and `parse` leniency (N8) remain deferred to CR 03/09.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md); code under review: [money.py](../../../../src/banking/money.py), [test_money.py](../../../../tests/test_money.py)

### 9. Fixes 1 (developer), 2026-12-12 17:27

- **Outcome:** Code review 1 S1 and N4 applied; 74 tests pass, coverage 100% (92 statements, 26 branches); `ruff check`, `ruff format --check` and `mypy` (strict) clean (as reported by the developer).
- **What happened:**
  - S1, test-first: `test_parse_non_string_raises_type_error`, parametrized over `10.5` (float), `10` (int) and `Decimal("10.50")`, first failed with `DID NOT RAISE`.
  - `Money.parse` now starts with an `isinstance(amount, str)` guard raising `TypeError(f"Money.parse expects text, not {type(amount).__name__}")`; the docstring's Raises section documents it, with a short comment on why (a `float` would otherwise reach `Decimal()` and give a misleading "more than 2 decimal places" error).
  - N4: the decimal-places test now uses `match=re.escape(amount) + ": more than 2 decimal places"`.
  - Other Nice to know items (N1 to N3, N5 to N8) left unchanged, as decided in entry 8.
  - Checked: `git status` shows the same file set as entry 8; `money.py` is now 173 lines (was 169), `test_money.py` 251 (was 238). Both are untracked, so they don't appear in `git diff --stat`.
- **Decisions:** None; no deviations from the plan.
- **Artifacts:** [money.py](../../../../src/banking/money.py), [test_money.py](../../../../tests/test_money.py); review addressed: [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Code review 2 (python-reviewer), 2026-12-12 17:28

- **Outcome:** Verdict ready; no Must fix, no Should fix, two Nice to know (N1, N2).
- **What happened:**
  - Reviewer confirmed code review 1 S1 (`str` guard in `Money.parse` with a docstring entry, a comment, and the parametrized `TypeError` test at `tests/test_money.py:244-251`) and N4 (`re.escape` at `tests/test_money.py:76-78`) fixed.
  - Reviewer's checks: 74 tests pass, coverage 100% (92 statements, 26 branches); `ruff check`, `ruff format --check` (14 files) and `mypy` strict (7 source files) clean; no secrets or private information found in `src/`, `tests/` or the feature folder.
  - N1: the constructor and `Money.parse` now both have a runtime type guard; each public entry point taking untrusted input needs its own, since type hints are not enforced at runtime (Pydantic covers the HTTP boundary in CR 09). N2: `match="text"` is loose but sufficient; no action.
  - Plan deviations 1 to 5 still justified; 6 (`str` guard, from code review 1 S1) and 7 (`re.escape`, from code review 1 N4) judged justified and to be recorded as review-driven changes (done in the deviations section above).
  - `git status` and `git diff --stat` unchanged since entry 9 (review made no code changes).
- **Decisions:** No further fix round. Round 1 items N1 to N3 and N5 to N8 remain as decided in entry 8; the upper bound on amounts and `parse` leniency stay deferred to CR 03/09.
- **Artifacts:** [reviews/code-review-2.md](reviews/code-review-2.md); code reviewed: [money.py](../../../../src/banking/money.py), [test_money.py](../../../../tests/test_money.py)

### 11. Final checks (orchestrator), 2026-12-12 17:28

- **Outcome:** All checks pass; feature waits for the owner's commit approval (status Code review).
- **What happened:**
  - `pytest --cov=banking`: 74 passed, coverage 100%.
  - `ruff check .`, `ruff format --check .` and `mypy` (strict): clean.
  - Working tree (checked with `git status`): modified `architecture.md`, `features/README.md`, `src/banking/__init__.py`, `tests/test_package.py`; CR staged as a rename to `request.md`; untracked `money.py`, `exceptions.py`, `test_money.py`, `test_exceptions.py` and the feature folder files. `git diff --stat` (tracked): 4 files, +59/-12.
- **Decisions:** None.
- **Artifacts:** [notes.md](notes.md), [reviews/code-review-2.md](reviews/code-review-2.md)

### 12. Commit approved (owner), 2026-12-12 17:29

- **Outcome:** Owner approved the commit ("yes"); feature status Done.
- **What happened:**
  - Owner approved committing CR 01 with the message `feat: add money and currencies (CR-001)` on branch `feature/001-money-and-currencies`, and moving on to CR 02.
  - Scribe re-ran the checks before the commit: 74 passed, coverage 100% (92 statements, 26 branches); `ruff check .`, `ruff format --check .` and `mypy` clean.
  - `git status` unchanged since entry 11; `git diff --stat` (tracked): 5 entries including the staged rename, +59/-12; new files untracked until staged for the commit.
  - Summary sections above the log filled in.
- **Decisions:** The commit is made right after this entry, so the record is committed with the code; the owner pushes the branch and opens the PR into `main`. CR 02 will be stacked on this branch (owner's choice, entry 6).
- **Artifacts:** [notes.md](notes.md), [plan.md](plan.md), [reviews/](reviews/), [features/README.md](../README.md)
