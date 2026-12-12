# Plan review

> Reviewer: python-reviewer (plan mode), round 2. Inputs: `plan.md` (revision 2),
> [plan-review-1.md](plan-review-1.md), `request.md`, `pyproject.toml` (ruff / mypy config).

## Round 1 findings: status

| Finding | Status | Where in plan.md (revision 2) |
| --- | --- | --- |
| **M1** PT012 on multi-statement `pytest.raises` | **Fixed.** Both safe shapes are in the test-writing notes; the rollback, cancellation and reuse tests are described as local coroutines awaited under `pytest.raises`; reasoning section and an alternatives row added. | Test-writing notes (first bullet), Tests per file, Reasoning "Error tests and PT012" |
| **S1** Protocol conformance in one place, missed by incremental mypy | **Fixed.** `InMemoryUnitOfWork` properties return `ClientRepository` / `AccountRepository` / `TransactionRepository`; private fields keep the concrete type; repr tests build repositories directly; `mypy --no-incremental` in step 9; reasoning, alternative and risk added. | Design (`in_memory/unit_of_work.py`), Steps 3 to 5 and 9, Test plan row 1 |
| **S2** CR 05 AC reinterpretation must be explicit | **Fixed.** Owner callout at the top of Open questions; a Key design decisions row in `architecture.md`; the `Bank(...)` comments in guides 07 §4, 08 §9, 09 §5 / §7 are corrected in this CR. CR 05's request stays untouched. | Open questions callout, Q1, Design intro, Changes by file, Reasoning |
| **S3** copy-on-write only partly tested | **Fixed.** Three tests added (client after `update`, account after `add`, account after `update`), with concrete arrange values, and mapped per path (`get` / `add` / `update`) in the Test plan. | Tests per file, Test plan "(Notes)" row |
| **S4** ordering / range tests need distinct timestamps | **Fixed.** File-local `deposit_at()` helper with `FIXED_TIME + timedelta(hours=n)`; `fixed_clock` kept for tests that go through `Account`. | Test-writing notes, Changes by file |
| N1 split outside-block test | Adopted (`..._before_entering_...` sync, `..._after_exit_...` async). | Tests per file |
| N2 basename collisions | Adopted as Q17 (`test_in_memory_` prefix) plus the tie-breaker rule in guide 07 §1. | Q17, Changes by file |
| N3 CR 07 note | Corrected: injected fake UoW through the factory, not `monkeypatch`. | Notes for later CRs |
| N4 `frozen=True` / `repr=False` | Adopted (comment in the class and `repr=False`). | Design |
| N5 ChainMap teaching points | Adopted (guide 08 §7 note, CR 12 tombstone note). | Changes by file, Reasoning, Notes for later CRs |
| N6 `check_active` mitigation | Recorded for CR 16. | Risks, Notes for later CRs |
| N7 import mode | Adopted (one sentence in guide 07 §1; fallback in Risks). | Changes by file, Risks |

All round 1 items are addressed as described. Two shapes were spot-checked again with this
repo's ruff config (`target-version = "py312"`, `PT` enabled): the quoted forward reference in
`apply(self, changes: "InMemoryStorage")` passes (and is required on 3.12: the class name is not
bound yet while its body runs), and so does the re-entry shape in N1 below.

## Must fix

None.

## Should fix

None.

## Nice to know

### N1. The re-entry test has a cleaner shape than calling `__aenter__` directly

- **Where:** Tests per file, `test_entering_an_active_unit_of_work_raises_runtime_error`
  ("a one-statement `await uow.__aenter__()`, or a local coroutine").
- **What:** calling a dunder directly works, but tests should use the protocol the way callers do
  (07 §3, arrange and act through the public API). PT012 accepts a nested `async with` whose body
  is `pass` (verified with this repo's ruff config):

  ```python
  async with uow:
      with pytest.raises(RuntimeError, match="already active"):
          async with uow:
              pass
  ```

- **Why:** it reads exactly like the mistake it guards against (entering the same instance twice),
  and if the guard is ever missing, the inner `__aexit__` runs normally instead of leaving a
  half-entered object behind, as a bare `await uow.__aenter__()` would. Java comparison: you would
  test try-with-resources by writing the `try (...)`, not by calling the constructor and `close()`
  yourself.

### N2. The string under `type UnitOfWorkFactory = ...` is not a docstring

- **Where:** Design, `src/banking/unit_of_work.py`.
- **What:** a string literal after an assignment or `type` statement is a convention that some
  tools (Sphinx autodoc, some IDEs) pick up, but Python does not attach it: `help()` and
  `UnitOfWorkFactory.__doc__` won't show it. It is harmless; a `#` comment above the alias says the
  same thing without implying it is a real docstring. Either is acceptable; just don't expect it at
  runtime. See [PEP 257, "attribute docstrings"](https://peps.python.org/pep-0257/#what-is-a-docstring).

## Verdict

**approved**

Revision 2 applies M1 and S1 to S4 exactly as asked and adopts all relevant Nice-to-know items.
Nothing new blocks implementation. The two notes above are optional polish the developer can apply
while writing the tests. The owner should still read the Open-questions callout: approving this
plan settles how CR 05's first acceptance criterion is met.
