# Notes for CR-012: Idempotency keys

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-13
- **Commit:** `feat: add idempotency keys for money operations (CR-012)` on `feature/012-idempotency-keys`, stacked on `feature/011-authentication-and-roles` (`51f4f1e`); hash not known at recording time.

The three money `POST`s (deposit, withdrawal, transfer) now require an `Idempotency-Key` header
(1 to 255 visible ASCII characters). `Bank` checks the key per user: a retry with the same key and
the same request replays the original successful `Transaction` without moving money again, a
different request gives `422 idempotency_key_reused`, and a request whose key is still in flight
gives `409 idempotency_key_in_use`. The record (user, key, SHA-256 fingerprint, transaction ID,
expiry 24 h after the transaction) is saved in the same unit of work as the money, behind a new
async `IdempotencyRepository` Protocol with an in-memory implementation.

## What changed

| File | Change |
| --- | --- |
| `src/banking/idempotency.py` | **New:** `IDEMPOTENCY_KEY_PATTERN`, `MAX_IDEMPOTENCY_KEY_LENGTH`, `IDEMPOTENCY_KEY_TTL` (24 h), `request_fingerprint()` (SHA-256 over a JSON array), `IdempotencyRecord` (IDs, digest and expiry only; no personal data). |
| `src/banking/exceptions.py` | `IdempotencyKeyReusedError`, `IdempotencyKeyInUseError`, `TransactionNotFoundError`. |
| `src/banking/__init__.py` | Re-exports the three new exceptions. |
| `src/banking/repositories.py` | `TransactionRepository.get`; new `IdempotencyRepository` Protocol. |
| `src/banking/unit_of_work.py` | `idempotency` property on the Unit of Work Protocol. |
| `src/banking/in_memory/idempotency_repository.py` | **New:** `InMemoryIdempotencyRepository`. |
| `src/banking/in_memory/transaction_repository.py` | `get` (raises `TransactionNotFoundError`). |
| `src/banking/in_memory/unit_of_work.py`, `in_memory/__init__.py` | Idempotency store, staging, `apply`, repr; export the new class. |
| `src/banking/bank.py` | `idempotency_key=` on `deposit`, `withdraw`, `transfer`; `_keys_in_flight` and the `_claim` try-lock; `_replay`, `_remember`; `_change_balance(kind, ...)` with `_BALANCE_OPERATIONS`; keyed-only guards `_require_money`, `_require_title`, `_require_idempotency_key`. |
| `src/banking/api/idempotency.py` | **New:** `IDEMPOTENCY_KEY_HEADER` and the required, anchored-pattern `IdempotencyKeyHeader` alias. |
| `src/banking/api/routes/accounts.py`, `routes/transfers.py` | The three money routes take the header and pass it to `Bank`; new problem responses documented. |
| `src/banking/api/schemas/problems.py`, `api/errors.py` | Three new `ErrorCode`s (`idempotency_key_reused` 422, `idempotency_key_in_use` 409, `transaction_not_found` 404) and their mappings. |
| `tests/test_idempotency.py` | **New:** fingerprint and record tests (including expiry boundary, lone surrogate, unambiguous encoding). |
| `tests/in_memory/test_in_memory_idempotency_repository.py` | **New:** repository tests. |
| `tests/api/test_api_idempotency.py` | **New:** header contract, replays, reuse, concurrency, per-user scope, OpenAPI. |
| `tests/test_bank.py` | Idempotency section: replay, reuse, expiry, claim races, cancellation, crash atomicity (`CrashingIdempotencyRecords`), guard order; `get` on the ledger fakes. |
| `tests/helpers.py` | `idempotency_header()`, `SettableClock`, `YieldingUnitOfWork` (moved from `test_bank.py`). |
| `tests/in_memory/test_in_memory_transaction_repository.py`, `test_in_memory_unit_of_work.py` | Ledger `get`; idempotency store in the unit of work; four pinned reprs updated. |
| `tests/api/test_api_accounts.py`, `test_api_transfers.py`, `test_api_dependencies.py` | Money `POST`s send the header (34 call sites in total). |
| `tests/api/test_api_errors.py`, `tests/test_exceptions.py`, `tests/test_package.py` | Rows for the three new error codes; the new exceptions; `__all__`. |
| `docs/project/architecture.md` | Package layout, "Details (implemented, CR 12)" under Security, storage and concurrency notes, keyed vs unkeyed check order, exception tree, error table; CR 06 bullet corrected. |
| `docs/project/api-errors.md` | `transaction_not_found`, `idempotency_key_in_use`, `idempotency_key_reused`; check order; `validation_error` for the header. |
| `docs/python-guide/06-pythonic-practices.md` | §5 `_BALANCE_OPERATIONS` snippet updated (not in the plan's doc list). |
| `docs/python-guide/07-testing.md` | `SettableClock`; exact counts vs tolerant assertions; helpers and test layout. |
| `docs/python-guide/08-async.md` | §5 "a try-lock without a lock": the claim set. |
| `docs/python-guide/09-fastapi.md` | New subsection "Required headers: the Idempotency-Key (CR 12)". |
| `docs/project/features/012-idempotency-keys/` | `request.md` (moved unchanged from the inbox), `plan.md`, `reviews/`, `notes.md`. |
| `docs/project/features/README.md` | Backlog row 012. |

## Decisions and deviations from the plan

Design decisions (plan Q1 to Q14, defaults applied under the owner's autopilot instruction):

- **Q1, where the check lives (flagged):** in `Bank`, with the record saved in the same unit of
  work as the balance and ledger, instead of the CR's "dependency/middleware". Reason: a separate
  store written after the commit could lose the record and move money twice; a middleware runs
  before authentication and can't scope keys per user. Owner reply pending.
- **Q2, concurrent same-key requests (flagged):** a new `409 idempotency_key_in_use`, not in the
  CR, from a `_keys_in_flight` set used as a try-lock. The claim encloses the account locks and the
  commit and is released last. Reason: follows the IETF draft and Stripe; never waits, so can't
  deadlock. Owner reply pending.
- **Q3, only successes are remembered (flagged):** a failed operation's unit of work is discarded,
  so re-running is safe. AC 3 is therefore read as "the original *successful* response" (plan
  review 1 N6). Owner reply pending.
- **Q4:** fingerprint of the request's meaning (amount as `:.2f`, title stripped), not its bytes;
  `ensure_ascii=True` (plan review 1 S3).
- **Q5:** missing header is 422 (the CR), not 400 (IETF). **Q7:** one key space per user across
  the three endpoints. **Q9:** no replay marker header. **Q10:** the key is optional in `Bank`.
  **Q11:** no `Retry-After`. **Q12:** a replay returns the original result even if the account
  has changed since.
- **Q13, guard order:** only keyed calls run the new guards (`_require_money`, `_require_title`,
  key check) before the account lookup; unkeyed calls keep CR 05's order and the same-account
  check still comes first (plan review 1 S4).
- **Q14:** `TransactionRepository.get` raises a new `TransactionNotFoundError` (404
  `transaction_not_found`), so every `BankingError` keeps a code; no endpoint reaches it today.
- **Plan review 1 S2:** the record stores `transaction_id`, not the `Transaction`; replay reads the
  ledger. Reason: no personal data in a store that is never purged (CR 15), and one source of truth.
- **Expiry:** lazy, `now >= expires_at` with `Bank`'s injectable clock; expired records are
  overwritten, never deleted.
- **Plan revision 3** was a binding note by the orchestrator instead of a third review round.
  Plan review 2's N1 rewording, N6 and N7 were not adopted (reason not recorded).
- **Branching:** stacked on the CR-011 branch (`51f4f1e`), not on `main` (owner's choice).

Deviations during implementation (developer's list, entry 8; all differences the reviewer found
were judged justified in code review 1, see entry 9 for how the two lists match):

1. `api-errors.md` written in step 1, because the docs test requires every error code to be documented.
2. Four pinned storage reprs in existing tests updated.
3. Mutation M applied in the form FastAPI allows.
4. Every malformed-key API test case sent as bytes (httpx typing), not only the non-ASCII one.
5. Parametrized tests instead of copies (deposit and withdraw replay tests merged).
6. Extra tests beyond the plan: `None` vs `"null"` in the fingerprint, key-pattern tests,
   non-UTC zero-offset expiry, expired key reused for a different request, failed keyed request
   retried with another body, swapped transfer accounts, concurrent keyed transfers, keyed
   transfer with non-`Money`, malformed key before the lookup (list from code review 1).
7. Guide 06 §5 snippet and the CR 06 bullet in `architecture.md` corrected.
8. Two separate malformed-key messages; neither contains the key value.
9. The "key is free again" tests passed before `_claim` existed; mutation C pins them instead.

Found only by the reviewer: `tests/api/test_api_main.py` not changed (it makes no money `POST`);
the header description warns against personal data (the plan's CR 15 note); the crash fake wraps
the real repository and stages before raising (binding note N5); `"klucz-ż"` added to the `Bank`
malformed-key test; small docstring, comment and doc wording additions.

## Review outcome

- **Plan review 1** (0 Must-fix, 5 Should-fix):
  - **S1** (no test that record and money commit together): crash fake and
    `test_crash_while_saving_the_record_moves_no_money` for all three operations; mutation P.
  - **S2** (record held the whole `Transaction`, with personal data): record holds
    `transaction_id`; new `TransactionRepository.get`; mutation U.
  - **S3** (`ensure_ascii=False` crashes on a lone surrogate): default `ensure_ascii=True`;
    mutation S. The existing lone-surrogate transfer 500 became a follow-up.
  - **S4** (Q13 incomplete; unkeyed order changed for no benefit): guards run only for keyed
    calls; `_require_title`; mutations Q and R.
  - **S5** (httpx can't send `"klucz-ż"` as `str`): sent as bytes.
- **Plan review 2** (0 Must-fix, 1 Should-fix):
  - **S1** (new codes not asserted): three rows in `test_domain_error_maps_to_problem_response`.
    Also adopted: N2, N3 (mutation V), N4, N5, N8.
- **Code review 1:** verdict ready, 0 Must-fix, 0 Should-fix. N1 to N12 are notes or follow-ups.

## Tests

- 984 tests pass (838 after CR 11, +146); coverage 100% (1529 statements, 242 branches); every new
  module at 100%.
- `ruff check .` and `ruff format --check .` clean (85 files); `mypy` clean (78 files); release
  guard passes; gitleaks working-tree scan clean. No new dependencies.
- Mutations A to V all caught by the developer; the reviewer re-ran A, B, C, H, I, N, P, R, T, V
  and N8, plus concurrency probes, outside the repository.
- Suite time 14 to 20 s on a loaded machine.

## Lessons learned

- **Idempotency keys and why the record belongs in the same transaction as the money**
  (atomicity, crash test): [architecture: Security, Details CR 12](../../architecture.md#details-implemented-cr-12),
  [09 required headers](../../../python-guide/09-fastapi.md#required-headers-the-idempotency-key-cr-12).
- **A try-lock without a lock:** a `set` plus no `await` between `in` and `add` is atomic on the
  event loop; a `@contextmanager` `finally` also runs on `CancelledError`; a claim that never
  waits can't deadlock; context managers exit in reverse order (commit, locks, claim):
  [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **`Header(alias=...)`, an anchored `pattern`** (Pydantic patterns search; the Rust engine's `$`
  vs Python `re`'s `$` before a final `\n`, code review N7):
  [09 required headers](../../../python-guide/09-fastapi.md#required-headers-the-idempotency-key-cr-12).
  The regex-engine difference is not in the guide; see follow-ups.
- **A dict of functions instead of a strategy class** (`_BALANCE_OPERATIONS`):
  [06 §5 interfaces](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol).
- **`is not None` vs truthiness** (an empty key must be rejected, not skipped; mutation N8):
  [06 §9 idioms](../../../python-guide/06-pythonic-practices.md#9-idioms-that-replace-java-loops-and-ceremony).
  Not covered for this case in the guide; see follow-ups.
- **Canonical, injective serialisation before hashing** (`json.dumps([...])` vs `"|".join`,
  `ensure_ascii=True`, `StrEnum` values): not in the guide yet; see follow-ups.
- **An injectable clock the test moves (`SettableClock`) and testing both sides of a time
  boundary; exact counts when the interleaving is deterministic, tolerant checks over HTTP:**
  [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests).
- **Fakes that fail in the right place** (the crash fake stages, then raises, so the "no record"
  assertion can fail): [07 §7 test doubles](../../../python-guide/07-testing.md#7-mocks-and-test-doubles).
- **AI workflow:** flagged design defaults (Q1 to Q3) proceed on autopilot while the owner's reply
  is pending, because the stack is local; a reviewer's throwaway prototype verified risky claims
  (FastAPI `Header` in a PEP 695 alias, unanchored pattern) before coding; round-2 findings applied
  as a binding plan note; the reviewer reconstructed the deviation list from the diff when the
  developer's list was not yet recorded:
  [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow),
  [the orchestration model](../../../claude-guide/05-feature-workflow.md#the-orchestration-model).

## Follow-ups

- **Owner check:** give an explicit decision on the flagged defaults Q1, Q2 and Q3 and on reading
  AC 3 as "the original successful response" (none recorded). Any change can follow in a fix
  commit, since the stack is local and unpushed.
- **CLAUDE.md:** the plan (Risks) suggests one line in `CLAUDE.md`'s async conventions about keyed money operations claiming their key; agents don't edit `CLAUDE.md`, so the owner decides
  whether to add it.
- **Purge expired idempotency records:** records are only overwritten, never deleted; add a purge
  (for example on write, or a periodic task).
- **Lone-surrogate transfer 500:** a transfer with title `"\ud800"` moves the money and then fails
  with a 500 while the response is serialised; reject lone surrogates at the schema edge (found in
  plan review 1, existed before this CR).
- **Code review N6:** add `test_keyed_transfer_with_bytes_title_raises_type_error_before_lookup`
  (a bytes title on unknown accounts raises `TypeError` before the lookup).
- **Code review N11:** `architecture.md` line 322 is 131 characters; reflow if a line limit is
  ever adopted (many lines already exceed 100 and no rule enforces one).
- **Code review N1 to N5, N7:** notes only; no action needed. N3's naive-clock `TypeError` edge was
  accepted in the plan's Risks.
- **Code review N8:** if a third copy of a rule message appears, move it to a module constant
  such as `IDEMPOTENCY_KEY_RULE`.
- **Code review N9:** move `SimulatedCrashError` (now in three test files) to `tests/helpers.py`
  when a fourth copy is needed.
- **Code review N10:** split `("operation", "arguments")` in `test_fingerprint_changes_with_every_part`
  to drop the `str(operation)` conversion.
- **Code review N12:** gated tests feed units of work from an iterator; revisit if `Bank` opens
  more units per call.
- **Rebase:** rebase `feature/012-idempotency-keys` onto `main` once CR 10 and CR 11 are merged,
  before opening the PR.
- **Guide updates:** describe canonical serialisation before hashing (`json.dumps` vs `join`) in
  06; the Pydantic Rust vs Python `re` `$` difference in 09; `is not None` vs truthiness in 06 §9
  or §10.
- **Single instance only:** the claim set and in-memory store work for one process; a
  multi-instance deployment would need a shared store (plan Risks).

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator, /implement-cr under owner's autopilot), 2026-12-13 15:41

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - `docs/project/inbox/12-idempotency-keys.md` was moved unchanged to `request.md` (staged as a git rename).
  - `plan.md` and `notes.md` were copied from `_template/`; `reviews/` is empty.
  - Branch `feature/012-idempotency-keys` was created from `feature/011-authentication-and-roles` (commit 51f4f1e), not from `main`.
  - The CR depends on CR 10 and CR 11 (idempotency keys are scoped per user). Its Scope "Out" section names "persistent store (CR 16)". CR 16 (SQLite persistence) was dropped by the owner; the CR text was left as written.
- **Decisions:** At the owner's request, this branch is stacked on the 011 branch. Reason: Not recorded (the CR lists CR 11 as a dependency).
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [notes.md](notes.md)

### 2. Plan (architect), 2026-12-13 15:54

- **Outcome:** `plan.md` revision 1 written, status Draft; goes to plan review.
- **What happened:**
  - The idempotency check lives in `Bank`, not in an API dependency or middleware. The record (user, key, SHA-256 fingerprint, resulting `Transaction`) is staged in the **same unit of work** as the balance update and ledger entry, so all three are committed together or not at all. `api/idempotency.py` only declares the required, validated `Idempotency-Key` header.
  - New domain module `banking/idempotency.py` (`IdempotencyRecord`, `request_fingerprint()`, key pattern, 24 h TTL); new `IdempotencyRepository` Protocol exposed as `uow.idempotency`, with `InMemoryIdempotencyRepository`; two new exceptions `IdempotencyKeyReusedError` (422 `idempotency_key_reused`) and `IdempotencyKeyInUseError` (409 `idempotency_key_in_use`).
  - Concurrent same-key requests: `Bank` claims `(user_id, key)` in a `_keys_in_flight` set (a sync `@contextmanager` try-lock). A duplicate in flight gets 409 instead of waiting. The claim encloses the account locks and the commit and is released last.
  - Fingerprint: SHA-256 over a JSON array of operation name, account ID(s), amount as `:.2f`, currency and (for transfers) title. `"10.5"` and `"10.50"` match; a different title does not. Expiry is lazy, 24 h after the transaction timestamp (`now >= expires_at`), using `Bank`'s injectable clock; expired records are overwritten, never deleted.
  - Header is required on the three money `POST`s, 1 to 255 visible ASCII characters (`!` to `~`); missing or malformed gives `422 validation_error`. In `Bank` the key is an optional keyword argument (`idempotency_key: str | None = None`). Test plan maps every acceptance criterion to tests; mutation checks A to O are listed; docs to update: `architecture.md`, `api-errors.md`, guides 07, 08 and 09.
- **Decisions:**
  - Open questions Q1 to Q13 each have a default that the plan uses. The plan flags Q1, Q2 and Q3 as differing from the CR's wording or the agreed design:
    - Q1: the check is in `Bank` (atomic with the money) instead of the CR's "dependency/middleware". Reason: a separate store written after the commit could lose the record and move money twice on retry; a middleware also runs before authentication and can't scope keys per user.
    - Q2: a new `409 idempotency_key_in_use` code, not in the CR. Reason: follows the IETF draft and Stripe; a set needs no lock registry and cannot deadlock.
    - Q3: only successes (201) are remembered. Reason: a failed operation's unit of work is discarded and changed nothing, so re-running it is safe; storing errors would need a write outside the unit of work.
  - Other defaults: Q4 fingerprint of meaning, not bytes; Q5 missing header is 422 (CR) not 400 (IETF); Q7 one key space per user across the three endpoints; Q9 no replay marker header; Q10 key optional in `Bank`; Q11 no `Retry-After`; Q12 replay returns the original result even if the account has changed; Q13 new `_require_money` guard in `Bank`, so a non-`Money` argument now raises `TypeError` before `AccountNotFoundError`.
  - Orchestrator judgement: all acceptance criteria are still met and none of Q1 to Q3 changes the agreed design, so the plan proceeds on autopilot; Q1, Q2 and Q3 are reported to the owner in the thread. (The plan's own wording says these three "change the agreed design"; the two views are recorded as given.)
  - Risks noted by the architect: FastAPI `Header` inside a PEP 695 `type` alias (fallback to a plain assignment); Pydantic patterns use search semantics, so the pattern is anchored; single-instance only; expired records never purged (follow-up); about 33 existing API test call sites gain the header; a suggested `CLAUDE.md` line is left to the owner.
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-13 16:00

- **Outcome:** Approved with changes: 0 Must-fix, 5 Should-fix, 12 Nice-to-know.
- **What happened:**
  - The reviewer checked plan revision 1 against `CLAUDE.md`, `architecture.md`, guide pages 06 to 09, the code on the branch and the later CRs 13 to 15. The risky claims were tested with a throwaway prototype that was not committed.
  - The prototype confirmed: the claim/release order; racing requests with the same key move money once (the others get `IdempotencyKeyInUseError`), including on different accounts; cancellation while waiting for an account lock releases the claim; no deadlock in 40 opposite-direction transfers; the 24 h expiry boundary (`now >= expires_at`); the PEP 695 `type` alias with `Header(...)` works in FastAPI 0.168.0; the key pattern must be anchored (an unanchored one accepts `"a b"`).
  - Should-fix: S1, no test for the main claim that the record and the money are committed together. S2, the record stores the whole `Transaction`, including title and `client_name`. This contradicts the plan's Reasoning §4, and because records are never deleted (Q8) it conflicts with CR 15. S3, `ensure_ascii=False` makes `request_fingerprint` raise `UnicodeEncodeError` on a lone-surrogate title. S4, Q13 is incomplete: the title is fingerprinted before it is type-checked, the same-account transfer check order also changes, the `deposit` docstring is out of date, and unkeyed calls change order for no benefit. S5, httpx can't send the `"klucz-ż"` test header as a `str`.
  - The reviewer also found an existing bug on the branch: a transfer with title `"\ud800"` moves the money and then fails with a 500 while the response is serialised.
  - Nice-to-know items include N6: under Q3, AC 3 now reads "returns the original *successful* response", because a failed `4xx` is not replayed. The owner should accept this explicitly.
- **Decisions (orchestrator):**
  - S1: add a crashing unit-of-work fake that fails while the record is saved, a test that no money moves, and mutation P.
  - S2: take the preferred fix. The record stores `transaction_id`, `fingerprint` and `expires_at`, not the `Transaction`, and a new `TransactionRepository.get(transaction_id)` reads the ledger on replay. Reason: no personal data in the record, and the ledger stays the single source of truth.
  - S3: keep the default `ensure_ascii=True`. The existing lone-surrogate transfer 500 becomes a follow-up (reject lone surrogates at the schema edge in a separate CR).
  - S4: compute the fingerprint only when a key is given, and guard the title type in `transfer`.
  - S5: send the non-ASCII header test case as bytes.
  - The orchestrator asked the owner about Q1 to Q3 in the thread (recommendation: keep them) and continues on the defaults. The owner's answer: Not recorded yet.
  - AC 3 is read as "the original successful response" (N6), pending the owner's acceptance at plan approval.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, unchanged)

### 4. Plan revision 2 (architect), 2026-12-13 16:04

- **Outcome:** `plan.md` revision 2 written (status line still Draft); goes to a focused plan review 2. 0 Must-fix were open; all 5 Should-fix and N1 to N10 addressed.
- **What happened:**
  - S1: new `CrashingIdempotencyUnitOfWork` fake and `test_crash_while_saving_the_record_moves_no_money`, parametrized over deposit, withdraw and transfer; mutation P (`_remember` in its own unit of work) must fail it.
  - S2: `IdempotencyRecord` now holds `user_id`, `key`, `fingerprint`, `transaction_id` and `expires_at`, and no personal data. A replay reads the transaction from the ledger through a new `TransactionRepository.get`; the test ledger fakes (`CrashingLedger`, `CountingLedger`) gain `get`. Reasoning §4 and §5 corrected; a CR 15 note added; mutation U.
  - S3: `request_fingerprint` keeps json's default `ensure_ascii=True`; a lone-surrogate test (mutation S). The existing lone-surrogate transfer 500 is logged as a follow-up outside CR 12.
  - S4: the fingerprint and its guards run only for keyed calls, so unkeyed calls keep CR 05's check order. New `_require_title` guard; Q13 now lists all three order changes for keyed calls and notes that the same-account check still comes first. Mutations Q and R.
  - S5: the non-ASCII header test sends the value as bytes.
  - Nice-to-know N1 to N10 applied, including `Header(alias=IDEMPOTENCY_KEY_HEADER)` (error `loc` `["header", "Idempotency-Key"]`), the transfer title compared stripped as stored (Q4, mutation T), the `_BALANCE_OPERATIONS` mapping, and the try-lock explanation (Reasoning §2, guide 08 §5).
- **Decisions:**
  - New Q14: `TransactionRepository.get` raises a new `TransactionNotFoundError`, mapped to `404 transaction_not_found` (keeps `test_every_banking_error_has_an_error_code` true). No HTTP request can reach this path today, because a record and its transaction are committed together and the ledger is append-only. The orchestrator keeps this default; plan review 2 will judge it.
  - Q1 to Q3 are still awaiting the owner's reply; the defaults stand.
- **Artifacts:** [plan.md](plan.md) (revision 2, see its Revision history row 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan review 2 (python-reviewer), 2026-12-13 16:10

- **Outcome:** Approved with changes: 0 Must-fix, 1 Should-fix, N1 to N9 Nice-to-know. All round 1 items (S1 to S5, N1 to N10) resolved; no further review round needed.
- **What happened:**
  - Focused review of revision 2. A throwaway prototype (not committed) ran the revision's record, ledger `get`, guards, claim, replay and crash fake on the real `banking` package.
  - The prototype confirmed: the crash fake leaves balance and ledger unchanged for all three operations, and mutation P is caught; replay through `TransactionRepository.get` returns the same ledger object (`TRANSFER_OUT` for a transfer); the keyed-only guard order (unkeyed calls keep CR 05's order, `SameAccountTransferError` still comes first); mutations Q to U behave as the plan says; `Header(alias="Idempotency-Key", ...)` inside a PEP 695 alias gives the expected 422s and OpenAPI entry; the plan's typed snippets pass `mypy --strict`.
  - S1: the three new error codes have no row in `test_domain_error_maps_to_problem_response`, so `409 idempotency_key_in_use` and `404 transaction_not_found` are not asserted anywhere.
  - N1: Q14 (`TransactionNotFoundError`, `404 transaction_not_found`) judged justified, mainly because every `BankingError` must have a code and no existing code fits; suggested rewording of Q14 and "Not returned by any endpoint today" in `api-errors.md`.
  - N2 to N8: `match=` on the title-guard `TypeError` (N2); new mutation V, transfer remembers `incoming` (N3); mutation P repeated for transfer (N4); crash fake should stage the record then raise (N5); one message duplicated in `_require_title` (N6); key in the record's repr vs. left out of the error message (N7); pin the `is not None` gate with `""` (N8). N9: no secrets in the plan.
- **Decisions:** None in this step (decisions recorded in the next entry).
- **Artifacts:** [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 6. Plan revision 3 (orchestrator edit), 2026-12-13 16:10

- **Outcome:** `plan.md` revision 3: a binding note at the top of Implementation steps and Revision history row 3. No design change; no third review round.
- **What happened:**
  - The note covers S1 (three rows in `test_domain_error_maps_to_problem_response`: 422 `idempotency_key_reused`, 409 `idempotency_key_in_use`, 404 `transaction_not_found`), N2 (`match="title must be a str or None, not bytes"`), N3 (mutation V), N4 (mutation P repeated for transfer), N5 (crash fake saves, then raises) and N8 (`""` in the malformed-key Bank test).
  - The note is binding over the steps below it where they differ; the original step text was not rewritten.
- **Decisions:**
  - Q14 kept as planned (the reviewer judged the new code justified).
  - N1's suggested rewording of Q14 and `api-errors.md`, N6 and N7 are not in the binding note. Reason: Not recorded.
  - The plan's status line still reads Draft (bold on Approved in the legend); not changed in this edit.
- **Artifacts:** [plan.md](plan.md) (revision 3, see Revision history row 3 and the note under Implementation steps)

### 7. Plan approved (owner), 2026-12-13 16:10

- **Outcome:** Plan approved under the owner's autopilot pre-approval; status In progress.
- **What happened:**
  - Q1 to Q3 and the reading of AC 3 as "the original successful response" were put to the owner in the thread, with a recommendation to keep them. No reply yet.
  - Work continues on the plan's defaults.
- **Decisions:**
  - Q1 to Q3 and the AC 3 reading stay as the defaults until the owner replies. Reason: everything stays local and uncommitted until the CR commit, so a change remains cheap.
  - Q14 is kept.
- **Artifacts:** [plan.md](plan.md) (revision 3), [reviews/plan-review-2.md](reviews/plan-review-2.md)

### 8. Implementation (developer), 2026-12-13 20:09

- **Outcome:** All implementation steps 1 to 11 done. 984 tests pass with 100% coverage (1529 statements, 242 branches). ruff, mypy (78 files), the release guard and the working-tree gitleaks scan are clean. Goes to code review.
- **What happened:**
  - The run hit a usage limit once and was resumed; the work was finished in the resumed run.
  - Steps done: the new exceptions and three error-mapping rows; `banking/idempotency.py` (fingerprint, record); `TransactionRepository.get`; the `IdempotencyRepository` Protocol, its in-memory implementation and `uow.idempotency`; replay, key reuse, expiry, the claim and transfer support in `Bank`; the `IdempotencyKeyHeader` API header, added at 34 call sites; docs (`architecture.md`, `api-errors.md`, guides 06, 07, 08 and 09).
  - Mutations A to V were all caught by the tests. Mutation M was run in a different form, the one FastAPI allows.
  - The suite takes 14 to 20 s on a loaded machine.
  - `git diff --stat HEAD`: 30 tracked files changed, 1689 insertions, 147 deletions (largest: `tests/test_bank.py` +761 lines, `src/banking/bank.py` 332 lines changed). Six new untracked files, 730 lines in total.
- **Decisions (deviations from the plan, as reported by the developer):**
  1. `api-errors.md` was written in step 1, not with the other docs, because the docs test requires every error code to be documented.
  2. Four pinned storage reprs in existing tests were updated.
  3. Mutation M was applied in a different form (the form FastAPI allows).
  4. The malformed-key API test sends every key as bytes, not only the non-ASCII one. Reason: httpx typing.
  5. Parametrized tests instead of copies.
  6. Extra tests beyond the plan's list. Which ones: Not recorded.
  7. Guide 06 §5 and the CR 06 bullet in `architecture.md` were corrected.
  8. Two separate messages for malformed keys; neither contains the key value.
  9. The "key is free again" tests already passed before `_claim` existed; mutation C pins them instead.
- **Open:**
  - The suggested `CLAUDE.md` line is left to the owner.
  - Purging expired idempotency records (follow-up).
  - The lone-surrogate transfer 500 (separate CR).
  - The owner's reply on Q1 to Q3 and the AC 3 reading is still pending.
- **Artifacts:**
  - New: `src/banking/idempotency.py`, `src/banking/api/idempotency.py`, `src/banking/in_memory/idempotency_repository.py`, `tests/test_idempotency.py`, `tests/api/test_api_idempotency.py`, `tests/in_memory/test_in_memory_idempotency_repository.py`.
  - Changed code: `src/banking/__init__.py`, `bank.py`, `exceptions.py`, `repositories.py`, `unit_of_work.py`, `in_memory/__init__.py`, `in_memory/transaction_repository.py`, `in_memory/unit_of_work.py`, `api/errors.py`, `api/routes/accounts.py`, `api/routes/transfers.py`, `api/schemas/problems.py`.
  - Changed tests: `tests/helpers.py`, `test_bank.py`, `test_exceptions.py`, `test_package.py`, `in_memory/test_in_memory_transaction_repository.py`, `in_memory/test_in_memory_unit_of_work.py`, `api/test_api_accounts.py`, `api/test_api_dependencies.py`, `api/test_api_errors.py`, `api/test_api_transfers.py`.
  - Changed docs: `docs/project/architecture.md`, `docs/project/api-errors.md`, `docs/python-guide/06-pythonic-practices.md`, `07-testing.md`, `08-async.md`, `09-fastapi.md`.

### 9. Code review 1 (python-reviewer), 2026-12-13 20:15

- **Outcome:** Verdict **ready**: 0 Must-fix, 0 Should-fix, Nice-to-know N1 to N12. All six acceptance criteria Met.
- **What happened:**
  - The reviewer re-ran every check: 984 tests pass, coverage 100% (1529 statements, 242 branches, 0 missed; every new module 100%); `ruff check`, `ruff format --check` (85 files) and `mypy` / `mypy --no-incremental` (78 files) clean; gitleaks working-tree scan clean; the private-data grep found nothing in the CR 12 changes.
  - Independent verification on a scratch copy outside the repository: mutations A, B, C, H, I, N, P (transfer), R, T, V and N8 (truthiness gate) were all caught. Concurrency probes on the real `Bank`: 40 opposite-direction keyed transfers with no deadlock and `_keys_in_flight` empty afterwards; a keyed deposit cancelled while waiting for the account lock releases its claim; one key used at once for a transfer and a deposit gives one `Transaction` and one `IdempotencyKeyInUseError`; a transfer replay with `" x "` after `"x"` returns the original `TRANSFER_OUT`. A header probe confirmed the `string_pattern_mismatch` / `string_too_long` errors documented in `api-errors.md`.
  - Every focus point holds: the try-lock claim and its `finally` on cancellation (N1), atomicity pinned by the crash test (N2), the expiry boundary (N3), the fingerprint canonicalisation (N4), replay can't leak the receiver's data (N5), the keyed-only guard order (N6), header and `Bank` key rules agree (N7).
  - Smaller notes: N6 gap (no test that a bytes title on *unknown* accounts raises `TypeError` before the lookup; still pinned indirectly through mutation Q); N8 two message texts duplicated; N9 `SimulatedCrashError` now defined in three test files; N10 a `str(operation)` conversion in a parametrized test; N11 `architecture.md` line 322 reflowed to 131 characters; N12 gated tests depend on how many units of work each call opens.
  - Plan deviations: the developer's list was not in `notes.md` when the reviewer worked, so the reviewer listed 9 differences found in the diff and judged all 9 **justified**. Matched against the developer's 9 in entry 8:
    - Reviewer 1 (deposit/withdraw replay tests merged) and 2 (extra tests, now listed) correspond to developer 5 (parametrize) and 6 (extra tests, which were "Not recorded" in entry 8).
    - Reviewer 4 (guide 06 updated) corresponds to developer 7.
    - Reviewer 7 (every malformed-header case sent as bytes) corresponds to developer 4.
    - Reviewer 3 (`tests/api/test_api_main.py` not changed), 5 (header description warns against personal data), 6 (crash fake wraps the real repository; the binding note's N5), 8 (`"klucz-ż"` added to the `Bank` malformed-key test) and 9 (docstring, comment and doc wording additions) were not in the developer's list.
    - Developer 1 (`api-errors.md` written in step 1), 2 (four pinned reprs updated), 3 (mutation M in another form), 8 (two malformed-key messages without the key value) and 9 ("key is free again" tests passed before `_claim`; mutation C pins them) were not named by the reviewer. Developer 8 is touched by the reviewer's N8.
  - The reviewer noted that plan review 2's N1 rewording and N6/N7 not being in the binding note is not a deviation.
- **Decisions (orchestrator):**
  - No fix round: nothing to fix.
  - N1 to N12 become follow-ups. In particular N6 (the bytes-title-before-lookup test) and N11 (the long line in `architecture.md`) are left as follow-ups. Reason for N11: `architecture.md` already has many lines over 100 characters, and no rule enforces a limit.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Commit approved (owner), 2026-12-13 20:15

- **Outcome:** Commit pre-approved under the owner's autopilot instruction; status Done.
- **What happened:**
  - Commit message: `feat: add idempotency keys for money operations (CR-012)`, on `feature/012-idempotency-keys`, stacked on `51f4f1e` (CR-011). The hash is not known at recording time.
  - At recording time, `git diff --stat HEAD` shows 30 tracked files changed (1689 insertions, 147 deletions, including the staged rename of the CR), plus 9 untracked paths: the 6 new code and test files (730 lines), and `notes.md`, `plan.md` and `reviews/` in this folder.
  - The owner's reply on Q1 to Q3 and the AC 3 reading ("the original *successful* response") is still pending.
- **Decisions:** Commit on the defaults. Reason: the branch stack is local and unpushed, so any change the owner asks for can follow in a fix commit.
- **Artifacts:** [notes.md](notes.md) summary sections; [README backlog](../README.md) row 012.
