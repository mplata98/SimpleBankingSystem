# Plan review

**Feature:** 001-money-and-currencies
**Round:** 2. I reviewed `request.md` and `plan.md` (revision 2) against `reviews/plan-review-1.md`.

## Follow-up on review 1

All four items are fixed:

- **S1 (mypy on tests that pass wrong types on purpose): fixed.** The test notes now explain narrow `# type: ignore[arg-type]` / `[misc]` comments, each with a reason, and ban the bare `# type: ignore`. They also cover `warn_unused_ignores` and the `Callable[[Any, Any], object]` approach for operator tests. The Reasoning, Alternatives and Risks sections match.
- **S2 (no test for the `NotImplemented` branch of the comparisons): fixed.** `test_operations_with_non_money_raise_type_error` starts with add/sub in step 6 and gets lt/le/gt/ge in step 7, so it grows with the code (TDD-friendly). The test plan row says all six operators are covered.
- **S3 (the "stored exactly" test couldn't detect normalisation): fixed.** Step 3, the test plan row and Risks now all compare `amount.as_tuple()`.
- **N1 (`require_positive` message): fixed.** The function passes `str(money)`, so the message is `Invalid amount 0.00 USD: must be positive`. The example, the `match=r"0\.00 USD: must be positive"` pattern and the Alternatives row all agree.
- **N5 (architecture status note): adopted.** The `architecture.md` row now points the status note at `features/README.md`. Both relative links are correct from their own files.

The revision history records each change accurately.

## Must fix

None. I checked the feature folder for secrets and private information (local paths, names, emails, keys) and found none.

## Should fix

None.

## Nice to know

### N1. The parameter's annotation decides whether the ignore is needed

**Where:** Test-writing notes, "Tests that deliberately break the type contract". This is a teaching point, not a plan change.

In `test_money_non_decimal_amount_raises_type_error`, the `# type: ignore[arg-type]` is needed only if the parametrized `value` is annotated as `object` (or as `float`, `str` and so on). If the developer annotates it as `Any`, mypy accepts the call. The ignore is then unused, and `warn_unused_ignores` turns it into an error.

Annotate `value: object` and keep the ignore. That states the intent honestly: "this can be anything, and passing it is deliberately wrong."

### N2. `Decimal(str)` accepts more than the plan's example strings

**Where:** Design, `parse`.

I checked these with the project's Python:

| Input to `Decimal(...)` | Result |
| --- | --- |
| `" 10.5 "` (leading and trailing spaces) | `10.5` |
| `"1_000.5"` (underscores, as in Python literals) | `1000.5` |
| `"١٠"` (Arabic-Indic digits) | `10` |

All three would pass `Money.parse`. None of this breaks an acceptance criterion: the values are exact and nothing is rounded. Tightening the rule would be a new decision for the owner, so this plan needs no change.

It does matter for CR 09, where user text reaches the API. A strict regex or Pydantic's `Decimal` parsing should handle it there. If the owner wants this behaviour pinned now, one `test_parse_valid_string_returns_money` case such as `" 10.50 "` would document it.

Related: `"sNaN"` parses too. The plan's exponent check still rejects it, because its exponent is `'N'`, not an `int`. So the non-finite guard is correct as designed. One extra parametrize case, `"sNaN"`, in `test_money_non_finite_amount_raises_invalid_amount` would be cheap insurance.

### N3. Very large exponents (follow-up to Q7)

**Where:** Q7 and Risks.

`Money.parse("1E+1000000", ...)` passes validation. `str()` on that value then builds a string about a million characters long. That is harmless for the domain, and Risks already covers the precision limit.

It is worth noting next to N2 for CR 09: an upper bound on amounts also limits the size of the input the API has to handle.

## Verdict

**approved**

Revision 2 fixes every finding from round 1 correctly, and I found no new problems. The Nice-to-know items are optional. N2 and N3 mainly feed into the CR 09 plan. The plan is ready for the owner's approval.
