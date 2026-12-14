# Notes for CR-014: Closing accounts and clients (soft close)

> Kept by: scribe agent. A log entry is appended after every workflow step; the summary
> sections are filled in at the end.
> Request: [request.md](request.md) · Plan: [plan.md](plan.md) · Reviews: [reviews/](reviews/)

## Summary

- **Status:** Done
- **Started / finished:** 2026-12-13 / 2026-12-14
- **Commit:** `feat: add closing accounts and clients (CR-014)` on `feature/014-closing-accounts-and-clients`, stacked on 721cecc (CR-013). The hash is in `git log` for this file.

Admins can now soft-close an account (`POST /api/v1/accounts/{id}/close`, only when the balance is zero) and a client (`POST /api/v1/clients/{id}/close`). Closing a client does four things in one unit of work: it pays out each open account's balance as a `CLOSING_PAYOUT` ledger entry titled "Paid out externally", closes those accounts, closes the client and deactivates its login. It writes one `ACCOUNT_CLOSED` audit entry per account it closes, plus one `CLIENT_CLOSED`. Closed records stay readable but reject any further operation (`409 account_closed` / `409 client_closed`). Client writes are serialised by a new per-client `asyncio.Lock`, which every method takes before any account locks.

## What changed

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | New `ClientClosedError` and `AccountNotEmptyError` (names the account ID and balance). |
| `src/banking/__init__.py` | Exports the two new exceptions. |
| `src/banking/client.py` | `Client.close()`; `status` became a read-only property backed by `_status`; `rename` rejects a closed client (Q5). |
| `src/banking/account.py` | `Account.close()` (closed → `AccountClosedError`, non-zero → `AccountNotEmptyError`) and `Account.pay_out()` (a `CLOSING_PAYOUT` entry); `status` read-only; `Account.open` rejects a closed client; the `balance` docstring lists `pay_out()` (code review S2). |
| `src/banking/user.py` | `User.deactivate()` (one-way and idempotent); `is_active` read-only property. |
| `src/banking/transaction.py` | `CLOSING_PAYOUT_TITLE = "Paid out externally"`; the `title` comment covers a payout's note. |
| `src/banking/audit.py` | Removes the "CR 14" markers from `ACCOUNT_CLOSED` and `CLIENT_CLOSED` (both are used now). |
| `src/banking/repositories.py` | `UserRepository` Protocol gains `update` and `get_by_client`. |
| `src/banking/in_memory/user_repository.py` | In-memory `update` and `get_by_client` (returns `User \| None` and sees staged users). |
| `src/banking/bank.py` | `close_account` (one account lock, one unit of work, one audit entry) and `close_client` (client lock, then account locks in sorted ID order via `AsyncExitStack`, one unit of work). New `_client_locks` registry, which `rename_client` and `open_account` now take too. |
| `src/banking/api/routes/accounts.py` | `POST /{account_id}/close` with a route-level `AdminDep` (the router is open to customers). |
| `src/banking/api/routes/clients.py` | `POST /{client_id}/close` on the admin router. |
| `src/banking/api/errors.py` | Maps `ClientClosedError` and `AccountNotEmptyError` to 409; `UserNotFoundError` → 401 now has a fixed detail ("Could not validate credentials"). |
| `src/banking/api/schemas/problems.py` | New `client_closed` and `account_not_empty` error codes. |
| `src/banking/api/schemas/transactions.py` | The `title` comment covers the closing-payout note (plan review S7). |
| `tests/test_account.py`, `tests/test_client.py`, `tests/test_user.py` | `close`, `pay_out`, `deactivate`, read-only properties, check order. `test_can_operate` uses an arrange callable (plan review S1). |
| `tests/test_exceptions.py` | Messages of the two new exceptions. |
| `tests/test_bank.py` | `close_account` / `close_client` behaviour, atomicity, audit entries, races (rename, open_account, transfers, deadlock), no lock left behind, keyed retry after close (Q16). The "audit entries under concurrency" test now renames ten different clients (plan review S2). The no-login test checks that locks are released (code review S1). |
| `tests/in_memory/test_in_memory_user_repository.py` | `update` and `get_by_client`. |
| `tests/helpers.py` | `close_in_storage` replaced by `close_client_of`; new `keep_active` arrange helper. |
| `tests/api/test_api_accounts.py`, `tests/api/test_api_clients.py` | The two close endpoints: 200, 404, 409s, 422, customer 403, records the admin, closed records still readable. |
| `tests/api/test_api_auth.py`, `tests/api/test_api_dependencies.py`, `tests/api/test_api_security.py` | A closed client's login gives 401 like a wrong password, and its token is rejected at once. `authenticate` is parametrized with an arrange callable. |
| `tests/api/test_api_errors.py` | The 401 for `UserNotFoundError` does not carry the user ID. |
| `tests/api/test_api_main.py` | New routes in the 401/403 walks, plus a 403-before-422 case for a malformed path. |
| `tests/api/test_api_transfers.py` | Uses `close_client_of` instead of writing storage directly. |
| `tests/test_package.py` | New public names can be imported. |
| `docs/project/architecture.md` | Closing design, per-client lock and global lock order, the "actor snapshot" reasoning (the pre-lock `is_active` check). |
| `docs/project/api-errors.md` | `client_closed`, `account_not_empty`, and the new endpoints under existing codes. |
| `docs/python-guide/06-pythonic-practices.md` | §2: going from a plain attribute to a read-only property (`Client.status`); §3: stale `__slots__` text corrected. |
| `docs/python-guide/07-testing.md` | §6: parametrize the arrangement, not a flag (`keep_active` / `User.deactivate`). |
| `docs/python-guide/08-async.md` | §5: the client lock, the global lock order, `AsyncExitStack` for a variable number of locks, and re-checking race tests when a lock is added. |
| `docs/python-guide/09-fastapi.md` | §8: one admin route on a router open to customers. |
| `docs/project/features/014-closing-accounts-and-clients/` | `request.md` (moved from the inbox), `plan.md`, `reviews/plan-review-1.md`, `reviews/code-review-1.md`, this `notes.md`. |
| `docs/project/features/README.md` | Backlog row 014. |

