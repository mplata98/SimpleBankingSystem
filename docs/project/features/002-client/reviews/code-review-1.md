# Code review

**Feature:** CR-002 Client (`docs/project/features/002-client/`), branch `feature/002-client`. This branch is stacked on `feature/001-money-and-currencies` at `efce83b`, not cut from `main`; this is already recorded in `notes.md`.
**Scope:** uncommitted working-tree changes against HEAD: `src/banking/client.py` (new), `src/banking/exceptions.py`, `src/banking/__init__.py`, `tests/test_client.py` (new), `tests/test_exceptions.py`, `tests/test_package.py`, `docs/project/architecture.md`, `docs/python-guide/06-pythonic-practices.md`, plus the feature records (request, plan, notes, reviews, backlog README).

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 108 passed. 100% statement and branch coverage (132 statements, 32 branches); no untested lines in changed code |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 16 files already formatted |
| `mypy` (strict) | No issues in 9 source files, including the narrow `# type: ignore[arg-type]` and `[misc]` comments in the tests, so `warn_unused_ignores` confirms they are needed and correctly coded |
| Secrets / private info | None found in code, tests, docs, plan, notes or reviews. I grepped for local paths, real-looking emails and personal names, and checked the test names by eye. Only placeholders like "Ann Smith" are used |

## Must fix

None.

## Should fix

**S1. The guide's `Account` snippet contradicts the architecture, and the CR 03 follow-up list doesn't cover it.**
- **Location:** `docs/python-guide/06-pythonic-practices.md` §2, the "illustrative; the real `Account` arrives in CR 03" block (around lines 97-110). Also the Follow-ups section of `docs/project/features/002-client/notes.md`.
- **What is wrong:** this change renamed the snippet's class from `Client` to `Account`, but kept the old body: `balance -> Decimal` and `deposit(self, amount: Decimal) -> None`. `docs/project/architecture.md` (Account bullet) says `deposit()` and `withdraw()` **return** a `Transaction`, and money is `Money`, not a bare `Decimal`. So the guide now pins a design that we already know is wrong, and puts the real class name on it. The "illustrative" label softens this but doesn't fix it. The plan's CR 03 follow-up covers §7, §9, 07, 08 and 09 only, so this §2 block could be missed.
- **Standard:** CLAUDE.md, Documentation rules ("explain concepts using this repo's real files"; "when you add a ... design decision, update the matching page").
- **Fix:** the smallest fix is to tell the scribe to add "06 §2 illustrative `Account` snippet (signature: `Money`, returns `Transaction`)" to the CR 03 follow-ups. Alternatively, cut the snippet down to the property alone, so it doesn't claim a `deposit` signature:
  ```python
  class Account:
      ...

      @property
      def balance(self) -> Money:
          """Current balance. Changes only via deposit() and withdraw()."""
          return self._balance
  ```
- **Why:** this guide is the owner's textbook. An example that disagrees with `architecture.md` teaches the wrong API, and it's cheapest to catch while the follow-up list is open.

## Nice to know

**N1. `__repr__` builds the enum part by hand, and that's the right call.** `client.py:199` writes `status=ClientStatus.{self.status.name}` instead of `{self.status!r}`. An enum's `repr` is `<ClientStatus.ACTIVE: 'ACTIVE'>`, which doesn't look like code that recreates the object. The hand-built form keeps the `repr` "eval-able", as 06 §3 recommends. In `__str__`, `{self.status}` gives `ACTIVE` because a `StrEnum` member formats as its value ([docs](https://docs.python.org/3/library/enum.html#enum.StrEnum)). The two dunders deliberately use two different formatting paths.

**N2. The number 100 is hard-coded in the docstrings.** The docstrings at `client.py:165`, `:190-191` and `:215` say "longer than 100 characters", while the code uses `MAX_NAME_LENGTH`. If someone changes the constant, the docstrings will go stale without any warning. This is fine for now; the tests also deliberately pin the literal 100, as the plan asked. If you'd rather avoid the drift, write "longer than `MAX_NAME_LENGTH` (100) characters". This is the docs version of "single source of truth".

