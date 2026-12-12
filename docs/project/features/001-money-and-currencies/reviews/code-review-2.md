# Code review

**Feature:** `docs/project/features/001-money-and-currencies/` (CR 01: money and currencies), round 2
**Branch:** `feature/001-money-and-currencies`, uncommitted working tree compared with `main`
**Scope:** I checked the fixes from round 1 (`reviews/code-review-1.md`: S1 and N4) and looked again at the whole diff for new problems.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 74 passed (71 before, plus 3 new parametrized cases). Coverage is 100%: 92 statements and 26 branches, none missed |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 14 files already formatted |
| `mypy` (strict) | Success: no issues found in 7 source files |
| Secrets / private info (local paths, emails, keys, personal names) in `src/`, `tests/`, the feature folder | None found |

## Round 1 fixes checked

- **S1 (fixed).** `src/banking/money.py`, `Money.parse`: an `isinstance(amount, str)` guard now raises `TypeError("Money.parse expects text, not <type>")` before `Decimal(amount)` runs. The docstring lists the new `TypeError`, and a comment explains why the runtime guard exists (type hints are not enforced at runtime). New test `tests/test_money.py:244-251`, `test_parse_non_string_raises_type_error`, is parametrized over float, int and Decimal. It uses `value: object` and a narrow `# type: ignore[arg-type]`, the same pattern as the constructor test. The "float amounts are rejected" acceptance criterion is now fully met on both ways of building `Money`.
- **N4 (fixed).** `tests/test_money.py:76-78` now uses `match=re.escape(amount) + ": more than 2 decimal places"`, and `re` is imported.

## Must fix

None.

## Should fix

None.

## Nice to know

### N1. The two ways of building `Money` now follow the same rule
Before this fix, the constructor and `Money.parse` behaved differently for a float. Now both have a runtime type guard. Keep this in mind for later CRs: each public entry point that takes untrusted input needs its own runtime type check, because Python does not enforce hints the way Java's compiler enforces signatures. Mypy only protects typed callers. In CR 09, Pydantic will do this job at the HTTP boundary, but the domain guard stays as the last line of defence.

### N2. `match="text"` is fine, but it matches only one word
`tests/test_money.py:250`: `pytest.raises(TypeError, match="text")` passes for any `TypeError` whose message contains "text". This is enough here, because nothing else in `parse` raises `TypeError` before the guard. A slightly more precise pattern would be `match="expects text, not float"`, but then the test would need the type name per parametrized case. No action needed.

The other round 1 items (N1 to N3 and N5 to N8) are unchanged and need no action. The orchestrator's decision recorded in `notes.md` still applies: the upper bound on amounts and `parse` leniency are deferred to CR 03/09.

## Plan deviations

| # | Deviation | Assessment |
| --- | --- | --- |
| 1 to 5 | Same as round 1 (exact `__all__` pin, `is not` for currency comparison, extra test cases, shorter ids, `value: object` annotation) | **Justified** (see `code-review-1.md`). |
| 6 | Runtime `str` guard in `Money.parse` and a `TypeError` test. These are not in `plan.md`; they come from code review 1, S1 | **Justified.** This closes the gap against the "float is rejected" criterion. The scribe should record it in `notes.md` as a review-driven change. |
| 7 | `re.escape` in the decimal-places test (code review 1, N4) | **Justified.** A test-only precision fix. |

## Verdict

**ready.** Both round 1 items are applied correctly, all checks pass with 100% coverage, and there are no new Must fix or Should fix findings.