## Decisions and deviations from the plan

- **The branch is stacked on CR-013** (`feature/013-admin-audit-log`, 721cecc) instead of `main`, at the owner's request. It needs a rebase onto `main` once CR-013 is merged.
- **Q6 (flagged, still with the owner): per-client `asyncio.Lock` and a new global lock order.** The order is: a client's lock first, then account locks in sorted ID order, never a client lock while holding an account lock. `rename_client`, `open_account` and `close_client` take the client lock after an existence check. This replaces the architecture's earlier "`open_account` and `rename_client` take no lock".
- **Q5 (flagged, still with the owner; goes beyond the CR):** a closed client can't be renamed or get a new account (`409 client_closed`). The rule lives in `Client.rename` and `Account.open`.
- **Q7 (flagged, still with the owner; departs from the CR 11 note):** `deactivate` does not take `_users_lock`, which protects only unique usernames. The client lock serialises that write instead.
- **Architect defaults (Q1 to Q4, Q8 to Q16):**
  - Both close endpoints return 200 with the closed resource.
  - Already-closed accounts get the existing `409 account_closed`.
  - A payout is recorded through the transaction `title`.
  - A closed client's login behaves like any inactive user, and its username stays taken.
  - Audit `details` hold IDs only.
  - `close_client` skips accounts that are already closed and closes zero-balance accounts without a payout.
  - Admin code never raises `UserNotFoundError`: a missing login is a `RuntimeError` (500).
  - `status` and `is_active` are read-only. `deactivate()` is idempotent, but a second `close()` raises.
  - Customers can't close accounts (403).
  - The check order is fixed.
  - Closing the last account doesn't close the client.
  - The clock is read once per entry.
  - A keyed retry after a close replays the original, and a new key gets `409 account_closed` (Q16, added from plan review S6).
- **Only one plan review round and one code review round.** Neither review had a Must-fix. Plan revision 2 and the review fixes applied only the reviewer's concrete items. CR 10, CR 11 and CR 13 set the precedent.
- **Not applied:** plan review N4 (an early exit for a second concurrent `close_client`), because that branch couldn't be tested.
- **Implementation deviations (all judged justified in code review 1):**
  1. `tests/test_package.py` updated for the new exports.
  2. Mutations W and X run in step 8 rather than with `close_client`.
  3. `keep_active` placed in `tests/helpers.py`.
  4. Mutation F split into F and F2.
  5. Extra tests: status checked before name, status before amount, close after a withdrawal, a `pay_out` type guard, a malformed account ID returning 422, and a customer closing their own account getting 403.
  6. `test_rejected_close_logs_nothing` takes an arrange callable.
  7. `CrashingUsers` docstring updated.
  8. Stale `__slots__` text in guide 06 §3 corrected.