**N3. `Final` combined with `__slots__`.** `__slots__ = ("_name", "id", "status")` plus `self.id: Final[UUID]` set in `__init__` works because `Final` is only a type-checker annotation: at runtime, `id` is an ordinary slot. Java developers often expect `Final` to block `client.id = ...` at runtime, and it doesn't. This is documented in `architecture.md` and in the plan's Q4, so the docs and the code agree.

**N4. The guide snippets leave out imports.** The §10 "DO" snippet uses `Final`, `UUID` and `uuid4` without imports, and the §2 snippet no longer has `from decimal import Decimal`. That's normal for guide fragments marked with `...`. If you want snippets that can be pasted and run, add `from typing import Final` and `from uuid import UUID, uuid4` to the §10 block. Optional.

**N5. Test quality is good.** Some highlights worth copying in later CRs:
- Boundary pairs for 100 and 101 characters, each with a padded variant, which proves the "counted after stripping" rule (Q2).
- `test_failed_rename_leaves_name_unchanged` checks that a failed rename has no side effects, which matches the validate-then-assign order in `rename`.
- `test_clients_with_same_name_get_different_ids` asserts both equal names and different IDs, so it proves a different criterion from `test_two_clients_get_different_ids`.
- `re.escape` in every `match=`; parametrize with ids; no fixtures where an inline `Client("Ann Smith")` is clearer.

## Acceptance criteria

| Criterion | Implemented | Tested |
| --- | --- | --- |
| A `uuid4` ID is assigned automatically; no two clients share one | `client.py:176` | `test_new_client_gets_uuid4_id`, `test_two_clients_get_different_ids` |
| The name is stripped; an empty name or one over 100 characters raises `InvalidClientNameError` | `_validated_name` | stripped, blank, 101, exactly 100 and non-`str` tests; exception tests in `test_exceptions.py` |
| Duplicate names are allowed | no uniqueness check | `test_clients_with_same_name_get_different_ids` |
| `rename()` applies the same validation | `client.py:194` | six rename tests, including `test_name_cannot_be_assigned_directly` |
| `ClientStatus` has `ACTIVE` and `CLOSED`; a new client is `ACTIVE` | `client.py:150-155, 178` | `test_client_status_has_exactly_active_and_closed`, `test_new_client_is_active` |
| `__repr__` and `__str__` are defined | `client.py:196-204` | `test_repr_shows_id_name_and_status`, `test_str_shows_name_status_and_id` |
| (Q10) Re-exports | `__init__.py`, `__all__` in alphabetical order | `test_public_names_are_importable_from_package` |

**Standards:** I found no violations.
- No getters or setters. `name` is a read-only property, `status` is a plain attribute and `id` is `Final` (06 §2, §8).
- `_validated_name` is a private module-level function, not a `@staticmethod` (06 §4).
- The custom exception sits under `BankingError`, and a wrong type raises the built-in `TypeError` (06 §7).
- `@override` is on both dunders, and every public item has a docstring with a `Raises:` section.
- The domain code is synchronous and imports only the standard library and `banking.exceptions`.
- `InvalidClientNameError` follows the agreed Q1 decision: its message gives the reason only, never the name. The code comment explains why.

## Plan deviations

1. **Guide §2: the getter/setter "DON'T" and the plain-attribute "DO" examples use `Client.status` instead of `name`.** Justified. This is what the plan's Changes by file (S1) asked for: `name` is now a read-only property, so using it as the plain-attribute example would contradict the real code. It's really carrying out the plan, not departing from it.
2. **Links from the guide to `src/banking/client.py` and `src/banking/money.py`.** Justified. They are relative links, follow CLAUDE.md's rule to explain concepts with the repo's real files, and touch no footers or indexes.
3. **§2 `Account` snippet keeps the old `Decimal` / `-> None` body.** Not in the plan, which said to "move" the balance example to `Account`. It isn't justified as is, because it disagrees with `architecture.md`. See S1.

No deviations in code or tests: `client.py`, `exceptions.py`, `__init__.py` and all test names and patterns match `plan.md` revision 2 exactly.

## Verdict

**ready.** No Must-fix items. S1 is a docs follow-up (one line added to `notes.md`, or a smaller guide snippet) and can be handled with this commit without another review round.
