# Notes for CR-002: Client

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-12 / 2026-12-12
- **Commit:** `feat: add client (CR-002)` on branch `feature/002-client` (stacked on `feature/001-money-and-currencies`; hash not known when this was written)

Added the second synchronous domain class, `Client`, in `src/banking/client.py`: a plain slotted
class with a `Final` `uuid4()` ID, a read-only `name` property that changes only through
`rename()`, and a plain `status` attribute holding the new `ClientStatus` `StrEnum` (`ACTIVE`,
`CLOSED`). Invalid names raise the new `InvalidClientNameError`, whose message never contains the
name. Guide page 06 was updated so its examples match the real `Client`.

## What changed

| File | Change |
| --- | --- |
| `src/banking/client.py` | New: `ClientStatus`, `Client` (`__slots__`, `id: Final[UUID]`, read-only `name`, `rename()`, plain `status`, `__repr__`/`__str__`), `MAX_NAME_LENGTH`, private `_validated_name()`. |
| `src/banking/exceptions.py` | Added `InvalidClientNameError(reason)`, a `BankingError` whose message omits the name. |
| `src/banking/__init__.py` | Re-exports `Client`, `ClientStatus`, `InvalidClientNameError`; `__all__` extended (Q10). |
| `tests/test_client.py` | New: tests for every acceptance criterion (ID, stripping, empty/too-long names with 100/101 boundaries, `TypeError`, rename, failed rename keeps old name, duplicates, status, repr/str, slots). |
| `tests/test_exceptions.py` | Tests for `InvalidClientNameError` (subclass of `BankingError`, message, `reason`). |
| `tests/test_package.py` | Exact `__all__` test extended with the three new names. |
| `docs/project/architecture.md` | Status line now lists CR 02; `Client` bullet expanded with the implemented design. |
| `docs/python-guide/06-pythonic-practices.md` | §1 `_validated_name()` replaces `_next_id()`; §2 uses `Client.status` / `Client.name` + `rename()`, balance example moved to an illustrative `Account` (read-only `balance -> Money`); §3 value object vs entity, `__slots__`, UUID repr; §10 class-level ID counter trap with imports. |
| `docs/project/inbox/02-client.md` → `docs/project/features/002-client/request.md` | CR moved unchanged. |
| `docs/project/features/002-client/` (`plan.md`, `notes.md`, `reviews/`) | Feature record: plan (revision 2), three review reports, this log. |
| `docs/project/features/README.md` | Backlog row for 002. |

## Decisions and deviations from the plan

- **Stacked branch:** `feature/002-client` was created from `feature/001-money-and-currencies`, not `main`, because CR 02 needs CR 01's `BankingError` and CR 01 was not merged yet (owner, step 1).
- **Open-question defaults Q1 to Q11 accepted as written** (owner, step 6). The most important: no name in the error message because names are personal data (Q1); length counted after stripping, in code points, 100 allowed and 101 rejected (Q2); no control-character or inner-whitespace rules yet (Q3, deferred to CR 09); `id` as a `Final` attribute (Q4); `status` as a plain attribute until CR 14 (Q5); identity equality (Q6); `TypeError` for non-`str` names (Q7); upper-case `StrEnum` values (Q8).
- **Q11 corrected in plan review 1 (S2):** a classmethod cannot assign a `Final` `id` after construction, so CR 16 will add a keyword-only `id: UUID | None = None` to `__init__` instead.
- **`Final` + `__slots__` risk closed:** verified with mypy strict by the reviewer in plan review 1 before any code was written.
- **Guide 06 fixed in this CR (plan review 1 S1):** its examples otherwise contradicted the real `Client`. The remaining balance examples in 06 §7/§9 and pages 07, 08, 09 were deferred to CR 03, because they need `Account`.
- **Implementation deviations (wording only, judged justified in code review 1):** the guide 06 §2 getter/setter and plain-attribute examples use `Client.status` instead of `name`, since `name` is now a read-only property; links to `client.py` and `money.py` added in the guide. No design deviations.
- **Not justified, then fixed:** the 06 §2 illustrative `Account` snippet first kept an outdated `Decimal` balance and `deposit()` signature (code review 1 S1); trimmed to a read-only `balance -> Money` in fixes 1.
- **No code review 2:** code review 1 said the docs-only fix did not need a re-review.
- **Process:** from step 8 on, the owner's standing instruction "Run every cr staggered on the old branch. Bypass permissions" pre-approves plan and commit approvals for the remaining CRs; the agent steps still run. This commit was approved under it.