- **Interruption:** the developer hit the weekly usage limit during the review fixes. The owner stashed the work as "014 WIP", and the orchestrator restored it with `git stash apply --index`. The stash is kept as a backup.

## Review outcome

- **Plan review 1** (approved with changes; 0 Must-fix, 7 Should-fix). The reviewer prototyped the concurrency design, which held.
  - **S1** (arrange callable instead of an `is_active` flag): resolved in revision 2 and implemented.
  - **S2** (the concurrent-audit test renames ten different clients): resolved.
  - **S3** (the deadlock test uses `racing_bank` and asserts only the end state): resolved.
  - **S4** (assert `UNKNOWN_ID not in bank._client_locks`, plus no-lock-left-behind tests and mutations Z and Z2): resolved.
  - **S5** (mutations W, X and Y): resolved.
  - **S6** (Q16 keyed retry after close): resolved, with `test_keyed_retry_after_close_client_replays_the_original`.
  - **S7** (stale `architecture.md` and `title` comment): resolved.
  - N1 to N3 and N5 to N7 applied; N4 not applied (see above).
- **Code review 1** (verdict **ready**; 0 Must-fix, 2 Should-fix). The reviewer independently re-ran 13 mutations, and all were caught.
  - **S1** (no test proved that a failed `close_client` releases its locks; a "release only on success" mutation survived): resolved in review fixes 1. The no-login test now runs a deposit and a rename under `asyncio.timeout(1)`. Both lock mutations (account locks, client lock) now fail it.
  - **S2** (the `Account.balance` docstring didn't name `pay_out()`): resolved.
  - N1 to N5 not applied; they are listed under Follow-ups.

## Tests

- 1179 tests pass (+114 over CR-013's 1065); coverage 100% (1778 statements, 286 branches at implementation), including every changed module.
- `ruff check .` and `ruff format --check .` are clean; `mypy` strict is clean (83 source files); the release guard and the working-tree gitleaks scan are clean.
- Mutation checks:
  - The developer ran A to Z2 (with F split into F and F2), plus the two lock-release mutations for code review S1. All were caught and reverted, and the reverts were checked with `cmp`.
  - The reviewer re-ran 13 mutations independently.

## Lessons learned

- **Plain attribute first, read-only property when a rule appears:** `Client.status`, `Account.status` and `User.is_active` became properties without changing a single reader, and mypy listed every writer. See [06 §2 getters, setters and `@property`](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property).
- **`__slots__` with properties:** a property's name must not also appear in `__slots__`. See [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **Two-level lock order to avoid deadlock** (client lock, then account locks in sorted ID order). Adding a lock can make an old race test unable to fail, so re-check race tests whenever a lock is added. See [08 §5 shared state and locks](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **`contextlib.AsyncExitStack`** for a variable number of async context managers. It unwinds in reverse order on success, on an error and on cancellation. Don't assign the result of `enter_async_context(lock)` (mypy `func-returns-value`). `asyncio.Lock` is FIFO-fair. See [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks) and [08 §7 async context managers](../../../python-guide/08-async.md#7-async-context-managers-and-iterators).
- **Testing that locks are released on failure:** after the expected exception, use the same locks again inside `asyncio.timeout(1)`, so a leaked lock fails the test instead of hanging it. See [08 §4 timeouts and cancellation](../../../python-guide/08-async.md#4-timeouts-and-cancellation) and [08 §9 testing async code](../../../python-guide/08-async.md#9-testing-async-code).
- **`defaultdict`:** `key in d` and `d.get(key)` never insert a key; only `d[key]` does. That is why lock-taking methods check that the client exists first (code review N1). See [08 §5](../../../python-guide/08-async.md#5-shared-state-and-locks).
- **Parametrize the arrangement, not a flag:** pass `keep_active` or the unbound `User.deactivate` as a `Callable[[User], None]`, so no `if` is needed in the test. See [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste).
- **Frozen-dataclass equality as "nothing changed":** `assert await bank.audit_log() == before` (code review N4). See [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate).
- **One admin-only route on a router open to customers:** use a route-level `AdminDep`. Dependencies run before path validation, so the response is 403 before 422. See [09 §8 role checks on the router](../../../python-guide/09-fastapi.md#role-checks-on-the-router) and [09 §8 dependencies run before the body is validated](../../../python-guide/09-fastapi.md#dependencies-run-before-the-body-is-validated).
- **Don't leak IDs in error details:** the 401 for `UserNotFoundError` now has a fixed detail. See [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place).
- **Comments that state the current rule age better than comments that tell history** (code review N5). See [06 §13 documentation](../../../python-guide/06-pythonic-practices.md#13-documentation).
- **AI workflow:**
  - Flagged questions with defaults (Q5 to Q7) let autopilot continue while the owner decides.
  - The reviewer prototyped the risky concurrency claims before approving the plan, and found a surviving mutation in code review. Mutations are evidence, not opinion.
  - Shelving work with `git stash` and restoring it with `git stash apply --index` (keeping the stash) survived a usage-limit interruption.
  - See [claude-guide 05 the flow](../../../claude-guide/05-feature-workflow.md#the-flow).
- **Not in the guide yet:**
  - Mutation checks are still not explained (same gap as the CR-013 follow-up).
  - Recovering from an interrupted session (stash and restore) is not covered in the Claude guide.
  - See Follow-ups.

## Follow-ups

- **Owner decision on Q5, Q6 and Q7.** If the owner disagrees, change them in a fix commit:
  - Q5: let a closed client be renamed or get an account.
  - Q6: a different way to serialise client writes, which changes `architecture.md` and guide 08 §5.
  - Q7: `deactivate` takes `_users_lock`, which adds it to the lock order.
- **Add a line to the CLAUDE.md "Async conventions"** about the per-client lock and the global lock order (client lock first, then account locks in sorted ID order; never a client lock while holding an account lock). Left to the owner, since agents don't edit CLAUDE.md here.
- **Rebase `feature/014-closing-accounts-and-clients` onto `main`** after CR-013 (`feature/013-admin-audit-log`) is merged, before opening the PR.
- **N1:** optionally add a comment to `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind` explaining that `in` on a `defaultdict` never inserts.
- **N2:** in `test_concurrent_close_client_and_transfers_do_not_deadlock`, assert that every exception gathered with `return_exceptions=True` is an `AccountClosedError`, so unexpected errors aren't swallowed.
- **N3:** if a later CR allows several logins per client, revisit `UserRepository.get_by_client` (it returns the first login) and the `CLIENT_CLOSED` `user_id` detail.
- **N4:** nothing to change. Consider using frozen-dataclass `==` as the "nothing changed" assertion pattern in other tests.
- **N5:** reword history-telling comments (for example `client.py` "A plain attribute until CR 14…") to state the current rule.
- **CR 15 (hard close):** a closed client's username stays taken until CR 15 deletes the login. The login delete must hold the client lock.
- **Guide updates:**
  - Add a section on mutation checks to `docs/python-guide/07-testing.md` (carried over from CR-013).
  - Consider a short note in `docs/claude-guide/05-feature-workflow.md` on resuming a feature after an interruption (stash, `apply --index`, re-run the tests).
- `docs/project/architecture.md` was updated in this CR, so there is no architecture follow-up.

## Log

<!-- The scribe appends one entry per step below. Never edit earlier entries. -->

### 1. Feature created (orchestrator), 2026-12-13 20:57

- **Outcome:** Feature folder created; status Requested.
- **What happened:**
  - `/implement-cr` (run under the owner's autopilot) moved the CR from `docs/project/inbox/14-closing-accounts-and-clients.md` to `request.md` unchanged (git records it as a rename).
  - `plan.md` and `notes.md` were copied fresh from `_template/`; `reviews/` created.
  - Branch `feature/014-closing-accounts-and-clients` was created from `feature/013-admin-audit-log` (commit 721cecc), stacked on CR-013 as the owner asked, instead of from `main`.
  - The CR depends on CR 06 (Deposits and withdrawals), CR 11 (Authentication and roles) and CR 13 (Admin audit log), all Done. It lists hard close (CR 15) as out of scope. It does not mention CR 16; CR 16 (SQLite persistence) was dropped by the owner, and the CR text stays unchanged.
- **Decisions:** Stack the branch on `feature/013-admin-audit-log` rather than branching from `main` (owner's request).
- **Artifacts:** [request.md](request.md), [plan.md](plan.md) (template), [reviews/](reviews/)

### 2. Plan (architect), 2026-12-13 21:09

- **Outcome:** `plan.md` revision 1 written, status Draft; 15 open questions with defaults, three flagged for the owner (Q5, Q6, Q7).
- **What happened:**
  - Domain: `Account.close()` (raises `AccountClosedError` if already closed, new `AccountNotEmptyError` if the balance isn't zero), `Account.pay_out()` (a `CLOSING_PAYOUT` entry titled "Paid out externally"), `Client.close()`, `User.deactivate()` (one-way, idempotent); `Client.status`, `Account.status` and `User.is_active` become read-only properties. New `ClientClosedError`.
  - `Bank.close_account`: one account lock, one unit of work, one `ACCOUNT_CLOSED` audit entry. `Bank.close_client`: takes the client lock, then every account lock in sorted ID order through `AsyncExitStack`; in one unit of work it closes the client, deactivates its login, pays out and closes each open account, and logs one `ACCOUNT_CLOSED` per account plus one `CLIENT_CLOSED`. Accounts that are already closed are skipped; open accounts at zero are closed without a payout.
  - New per-client lock registry (`Bank._client_locks`), also taken by `rename_client` and `open_account`. `UserRepository` gains `update` and `get_by_client`.
  - API: `POST /api/v1/accounts/{id}/close` (`AdminDep` on the route, since the accounts router is open to customers) and `POST /api/v1/clients/{id}/close`, both `200` with the closed resource. The `UserNotFoundError` → 401 mapping gets a fixed detail ("Could not validate credentials") so it can't leak a user ID.
  - Test plan maps every acceptance criterion and question to named tests; mutation checks A to V (22). Changes span about 30 files, including `architecture.md`, `api-errors.md` and python-guide pages 06, 07, 08 §5 (`AsyncExitStack`, lock order) and 09 §8.
- **Decisions:** Flagged for the owner; the orchestrator asks in the thread and continues on the defaults meanwhile (everything is local, so changes stay cheap):
  - **Q6 (changes the concurrency design):** a per-client `asyncio.Lock` and a new global lock order: a client's lock first, then account locks in sorted ID order; never a client lock while holding an account lock. The architecture's "`open_account` and `rename_client` take no lock" changes.
  - **Q5 (beyond the CR):** a closed client can't be renamed or get a new account (`409 client_closed`).
  - **Q7 (departs from the CR 11 note):** `deactivate` does not take `_users_lock`, because that lock protects only unique usernames; the client lock serialises the write instead.
  - Q1 to Q4 and Q8 to Q15 keep their defaults (for example: 200 with the resource, a closed client's login behaves like any inactive user, closing the last account doesn't close the client, customers can't close accounts).
- **Artifacts:** [plan.md](plan.md)

### 3. Plan review 1 (python-reviewer), 2026-12-14 01:02

- **Outcome:** Approved with changes: 0 Must-fix, 7 Should-fix, 7 Nice-to-know. The concurrency design needs no change.
- **What happened:**
  - The reviewer checked the risky claims with a throwaway prototype (a `Bank` subclass with the planned methods, run on the real package and deleted afterwards). It confirmed one global lock order with no deadlocks (client lock first, then account locks in sorted ID order; the idempotency claim set is a try-lock and never waits), the planned race outcomes, and that mutations G, H, O and P are caught. It also confirmed that `AsyncExitStack` releases every lock on cancellation and when the commit fails, that the `AsyncExitStack` typing passes mypy `--strict`, and that a route-level `AdminDep` returns 403 before 422 for a malformed path UUID.
  - Should-fix (all test-plan and doc edits):
    - **S1:** two parametrized tests (`tests/test_user.py` `test_can_operate`, `tests/api/test_api_security.py`) set `is_active` from a parameter. Parametrize an `arrange` callable instead (`keep_active` or `User.deactivate`), so the tests need no `if`.
    - **S2:** `test_concurrent_admin_actions_lose_no_audit_entry` renames one client ten times. Under the new client lock those renames run one after another, so the test can no longer fail. Rename ten different clients instead.
    - **S3:** the deadlock test must use `racing_bank`, because with the plain `bank` even a reversed lock order (mutation J) can't deadlock. Assert only the end state, and drop the `GatedUnitOfWork` fallback.
    - **S4:** assert `UNKNOWN_ID not in bank._client_locks`, not that the dict is empty, since fixtures that open accounts create client locks. Add tests showing that rename and open_account for an unknown client leave no client lock behind, plus mutations that remove the `_require_client_exists` pre-checks.
    - **S5:** add mutations W (`close_client` without the client lock), X (account IDs read before taking the client lock) and Y (payout not appended to the ledger).
    - **S6:** new Q16: a keyed retry of an operation that succeeded before the close replays the original, and a new key gets `409 account_closed`. Pin it with `test_keyed_retry_after_close_client_replays_the_original`.
    - **S7:** two texts become stale. The "Existence and ownership check before locking" section of `architecture.md` must explain why the pre-lock `actor.is_active` check stays safe. The `title` comment in `api/schemas/transactions.py` must also cover the closing-payout note.
  - Nice-to-know: N1 how `AsyncExitStack` unwinds and why `asyncio.Lock` is FIFO-fair; N2 the description of mutation L is wrong (it makes `close_client` raise `AccountClosedError`); N3 don't assign the result of `enter_async_context(lock)` (mypy `func-returns-value`); N4 an optional early exit for a second concurrent `close_client`; N5 a closed client's username stays taken until CR 15; N6 small text fixes (`close_in_storage` has five call sites, not four; `# type: ignore[misc]` in the read-only tests; note in Q11 that `deactivate()` is idempotent but `close()` raises); N7 CR 15 compatibility checked.
- **Decisions:** None from the owner. Q5, Q6 and Q7 are still pending with the owner; work continues on the defaults. Next step: architect revision 2 to apply S1 to S7.
- **Artifacts:** [reviews/plan-review-1.md](reviews/plan-review-1.md), [plan.md](plan.md) (revision 1, unchanged)

### 4. Plan revision 2 (architect), 2026-12-14 01:06

- **Outcome:** `plan.md` revision 2 written; it applies all seven Should-fix items (S1 to S7) and N1 to N3 and N5 to N7. N4 is not applied. The design is unchanged.
- **What happened:**
  - **S1:** `test_can_operate` (`tests/test_user.py`) and the `authenticate` test (`tests/api/test_api_security.py`) now parametrize an arrange callable (`keep_active` or `User.deactivate`) instead of assigning `is_active`. The step 11 snippet, Changes by file, an Alternatives row and a guide 07 note were updated to match.
  - **S2, S3:** `test_concurrent_admin_actions_lose_no_audit_entry` now renames ten different clients (with a snippet). Reasoning §3 and Risks say race tests must be re-checked when a lock is added, with a matching guide 08 §5 note. The deadlock test uses `racing_bank` and asserts only the end state, and the `GatedUnitOfWork` fallback is dropped.
  - **S4, S5:** the "no lock left behind" tests assert `UNKNOWN_ID not in bank._client_locks`, in one test parametrized over `close_client`, `rename_client` and `open_account`. Mutation N is re-targeted, and Z and Z2 are added (they remove the `_require_client_exists` pre-checks). Mutations W (no client lock in `close_client`), X (account IDs read before the client lock) and Y (payout not appended to the ledger) are added.
  - **S6:** new Q16: a keyed retry of an operation that succeeded before the close replays the original, and a new key gets `409 account_closed`. It is pinned by `test_keyed_retry_after_close_client_replays_the_original`, with Reasoning §10 and an Alternatives row.
  - **S7:** a new Design paragraph, "The actor snapshot", and Reasoning §11 explain why the pre-lock `actor.is_active` check stays safe. The plan now rewrites the "can never become false" sentence in `architecture.md` and adds the `title` comment in `api/schemas/transactions.py` to Changes by file. Nice-to-know: N1 (how `AsyncExitStack` unwinds on cancellation, and that `asyncio.Lock` is fair), N2 (mutation L described correctly), N3 (bare `await` on `enter_async_context`, plus the mypy note), N5 (a closed client's username stays taken), N6 (text fixes) and N7 (`client.close()` comes before the login lookup; Q13 and the CR 15 note).
- **Decisions:** N4 (an early exit for a second concurrent `close_client`) is not applied: that branch could not be tested. It is recorded under Alternatives. Q5, Q6 and Q7 stay with the owner, and the defaults are kept.
- **Artifacts:** [plan.md](plan.md) (revision 2), [reviews/plan-review-1.md](reviews/plan-review-1.md)

### 5. Plan approved (owner), 2026-12-14 01:06

- **Outcome:** Plan revision 2 is pre-approved under the owner's autopilot; implementation can start.
- **What happened:**
  - No second review round. Review 1 had no Must-fix, and revision 2 applies only the reviewer's own concrete items without changing the design. CR 13 followed the same precedent.
  - Q5, Q6 and Q7 were put to the owner in the thread, each with a recommendation. The owner has not replied yet.
- **Decisions:** Skip plan review round 2 (reason above). Work continues on the defaults for Q5 (a closed client can't be renamed or get a new account), Q6 (a per-client lock, taken before any account locks) and Q7 (`deactivate` does not take `_users_lock`) until the owner replies.
- **Artifacts:** [plan.md](plan.md) (revision 2)

### 6. Implementation (developer), 2026-12-14 01:26

- **Outcome:** Plan steps 1 to 13 done, test-first; 1179 tests pass (+114), coverage 100% (1778 statements, 286 branches); ruff, mypy (83 files), the release guard and the working-tree gitleaks scan are clean.
- **What happened:**
  - Domain: new exceptions (`ClientClosedError`, `AccountNotEmptyError`); `Client.close()`, `User.deactivate()`, `Account.close()` and `Account.pay_out()`; `Client.status`, `Account.status` and `User.is_active` became read-only properties (the old `close_in_storage` test helper became `close_client_of`).
  - Storage and service: `UserRepository.update` and `get_by_client` (Protocol and in-memory); `Bank.close_account` and `Bank.close_client`; `rename_client` and `open_account` now take the per-client lock.
  - API: `POST /api/v1/accounts/{id}/close` and `POST /api/v1/clients/{id}/close`, the `client_closed` / `account_not_empty` problem types in `api/errors.py` and `schemas/problems.py`, and the fixed 401 detail for `UserNotFoundError`.
  - Docs: `architecture.md`, `api-errors.md` and python-guide pages 06, 07, 08 and 09 updated.
  - Every planned mutation A to Z2 (F split into F and F2) was caught by the tests twice, then reverted; the revert was checked with `cmp` and a checksum of `src/`.
  - `git diff --stat`: 38 tracked files changed, 2187 insertions, 170 deletions (14 under `src/`, 16 under `tests/`, 7 docs, plus the backlog README); the CR rename to `request.md` is staged.
- **Decisions:** Deviations from `plan.md`, each small:
  1. `tests/test_package.py` updated for the new package exports (not listed in the plan).
  2. Mutations W and X were run in step 8 (client lock in rename/open) rather than with `close_client`.
  3. The `keep_active` arrange helper lives in `tests/helpers.py`.
  4. Mutation F was split into F and F2.
  5. Extra tests beyond the plan: status checked before name, status checked before amount, close after a withdrawal, a `pay_out` type guard, a malformed account ID returning 422, and a customer closing their own account getting 403.
  6. `test_rejected_close_logs_nothing` takes an arrange callable (no logic in the test).
  7. The `CrashingUsers` test-double docstring was updated.
  8. Stale `__slots__` text in guide 06 §3 was corrected.
  - Q5, Q6 and Q7 are still with the owner; the defaults are implemented.
- **Artifacts:** [plan.md](plan.md); `src/banking/` (`__init__.py`, `account.py`, `api/errors.py`, `api/routes/accounts.py`, `api/routes/clients.py`, `api/schemas/problems.py`, `api/schemas/transactions.py`, `audit.py`, `bank.py`, `client.py`, `exceptions.py`, `in_memory/user_repository.py`, `repositories.py`, `transaction.py`, `user.py`); `tests/` (`api/test_api_{accounts,auth,clients,dependencies,errors,main,security,transfers}.py`, `helpers.py`, `in_memory/test_in_memory_user_repository.py`, `test_{account,bank,client,exceptions,package,user}.py`); docs `docs/project/{architecture,api-errors}.md`, `docs/python-guide/0{6,7,8,9}-*.md`

### 7. Code review 1 (python-reviewer), 2026-12-14 01:31

- **Outcome:** Ready: 0 Must-fix, 2 Should-fix, 5 Nice-to-know. All focus areas hold.
- **What happened:**
  - The reviewer re-ran every check: 1179 tests pass, coverage 100% (1778 statements, 286 branches); ruff check, ruff format, mypy (also `--no-incremental`), the working-tree gitleaks scan and a manual private-data grep are clean.
  - The reviewer re-ran 13 planned mutations (G, H, J, K, L, O, P, R, T, U, W, X, Y) on a throwaway copy outside the repo, and all were caught. One extra mutation survived the whole suite: account locks taken with `lock.acquire()` and released only on success (no `finally`).
  - Focus areas confirmed: an acyclic lock order (client lock, then account locks in sorted order, then the unit of work), the `AsyncExitStack` use, `close_client` atomicity (all nine writes fail in turn), no account opened after the IDs are read, the ledger invariant for `CLOSING_PAYOUT`, a deactivated user's token rejected at once, the read-only property refactor, admin-only close routes, the fixed 401 detail for `UserNotFoundError`, and no private data.
  - Should-fix:
    - **S1:** no test proves that `close_client` releases its locks when it fails (this is what the surviving mutation shows). Fix: after the `RuntimeError` in the no-login test, a deposit and a rename on the same bank must finish inside `asyncio.timeout(1)`. Then re-run the "release only on success" mutation.
    - **S2:** the `Account.balance` docstring (`src/banking/account.py:120`) lists only `deposit()`, `withdraw()` and `transfer_to()`. It must also name `pay_out()`.
  - Nice-to-know:
    - N1: `in` on a `defaultdict` never inserts the key; only `[]` does.
    - N2: the deadlock test's `return_exceptions=True` could swallow unexpected errors. Suggested one-line assert on the exception types.
    - N3: `get_by_client` returns only the first login, so a CR that allows several logins per client must revisit it.
    - N4: comparing frozen-dataclass read models with `==` is a strong way to say "nothing changed".
    - N5: code comments that tell history ("until CR 14") age worse than ones that state the current rule.
  - All 8 implementation deviations were judged justified. All 13 plan steps are done, and AC1 to AC5 and Q5, Q6, Q10, Q11 and Q16 are covered by tests.
  - `git diff --stat` unchanged since implementation: 38 tracked files, 2187 insertions, 170 deletions.
- **Decisions:** The developer applies S1 and S2 before the commit (fixes round 1). The Nice-to-know items are optional. Q5, Q6 and Q7 are still with the owner.
- **Artifacts:** [reviews/code-review-1.md](reviews/code-review-1.md)

### 8. Interruption (orchestrator), 2026-12-14 16:09

- **Outcome:** The work was interrupted and then restored intact; 1179 tests pass after the restore.
- **What happened:**
  - The developer reached the weekly usage limit while applying the code review fixes.
  - Meanwhile the owner switched branches and shelved the uncommitted work as the stash "014 WIP".
  - When the owner was back on `feature/014-closing-accounts-and-clients`, the orchestrator restored the work with `git stash apply --index`, which also restored the staged rename of the CR to `request.md`.
  - The stash was kept as a backup (`git stash list` still shows `stash@{0}: On feature/014-closing-accounts-and-clients: 014 WIP`).
  - After the restore, all 1179 tests passed.
- **Decisions:** Use `apply` rather than `pop`, so the stash stays as a backup until the commit exists.
- **Artifacts:** None (no files changed in this step).

### 9. Review fixes (developer), 2026-12-14 16:09

- **Outcome:** Both Should-fix items from code review 1 are fixed. 1179 tests pass with 100% coverage; ruff, mypy and the release guard are clean.
- **What happened:**
  - **S1:** `test_close_client_without_a_login_raises_runtime_error_and_stores_nothing` (`tests/test_bank.py`) now also runs a deposit and a `rename_client` on the same bank inside `asyncio.timeout(1)`, so a lock that was not released fails the test instead of hanging. Two mutations that release locks only on success each made the test fail with `TimeoutError`: one for the account locks and one for the client lock. Both were reverted, and the revert was checked with `cmp`.
  - **S2:** the `Account.balance` docstring (`src/banking/account.py`) now reads "Changes only through deposit(), withdraw(), transfer_to(), pay_out()."
  - `git diff --stat` is now 38 tracked files, 2194 insertions and 171 deletions (up from 2187 / 170 at implementation). By area: `src/` 15 files (+432 / -47), `tests/` 16 files (+1459 / -80), docs 7 files (+303 / -44). The CR rename to `request.md` is staged.
- **Decisions:** There is no second code review round. The fixes are small, each one was verified by a mutation, and CR 10 and CR 11 set the precedent. The Nice-to-know items N1 to N5 are not applied and become follow-ups.
- **Artifacts:** `tests/test_bank.py`, `src/banking/account.py`, [reviews/code-review-1.md](reviews/code-review-1.md)

### 10. Commit approved (owner), 2026-12-14 16:09

- **Outcome:** The commit was pre-approved under the owner's autopilot. The message is `feat: add closing accounts and clients (CR-014)`, on `feature/014-closing-accounts-and-clients`, stacked on 721cecc (CR-013).
- **What happened:**
  - The scribe summary was written before the commit, so it is committed with the code.
  - Q5, Q6 and Q7 are still with the owner. A fix commit can follow if the owner decides differently.
- **Decisions:** Commit on the defaults for Q5, Q6 and Q7 instead of waiting for the owner's answers.
- **Artifacts:** This `notes.md`, [plan.md](plan.md), [reviews/](reviews/)
