# Plan review

**Feature:** `docs/project/features/002-client/` (CR-002 Client), plan revision 2
**Reviewed against:** `request.md`, `reviews/plan-review-1.md`, `docs/python-guide/06-pythonic-practices.md` (I checked the sections and lines the plan now changes), and `CLAUDE.md`.

## Round 1 items

| Item | Status | Where in plan.md |
| --- | --- | --- |
| **S1:** the guide still teaches with an imaginary `Client` | **Fixed.** A row for `06-pythonic-practices.md` is in Changes by file (line 162) and in step 7. The sections it names match the real guide: §1 line 29 `_next_id()`, §2 lines 65–82 balance example, §3 lines 122 and 127, §10 line 360. The CR 03 follow-up covers §7/§9, 07, 08 and 09. There is a new Reasoning paragraph, a new Alternatives row and a new Risk bullet. | 162–163, 206–210, 357–363, 386, 407–408 |
| **S2:** a later classmethod can't set the `Final` `id` | **Fixed.** Q11 now says CR 16 will add a keyword-only `id: UUID \| None = None` to `__init__`. It explains why with the Java `final` rule. The Reasoning section and an Alternatives row agree with it. | 43, 325–326, 385 |
| **S3:** test `match=` patterns too loose | **Fixed.** The `TypeError` tests use `re.escape("Client name must be a str")`. The invalid-name rename tests use `re.escape("Invalid client name:")`, with a sound reason: the exact reason text is already checked in step 4. The test-writing notes now include the example and the explanation. | 186–200, 222–229 |
| **N4:** duplicate-names test | **Fixed.** The test now checks that both clients are created, have equal names and have different IDs. | 182–184 |
| **Risk update** | **Fixed.** The `Final`/`__slots__` risk is marked as checked in review 1 and closed. | 404–406 |
| N2 (bonus) | Applied: the plan now says `name` must not be listed in `__slots__`, both in the guide note and in Reasoning. | 162, 293–294 |

The revision history (line 415) lists every change accurately, and the status is back to Draft.

## Must fix

None.

## Should fix

None.

## Nice to know

### N1. Keep the moved §2 balance example clearly illustrative
**Location:** plan line 162 (the §2 change) and line 362 (the reason for leaving the other balance examples until CR 03).
**What's inconsistent:** the plan leaves the balance examples in §7, §9, 07, 08 and 09 until CR 03, because rewriting them now "would mean inventing `Account`'s API ahead of CR 03's plan." But it moves the §2 balance example (`deposit()`, `_balance`) to `Account` now. That is a small piece of the same invented API.
**Suggested wording for step 7 / line 162:**
> §2: keep the guarded-balance example, rename the class to `Account` and label it "illustrative; the real `Account` arrives in CR 03". Do not add an `Account` constructor signature or currency handling here.

**Why:** the example is short and teaches the `@property` idea, so moving it now is reasonable. The label stops the owner, and the CR 03 architect, from reading it as a decision already made. This is wording only. No new review round is needed.

### N2. The guide's naming table can keep `_balance`
06 §1 line 29 lists `_balance` and `_next_id()` as examples of a leading underscore. The plan replaces only `_next_id()`, which is right. `_balance` will still be accurate once `Account` exists. I mention it so the developer doesn't change it unnecessarily.

## Checklist

- **Completeness:** each of the 6 acceptance criteria still maps to at least one named test, and nothing was lost in revision 2.
- **Architecture:** the domain code stays synchronous; `client.py` imports only the standard library and `banking.exceptions`. No change.
- **Standards:** the plan follows the guide: no getters or setters, `Final`, `@override`, a custom exception, `TypeError` for wrong types, and a module-level helper function. The test patterns follow 07 §5.
- **Steps:** there are 7 steps, each starting with a test. Step 7 now includes the guide update and handing the follow-up to the scribe.
- **Secrets / private info:** none in `request.md` or `plan.md`. The UUIDs are example values.

## Verdict

**approved.** S1–S3, N4 and the risk update are all handled correctly. N1 is an optional one-line wording change the developer can make during step 7.