## Review outcome

No Must-fix findings in any review.

| Review | Finding | Resolution |
| --- | --- | --- |
| Plan review 1 | S1: guide 06 §2/§3/§10 (and 07/08/09) examples contradict the new `Client` | Plan revision 2 added guide 06 changes to this CR; 06 §7/§9, 07, 08, 09 deferred to CR 03 (follow-up 1). |
| Plan review 1 | S2: Q11 wording wrong (classmethod cannot set a `Final` `id`) | Q11 reworded in revision 2 (keyword-only `id` in `__init__` for CR 16). |
| Plan review 1 | S3: loose `pytest.raises(match=...)` patterns | Exact `re.escape` patterns in the plan and in `tests/test_client.py`. |
| Plan review 1 | N4: duplicate-names test should assert equal names | Applied (equal names, different IDs). |
| Plan review 2 | No Must/Should fix; N1 label §2 `Account` example as illustrative, N2 keep `_balance` in §1 | Both applied in implementation. |
| Code review 1 | S1: §2 illustrative `Account` snippet kept `Decimal` balance and `deposit()` | Fixed in fixes 1 (read-only `balance -> Money` only). |
| Code review 1 | N2: docstrings hard-code "100"; N4: §10 snippet missing imports | Both fixed in fixes 1. |

## Tests

- 108 tests pass (including the new `tests/test_client.py`, 32 cases from 19 test functions with parametrize).
- Coverage 100% statements and branches for the whole package, including the changed `client.py`, `exceptions.py` and `__init__.py` (132 statements, 32 branches at code review 1).
- `ruff check`, `ruff format --check` and `mypy` (strict) clean.

## Lessons learned

- **Entity vs value object:** `Client` is a plain class with identity equality, while `Money` is a frozen dataclass with value equality; defining `__eq__` without `__hash__` would make a class unhashable. See [06 §3 Data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **Read-only property plus a domain verb** (`name` + `rename()`) instead of a validating setter, and **when not to use a property** (`status` stays a plain attribute until it has rules). See [06 §2 Getters, setters and `@property`](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property).
- **`__slots__`:** fixes the attribute set (typos raise `AttributeError`); a property name must not also be a slot. See [06 §3](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **`typing.Final` is checked by mypy only**, not at runtime, and a `Final` attribute can only be set in `__init__` (like Java `final` fields). See [06 §8 Typing](../../../python-guide/06-pythonic-practices.md#8-typing).
- **IDs from `uuid4()` instead of a class-level counter** (hidden global state). See [06 §10 Common traps](../../../python-guide/06-pythonic-practices.md#10-common-traps).
- **Eval-able `__repr__` for enums:** hand-writing `ClientStatus.ACTIVE` because the enum's own `repr` is `<ClientStatus.ACTIVE: 'ACTIVE'>`. See [06 §3 `__repr__` vs `__str__`](../../../python-guide/06-pythonic-practices.md#__repr__-vs-__str__).
- **Personal data stays out of exception messages**, since messages end up in logs. See [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions) (the privacy point is not in the guide yet; see follow-ups).
- **`TypeError` for programming errors vs a domain exception for bad user input.** See [06 §7 Exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions).
- **Testing:** boundary pairs (100/101, with padded variants), a failed operation has no side effects, `re.escape` in every `match=`. See [07 §5 `pytest.raises`](../../../python-guide/07-testing.md#5-testing-errors-with-pytestraises) and [07 §6 Parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **AI workflow: reviewers can verify risks with throwaway code.** Plan review 1 checked `Final` + `__slots__` with mypy before implementation and corrected a wrong claim about CR 16 (S2). See [Claude guide 05, The flow](../../../claude-guide/05-feature-workflow.md#the-flow).
- **AI workflow: docs drift with code.** Both reviews found guide examples that contradicted the new class; code that teaches must keep its guide in step. See [Claude guide 05, The flow](../../../claude-guide/05-feature-workflow.md#the-flow).
- **AI workflow: standing approvals.** The owner pre-approved plan and commit steps for the remaining CRs; the review steps still ran. See [Claude guide 05, The orchestration model](../../../claude-guide/05-feature-workflow.md#the-orchestration-model) (standing approvals are not described yet; see follow-ups).

## Follow-ups

1. CR 03: move the remaining `client.balance` / `Client.deposit` examples in guide 06 §7 and §9, `07-testing.md`, `08-async.md` and `09-fastapi.md` to `Account`.
2. Guide 06 §4 mentions `Client.from_dict(...)`, which does not exist; replace it with a real example or label it as hypothetical.
3. CR 09: reject control characters (for example `"Ann\nSmith"`) in client names, at least at the HTTP boundary, and decide on inner-whitespace collapsing (Q3).
4. CR 16: add a keyword-only `id: UUID | None = None` parameter to `Client.__init__` to rebuild stored clients (Q11); consider ID-based equality there (Q6).
5. CR 14: turn `Client.status` into a read-only property when `close()` is added (Q5).
6. After the CR 01 PR merges into `main`, rebase `feature/002-client` onto `main` (stacked branch).
7. Python guide update: add to 06 §7 that exception messages must not include personal data such as names, because they end up in logs.
8. Claude guide update: describe standing owner approvals ("run every CR, bypass permissions") and what still runs under them in [05-feature-workflow.md](../../../claude-guide/05-feature-workflow.md).

`docs/project/architecture.md` was updated in this feature; no architecture follow-up needed.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (owner), 2026-12-12 17:30

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - Branch `feature/002-client` created from `feature/001-money-and-currencies` at `efce83b` (`feat: add money and currencies (CR-001)`), not from `main`.
  - CR moved unchanged from `docs/project/inbox/02-client.md` to `request.md` (staged as a rename).
  - `notes.md`, `plan.md` and `reviews/` created from `_template/`; `plan.md` is still the empty template (untracked).
- **Decisions:** Owner chose "Approve and stack": CR 02 depends on CR 01 (`BankingError`), which is committed but not yet merged into `main`, so this branch is stacked on the CR 01 branch. It may need a rebase onto `main` after the CR 01 PR merges.
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-12 17:34

- **Outcome:** `plan.md` written, status Draft; 11 open questions, each with a default the plan uses.
- **What happened:**
  - `Client` designed as a plain class with `__slots__` (an entity, not a dataclass, so it gets no value-based `__eq__`). `id: Final[UUID]` set from `uuid4()`; `name` is a read-only property changed only through `rename()`; `status` is a plain `ClientStatus` attribute until CR 14.
  - A private `_validated_name()` is shared by `__init__` and `rename()`: `TypeError` for non-`str`, strip, then `InvalidClientNameError` if empty or longer than 100 characters; validation happens before assignment.
  - New `InvalidClientNameError(reason)` in `exceptions.py`; its message omits the name (personal data).
  - `__repr__` gives `Client(id=UUID('…'), name='Ann Smith', status=ClientStatus.ACTIVE)`; `__str__` gives `Ann Smith (ACTIVE, id <uuid>)`; equality is by identity.
  - Seven test-first steps, applying CR 01 lessons (narrow type-ignores, `re.escape` in `pytest.raises(match=...)`, `value: object` parameters).
- **Decisions:** Defaults proposed, pending owner approval: Q1 no name in the error message; Q2 length counted after strip in code points (100 allowed, 101 rejected); Q3 no collapsing of inner whitespace or rejection of control characters (left as a CR 09 follow-up); Q4 `Final` attribute for `id`; Q5 `status` as a plain attribute; Q6 identity equality (ID-based equality possibly in CR 16); Q7 `TypeError` for non-`str` names; Q8 upper-case `StrEnum` values; Q9 the repr/str formats above; Q10 re-export from `banking` and extend the exact `__all__` test; Q11 constructor does not accept an existing ID. Risk noted: `Final` combined with `__slots__` not yet checked with mypy; fallback is a read-only `id` property.
- **Artifacts:** [plan.md](plan.md). Planned files: new `src/banking/client.py`, `tests/test_client.py`; modified `src/banking/exceptions.py`, `src/banking/__init__.py`, `tests/test_exceptions.py`, `tests/test_package.py`, `docs/project/architecture.md`. No code changed yet (`git status` shows only feature-folder and backlog changes).

### 3. Plan review 1 (python-reviewer), 2026-12-12 17:37

- **Outcome:** Approved with changes; no Must fix, three Should fix (S1 to S3), six Nice to know (N1 to N6).
- **What happened:**
  - Reviewer checked the flagged `Final` + `__slots__` risk with a throwaway copy of `Client` outside the repo: mypy `--strict --python-version 3.12` reports no issues; reassigning `id` or `name` is rejected by mypy; the planned narrow `# type: ignore[misc]` and `[arg-type]` codes are correct; at runtime the slots are active and `repr`/`str` match Q9. Runtime ran on 3.14 only (no local 3.12); CI covers 3.12.
  - S1: python-guide examples contradict the new `Client` (06 §2, §3, §10 use a balance, `deposit()` and an int ID; also balance examples in 07, 08 and 09). Fix: update 06 §2/§3/§10 in this CR (read-only `name` + `rename()`, plain `status`, value object vs entity note, UUID in the `repr` example, class-level counter as hidden global state); move remaining `client.balance` examples in 07/08/09 to `Account` as a CR 03 follow-up.
  - S2: Q11 wording is wrong. A `@classmethod` cannot assign a `Final` `id` after construction (mypy: "Cannot assign to final attribute"); CR 16 would instead add a keyword-only `id: UUID | None = None` parameter to `__init__`.
  - S3: make `pytest.raises(match=...)` precise with `re.escape`: `"Client name must be a str"` for `TypeError`, `"Invalid client name:"` for rename errors (replaces the loose `match="str"` and missing matches).
  - Nice to know: N1 `Final` (type-checker only) vs runtime guards; N2 `name` must not be in `__slots__` (would conflict with the property); N3 why `__repr__` hard-codes `ClientStatus.` instead of `!r`; N4 duplicate-names test should also assert `first.name == second.name`; N5 custom exception `__init__` breaks unpickling (existing pattern, no action); N6 identity equality matches Java's default, and defining `__eq__` without `__hash__` makes a class unhashable.
- **Decisions:** Orchestrator: the architect revises the plan for S1, S2, S3 and N4, and marks the `Final`/`__slots__` risk as verified; then plan review 2. Other Nice-to-know items need no plan change.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, unchanged in this step). No code changed (`git status` shows only feature-folder and backlog changes).

### 4. Plan revision 1 (architect), 2026-12-12 17:39

- **Outcome:** `plan.md` revised to revision 2, status back to Draft; design unchanged.
- **What happened:**
  - S1: `docs/python-guide/06-pythonic-practices.md` added to Changes by file and step 7: §1 replaces the `_next_id()` naming example with `_validated_name()`; §2 uses `Client.name` (read-only property, changed through `rename()`) and `Client.status` (plain attribute), with the guarded-balance example moved to `Account` (CR 03); §3 adds a value object vs entity note, a sentence on `__slots__` and properties, and the UUID `repr` example; §10 adds the class-level ID counter trap. A new Reasoning paragraph and alternative cover this.
  - S1 (deferred part): a CR 03 follow-up row moves the remaining `client.balance` / `Client.deposit` examples in 06 §7/§9, `07-testing.md`, `08-async.md` and `09-fastapi.md` to `Account`.
  - S2: Q11 reworded: `Final` can only be set in `__init__`, so CR 16 will add a keyword-only `id: UUID | None = None` parameter to `__init__`; a classmethod that assigns `id` afterwards is rejected by mypy.
  - S3: exact `re.escape` patterns for the `TypeError` and rename tests. N4: the duplicate-names test asserts equal names and different IDs. N2: one sentence that `name` must not be in `__slots__`.
  - The `Final` + `__slots__` risk is marked verified (from plan review 1).
- **Decisions:** Fix the guide 06 examples in this CR (they would otherwise contradict the real `Client`), but defer the balance examples in 06 §7/§9, 07, 08 and 09 to CR 03, because they need `Account` to exist.
- **Artifacts:** [plan.md](plan.md) (revision 2, see its Revision history), [reviews/plan-review-1.md](reviews/plan-review-1.md). Planned files now also include `docs/python-guide/06-pythonic-practices.md`. No code changed (`git status` shows only feature-folder and backlog changes).

### 5. Plan review 2 (python-reviewer), 2026-12-12 17:39

- **Outcome:** Approved; no Must fix, no Should fix, two Nice to know (N1, N2). Plan status set to Reviewed; waiting for owner approval.
- **What happened:**
  - Reviewer confirmed every round 1 item fixed in revision 2: S1 (guide 06 §1/§2/§3/§10 changes, with line references checked against the real guide, plus the CR 03 follow-up for §7/§9, 07, 08, 09), S2 (Q11 reworded to a keyword-only `id: UUID | None = None` in `__init__` for CR 16), S3 (exact `re.escape` patterns), N4 (duplicate-names test checks equal names and different IDs), the `Final`/`__slots__` risk marked closed, and N2 from round 1 (`name` not in `__slots__`) applied.
  - Checklist passed: all 6 acceptance criteria map to named tests; domain code stays synchronous with standard-library imports only; 7 test-first steps; no secrets or private info.
  - N1: the moved §2 balance example is a small piece of `Account`'s API invented ahead of CR 03. Suggested wording for step 7: label it "illustrative; the real `Account` arrives in CR 03" and add no constructor signature or currency handling.
  - N2: keep `_balance` in the 06 §1 naming table; only `_next_id()` is replaced.
- **Decisions:** Orchestrator set `plan.md` status to Reviewed. N1 and N2 are wording only, to be applied by the developer in step 7; no further review round needed.
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md), [plan.md](plan.md) (revision 2, Reviewed). No code changed (`git status` shows only feature-folder and backlog changes).

### 6. Plan approved (owner), 2026-12-12 17:45

- **Outcome:** Plan approved; feature status In progress.
- **What happened:**
  - Owner replied "approve" to plan revision 2 as reviewed in plan review 2.
  - All open-question defaults Q1 to Q11 accepted as written in the plan.
  - `plan.md` status set to Approved.
  - No code changed yet (`git status` shows only feature-folder and backlog changes).
- **Decisions:** Q1 to Q11 defaults are now binding for implementation. Plan review 2 Nice-to-know items N1 (label the moved 06 §2 balance example as illustrative, no `Account` constructor or currency handling) and N2 (keep `_balance` in the 06 §1 naming table) are to be applied by the developer in step 7.
- **Artifacts:** [plan.md](plan.md) (revision 2, Approved), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 7. Implementation (developer), 2026-12-12 17:47

- **Outcome:** All 7 test-first steps of the plan done; 108 tests pass, coverage 100% (132 statements, 32 branches), `ruff check`, `ruff format --check` and `mypy` (strict) clean.
- **What happened:**
  - `InvalidClientNameError(reason)` added to `exceptions.py`; the message does not include the name (Q1).
  - New `src/banking/client.py`: `ClientStatus` `StrEnum`; `Client` with `__slots__`, `id: Final[UUID]` from `uuid4()`, read-only `name` property, plain `status` attribute; module-level `_validated_name()` (`TypeError` for non-`str`, strip, `InvalidClientNameError` if empty or over 100 characters); `rename()` validates before assigning; `@override` `__repr__`/`__str__` in the plan's formats.
  - `Client`, `ClientStatus` and `InvalidClientNameError` re-exported from `banking` with `__all__` extended; `tests/test_package.py` and `tests/test_exceptions.py` updated; new `tests/test_client.py` (32 cases).
  - `docs/project/architecture.md`: `Client` bullet and status line updated.
  - `docs/python-guide/06-pythonic-practices.md`: §1 `_next_id()` example replaced by `_validated_name()` (`_balance` kept, plan review 2 N2); §2 getter/setter and plain-attribute examples use `Client.status`, read-only example uses `Client.name` + `rename()`, balance example moved to `Account` and labelled illustrative (CR 03) (plan review 2 N1); §3 value object vs entity, `__slots__` note, UUID repr/str; §10 class-level ID counter trap.
  - `git diff --stat` (tracked files): 7 files, 135 insertions, 26 deletions; plus untracked `src/banking/client.py` (88 lines) and `tests/test_client.py` (173 lines).
- **Decisions:** No design deviations from the plan. Wording deviations in the guide: the §2 getter/setter and plain-attribute examples use `Client.status` (not `name`) because `name` is now a read-only property; links to `client.py` and `money.py` added in the guide.
- **Follow-ups raised:**
  - CR 03: move the remaining `client.balance` / `Client.deposit` examples in 06 §7/§9, `07-testing.md`, `08-async.md` and `09-fastapi.md` to `Account`.
  - Guide 06 §4 still mentions `Client.from_dict(...)`, which does not exist; fix or relabel the example.
  - CR 09: reject control characters in client names at the HTTP layer.
- **Artifacts:** [src/banking/client.py](../../../../src/banking/client.py), [tests/test_client.py](../../../../tests/test_client.py), [src/banking/exceptions.py](../../../../src/banking/exceptions.py), [src/banking/__init__.py](../../../../src/banking/__init__.py), [tests/test_exceptions.py](../../../../tests/test_exceptions.py), [tests/test_package.py](../../../../tests/test_package.py), [architecture.md](../../architecture.md), [06-pythonic-practices.md](../../../python-guide/06-pythonic-practices.md), [plan.md](plan.md)

### 8. Code review 1 (python-reviewer), 2026-12-12 19:04

- **Outcome:** Verdict ready; no Must fix, one Should fix (S1), five Nice to know (N1 to N5). Feature status Code review.
- **What happened:**
  - Reviewer's checks: 108 tests pass, 100% statement and branch coverage (132 statements, 32 branches); `ruff check`, `ruff format --check` (16 files) and `mypy` strict (9 source files, narrow `# type: ignore[arg-type]`/`[misc]` confirmed needed) all clean; no secrets or private info found.
  - All 6 acceptance criteria plus the Q10 re-exports are implemented and tested; no standards violations; code and tests match `plan.md` revision 2 exactly.
  - S1: the 06 §2 "illustrative" `Account` snippet kept the old body (`balance -> Decimal`, `deposit(self, amount: Decimal) -> None`), which contradicts `architecture.md` (money is `Money`; `deposit()`/`withdraw()` return a `Transaction`), and the CR 03 follow-up list did not cover §2.
  - Nice to know: N1 hand-built `ClientStatus.{name}` in `__repr__` keeps it eval-able (enum `repr` is `<ClientStatus.ACTIVE: 'ACTIVE'>`); N2 docstrings hard-code "100" instead of referencing `MAX_NAME_LENGTH`; N3 `Final` is type-checker only, `id` is an ordinary slot at runtime; N4 §10 "DO" snippet uses `Final`, `UUID`, `uuid4` without imports; N5 test-quality highlights (100/101 boundary pairs with padded variants, failed-rename-no-side-effects test, `re.escape` in every `match=`).
  - Plan deviations judged: guide §2 examples using `Client.status` and the new links to `client.py`/`money.py` are justified; the §2 `Account` snippet body is not (S1).
  - `git status` / `git diff --stat` at this step: unchanged since implementation in code; 7 tracked files changed (140 insertions, 31 deletions, including the backlog README), plus untracked `src/banking/client.py`, `tests/test_client.py` and the feature folder files.
- **Decisions:**
  - Orchestrator: one developer fix round, docs only: trim the 06 §2 snippet to the read-only `balance` property returning `Money` (no `deposit` signature), apply N2 (docstrings reference `MAX_NAME_LENGTH`) and N4 (add imports to the §10 snippet). The reviewer stated no further review round is needed for this fix, so no code review 2 is planned.
  - New owner instruction, 2026-12-12, owner's words: "Run every cr staggered on the old branch. Bypass permissions". Interpreted by the orchestrator as: all remaining CRs run in order, each on its own branch stacked on the previous feature branch; plan approval and commit approval are pre-approved by the owner; the agent steps (architect, python-reviewer, developer, scribe) still run for every CR.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md), [src/banking/client.py](../../../../src/banking/client.py), [06-pythonic-practices.md](../../../python-guide/06-pythonic-practices.md), [architecture.md](../../architecture.md)

### 9. Fixes 1 (developer), 2026-12-12 19:04

- **Outcome:** Code review 1 S1, N2 and N4 fixed; docs and docstrings only, no behaviour change, no new tests.
- **What happened:**
  - S1: the illustrative `Account` snippet in guide 06 §2 trimmed to a read-only `balance` property returning `Money`; the `deposit` signature and the `Decimal` balance removed.
  - N2: `Client.__init__`, `rename()` and `_validated_name()` docstrings now say "longer than MAX_NAME_LENGTH (100) characters" instead of a bare "100".
  - N4: the 06 §10 DO snippet now has `from typing import Final` and `from uuid import UUID, uuid4`.
  - `git status` / `git diff --stat` checked: same set of changed files as after code review 1; only the guide page and `client.py` docstrings touched in this step.
- **Decisions:** No code review 2, because code review 1 stated no re-review was needed for this docs-only fix.
- **Artifacts:** [06-pythonic-practices.md](../../../python-guide/06-pythonic-practices.md), [src/banking/client.py](../../../../src/banking/client.py), [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Final checks (orchestrator), 2026-12-12 19:04

- **Outcome:** All checks pass.
- **What happened:**
  - `pytest`: 108 passed; `pytest --cov=banking`: 100% coverage.
  - `ruff check`, `ruff format --check` and `mypy` (strict): clean.
- **Decisions:** None
- **Artifacts:** None (checks only)

### 11. Commit approved (owner), 2026-12-12 19:04

- **Outcome:** Commit approved; status Done.
- **What happened:**
  - Approval comes from the owner's standing instruction of 2026-12-12: "Run every cr staggered on the old branch. Bypass permissions" (recorded in step 8); no separate per-commit reply.
  - Commit message: `feat: add client (CR-002)`, on branch `feature/002-client` (stacked on `feature/001-money-and-currencies`).
  - Summary sections of this file filled in before the commit, so the record is committed with the code.
- **Decisions:** None beyond the pre-approval.
- **Artifacts:** All files listed under "What changed" above.
