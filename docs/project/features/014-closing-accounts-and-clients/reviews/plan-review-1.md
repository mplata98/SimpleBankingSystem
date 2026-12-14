# Plan review

Feature: CR-014 Closing accounts and clients (soft close). Reviewed: `plan.md` revision 1,
against `request.md`, the current code on the feature branch (stacked on CRs 01-13),
`docs/project/architecture.md`, `CLAUDE.md`, python-guide pages 06-09 and CR 15
(`docs/project/inbox/15-hard-close.md`). CR 16 is dropped, so storage is in memory only.

## Summary

The plan is thorough and the concurrency design is correct. Every acceptance criterion has
tests, the layering is respected (sync domain verbs, async `Bank` orchestration, thin routes),
and the new lock order (a client lock first, then account locks in sorted ID order, and never
a client lock while holding an account lock) is deadlock-free. I checked the risky claims with
a throwaway prototype: a `Bank` subclass with the planned `close_client`, `close_account`,
locked `rename_client` and `open_account`, run on the real package and the project `.venv`,
with switches for the plan's mutations. Every claim it tests holds.

There are no Must-fix items. The Should-fix items are gaps in the test plan and in the docs:
two parametrized tests can't be moved to `deactivate()` without logic in tests, one existing
race test silently loses its power, two "no lock behind" tests are missing or would not work
as written, the deadlock test needs `racing_bank` named, and two unplanned behaviours (replay
after close, stale `actor` snapshot) need a decision written down.

## What the prototype verified

Source: a scratch file outside the repo (deleted with the scratchpad). Each line is one
observed run.

| Scenario (racing bank = a yield before every commit) | Plan | Mutation |
| --- | --- | --- |
| `gather(close_client, deposit 50)` on a 100.00 account | deposit first, payout **150.00**, balance 0.00, ledger sums to 0.00 | **H** (no account locks): payout 100.00, balance 0.00, **ledger sums to 50.00**. Detected. |
| `gather(close_account, deposit)` on an empty account | `[Account, AccountClosedError]`, CLOSED | **G** (no lock): both succeed, account **OPEN with 10.00**. Detected. |
| `gather(close_client, rename)` | `[Client, ClientClosedError]` | **O**: both "succeed", rename lost (name unchanged, CLOSED). Detected. |
| `gather(close_client, open_account)` | `[Client, ClientClosedError]`, only closed accounts | **P**, and also *close_client without its client lock*: a new **OPEN account under a CLOSED client**. Detected. |
| 50 opposite transfers each way with `close_client` in the middle | no hang; all 100 transfers succeed, then the close: both accounts CLOSED at 0.00, ledgers sum to 0.00 | **J** (reverse order): **deadlock (timeout)**, even with only 5 transfers each way and the close at any position |
| Same, mutation J, plain `bank` (no yields) | n/a | **No deadlock** (the close runs in one go; 50 later transfers get `AccountClosedError`). So the test needs `racing_bank`. |
| `close_client` cancelled while waiting for its 2nd account lock | client lock and 1st account lock released, nothing stored | n/a |
| `close_client` cancelled at the pre-commit yield | locks released, client ACTIVE, account OPEN, ledger unchanged, login active | n/a |
| The unit of work's commit raises | the exception propagates; every lock released | n/a |
| `gather(close_client, close_account)` on an empty account, both orders | both succeed; exactly one `ACCOUNT_CLOSED` entry (the skip works) | n/a |
| Two `close_client` at once | `[Client, ClientClosedError]`, one payout | n/a |
| Keyed deposit, `close_client`, same key again, new key, all at once | `[Transaction, Client, IdempotencyKeyInUseError, Transaction]`; claim set empty afterwards; ledger invariant holds | n/a |
| Keyed deposit, close, then retry with the same key | **replay returns the original deposit (200-style), although the account is CLOSED**; a new key gets `AccountClosedError` | see S6 |
| mypy `--strict` on `await stack.enter_async_context(lock)` and `uow = await stack.enter_async_context(new_uow())` | passes; `uow` is `UnitOfWork` | `x = await stack.enter_async_context(lock)` fails with `func-returns-value` (see N3) |
| FastAPI: route-level `admin: AdminDep` with a malformed path UUID | **403**, not 422 | n/a |

Deadlock-freedom argument (confirmed): the waits-for graph has three kinds of lock. The
`_users_lock` is only ever taken alone (`create_client` / `create_admin`). The account locks
are always taken in ascending ID order, after the client lock if there is one. The client lock
is never requested while an account lock is held. The idempotency claim set never *waits*: it
is a try-lock that raises `IdempotencyKeyInUseError` at once, so holding a claim while waiting
for an account lock can't close a cycle. Nobody ever waits on a claim. One global order with no
waiting on try-locks means no cycle is possible.

## Must fix

None.

## Should fix

### S1. Two parametrized tests assign `is_active` from a parameter; `deactivate()` can't replace that without a branch

- **Where:** plan step 11 and Changes by file (`tests/test_user.py`, `tests/api/test_api_security.py`).
  The code: `tests/test_user.py:216` (`user.is_active = is_active` in `test_can_operate`, with
  True and False cases) and `tests/api/test_api_security.py:197` (`user.is_active = active` in
  `test_authenticate_rejects_wrong_password_unknown_user_and_inactive_user_alike`).
- **What is wrong:** the plan says "direct `is_active = False` writes become `deactivate()`".
  These two are not `= False`: the value comes from the parameter. Once `is_active` is
  read-only, the obvious fix is `if not is_active: user.deactivate()`, which puts logic in a
  test.
- **Standard:** `07-testing.md` ("no logic inside tests"); CLAUDE.md testing conventions.
- **Fix:** parametrize the *arrangement* instead of the value. An unbound method is a plain
  function of its instance, so `User.deactivate` fits `Callable[[User], None]`:

  ```python
  def keep_active(user: User) -> None:
      """Leave the user as created (active)."""

  @pytest.mark.parametrize(
      ("role", "owns_account", "arrange", "expected"),
      [
          (Role.ADMIN, False, keep_active, True),
          ...
          (Role.CUSTOMER, True, User.deactivate, False),
      ],
      ...
  )
  def test_can_operate(..., arrange: Callable[[User], None], expected: bool) -> None:
      user = User(...)
      arrange(user)
  ```

- **Why:** the test keeps one straight line of Arrange/Act/Assert, and the parametrize table
  still reads like a truth table. Add both files to step 11 explicitly.

### S2. `test_concurrent_admin_actions_lose_no_audit_entry` loses its point once renames take the client lock

- **Where:** plan step 8, Risks; code `tests/test_bank.py:3047`.
- **What is wrong:** the test fires ten `racing_bank.rename_client` calls on **one** client,
  with the comment "all ten renames are in flight at once". With the client lock they run one
  after another, so the audit appends no longer overlap. The test still passes, but it can no
  longer catch a lost audit append, which is what it exists for (architecture: "appends need no
  lock"). The comment becomes false too.
- **Standard:** `07-testing.md` (a test must be able to fail; every claim needs a test), plan
  step 8's own "run the mutation" discipline.
- **Fix:** rename ten *different* clients (arranged with `add_client`), or open accounts for
  ten different clients, and update the comment:

  ```python
  clients = [await add_client(bank, f"Ann Smith {n}") for n in range(10)]
  # Ten different clients, so ten different client locks: all ten renames are in flight at once.
  await asyncio.gather(
      *(racing_bank.rename_client(c.id, "Ben Jones", performed_by=TEST_USER_ID) for c in clients)
  )
  ```

- **Why:** when a lock is added, every test that used that code path to create concurrency has
  to be re-checked. Otherwise a race test turns into a sequential test without anyone noticing.

### S3. The deadlock test must name `racing_bank`

- **Where:** Test plan, "Notes for the tests", the deadlock bullet; mutation J.
- **What is wrong:** the bullet does not say which bank. With the plain `bank`, nothing
  suspends, so even reversed lock order **cannot** deadlock (verified: mutation J, plain bank,
  50 transfers each way, no hang). With `racing_bank` it deadlocks reliably, even with 5
  transfers each way. Also, the expectation "transfers after the close get
  `AccountClosedError`" does not hold with `racing_bank`. The close first spends two units of
  work (existence check, ID read), so by the time it queues for the account locks, all 100
  transfers are queued ahead of it and succeed. The close runs last.
- **Standard:** `08-async.md` §5; the existing comment at `tests/test_bank.py:1741` ("through
  the plain `bank` nothing suspends, so even locks in request order ... could neither deadlock
  nor race").
- **Fix:** "The deadlock test uses `racing_bank` ... `return_exceptions=True` and asserts only
  the end state (both accounts CLOSED at 0.00, each ledger sums to its balance), not how many
  transfers failed." Drop the `GatedUnitOfWork` fallback: it isn't needed.
- **Why:** a deadlock test that can't deadlock under its mutation gives false confidence. The
  plan's fallback ("raise the count") would never help with the plain bank.

### S4. "No lock behind" tests: one would fail as written, two are missing

- **Where:** Test plan AC2 row (`test_close_unknown_client_leaves_no_lock_behind`), "Notes for
  the tests" ("`assert not bank._client_locks`"), Reasoning §3 (the pre-check in
  `rename_client` / `open_account`).
- **What is wrong:**
  1. Every fixture that opens an account (`opened_account`, ...) now goes through
     `open_account`, which takes, and so *creates*, a client lock. Any test that arranges a
     known account and then asserts `not bank._client_locks` fails, whatever the code does.
  2. The plan adds `_require_client_exists` to `rename_client` and `open_account` precisely so
     that unknown IDs create no client lock, but no test or mutation covers it. Removing either
     pre-check would go unnoticed.
- **Standard:** `07-testing.md` (every behaviour needs a test); `08-async.md` §5 ("existence
  check before the lock").
- **Fix:** assert on the key, not on emptiness, and add the two tests and mutations:

  ```python
  # `in` on a defaultdict never inserts; only `[]` does.
  assert UNKNOWN_ID not in bank._client_locks
  ```

  Add `test_rename_unknown_client_leaves_no_client_lock_behind` and
  `test_open_account_for_unknown_client_leaves_no_client_lock_behind` (or one parametrized
  test over the three client-locking methods), plus mutations "`_require_client_exists`
  removed from `rename_client`" and "... from `open_account`".
- **Why:** a `defaultdict` creates the entry on *read* with `[]`, which surprises Java
  developers (a `HashMap.get` never inserts). That is the whole reason for the pre-check, so
  the test should pin it per method.

### S5. Mutation list: three mutations missing

- **Where:** Mutation checks table.
- **What is wrong / fix:** add these rows (each verified or traced):

  | # | Mutation | Must fail |
  | --- | --- | --- |
  | W | `close_client` without `self._client_lock_for(client_id)` | `test_concurrent_close_client_and_open_account_leave_no_open_account` (prototype: an OPEN account under a CLOSED client) |
  | X | `_account_ids_of` called *before* the client lock is entered | same test (the ID list misses the account opened in between) |
  | Y | `close_client` forgets `await uow.transactions.append(payout)` | `test_close_client_keeps_the_ledger_invariant` |

- **Why:** W and X are exactly the "account opened after its IDs are read" race you asked
  about. The plan argues it away in prose (§3, §5), and these mutations prove the test holds
  it.

### S6. Decide and pin: a keyed retry after the account was closed replays the original

- **Where:** Open questions (new Q16); Test plan AC1.
- **What is wrong:** `_replay` runs before the domain's closed check, so a retry with the same
  `Idempotency-Key` of a deposit that succeeded *before* the close returns the original
  transaction (201, no money moved), although AC1 says the closed account "rejects further
  operations". The prototype confirmed this, and that a new key gets `AccountClosedError`. That
  is the right behaviour (a retry is not a further operation: it asks "what happened to my
  request?", and IETF's Idempotency-Key draft and Stripe both return the stored response), but
  the plan never states it and no test pins it.
- **Standard:** CLAUDE.md "every acceptance criterion needs a test"; the plan's own rule that
  defaults are written down.
- **Fix:** add Q16 "A keyed retry of an operation that succeeded before the close replays the
  original; any new operation gets `409 account_closed`", and
  `test_keyed_retry_after_close_client_replays_the_original` (Bank level; the customer can't
  retry over HTTP any more, because their login is disabled, so an admin actor is the realistic
  case).
- **Why:** without the decision, a future reviewer could "fix" the replay into a 409. That
  would break the idempotency contract (CR 12) for a request that really did succeed.

### S7. Architecture and schema text that becomes false

- **Where:** Changes by file (`docs/project/architecture.md`, missing
  `src/banking/api/schemas/transactions.py`).
- **What is wrong:**
  1. architecture.md (Concurrency, "Existence and ownership check before locking") says this
     check-then-act "is only safe because the facts it checks can never become false". From
     CR 14, one fact can: `actor.is_active`, read from the request's `User` snapshot before the
     lock. It is still safe, because deactivation only happens in `close_client`, which closes
     every account of that client in the same commit, under those accounts' locks. So an
     in-flight customer operation that passed `_require_accessible` gets `AccountClosedError`
     after the lock (the prototype confirms that no money moves after the close). That reason
     has to be written down, or a later CR that deactivates a user *without* closing accounts
     (for example disabling an admin) would break the guarantee silently.
  2. `api/schemas/transactions.py:28` comments `title` as "a transfer's title". Q3 widens it to
     "a transfer's title, or a closing payout's note". Update it there too, and check for a
     `Field(description=...)` shown at `/docs`.
- **Fix:** add both files to Changes by file, with a sentence like: "Since CR 14 `is_active` can
  change after the check; this is safe only because `close_client` closes every account of the
  deactivated login in the same commit, under their locks. Any future deactivation must keep
  that or re-check the actor under the lock."
- **Why:** docs that state an invariant are what the next architect relies on (CR 15 will
  delete logins). An invariant that is quietly false is worse than none.

## Nice to know

### N1. Why `AsyncExitStack` is the right tool, and what it does on cancellation

The plan's Reasoning §4 is correct, and the prototype confirms it: cancelled while waiting for
the second account lock, the stack released the client lock and the first account lock.
Cancelled at the commit yield, nothing was stored and every lock was freed. When the commit
itself raised, every lock was still released. Each `enter_async_context` registers its
`__aexit__` the moment the enter succeeds, so a half-entered stack unwinds exactly what was
entered, in reverse. The Java equivalent is a `Deque<AutoCloseable>` closed in a `finally`
loop. `ExitStack` is that pattern built in
([docs](https://docs.python.org/3/library/contextlib.html#contextlib.AsyncExitStack)). One subtlety
worth a sentence in guide 08 §5: `asyncio.Lock` is fair (FIFO, and since 3.12 a newcomer can't
barge past a woken waiter). That is why the race tests are deterministic, and why
`close_client` ends up behind every transfer that queued before it.

### N2. Mutation L does something different from what the table says

Removing the `continue` does not "pay out or log again" an account closed earlier. Its balance
is 0, so `pay_out` is skipped and `account.close()` raises `AccountClosedError`, which aborts
the whole `close_client`. `test_close_client_skips_accounts_closed_earlier` still fails, so the
mutation is useful, but the description should say "close_client raises AccountClosedError".

### N3. Don't assign the result of `enter_async_context(lock)`

`asyncio.Lock.__aenter__` returns `None`, so `held = await stack.enter_async_context(lock)` is a
mypy `--strict` error (`func-returns-value`, verified). The plan's code already writes it as a
bare `await`. It is worth a comment so the developer doesn't "tidy" it. For the unit of work,
the assignment is right: `__aenter__` returns `Self`, and mypy infers `UnitOfWork` (verified,
matching the plan's typeshed note).

### N4. A second concurrent `close_client` takes every account lock before it learns the client is closed

Harmless (verified: one payout, `ClientClosedError`), but it briefly blocks money operations
for nothing. A cheap early exit is a status read in the same short unit as
`_account_ids_of`, under the client lock. That is safe, because only holders of the client lock
change the client's status. Optional, and the final `client.close()` stays the authoritative
check.

### N5. A closed client's username stays taken

`User.deactivate()` keeps the login, and `InMemoryUserRepository.add` scans every user, so
`ann.smith` can never be registered again until CR 15 deletes the login. That fits a soft close
(the record must stay unambiguous for audits). Still, it is a visible product rule. Consider
one line in Q4 or architecture.md so the owner sees it.

### N6. Small accuracy fixes in the plan text

- Step 11 says `close_in_storage` has "four callers". There are five call sites
  (`tests/test_bank.py:1100`, `:1669`, `tests/api/test_api_accounts.py:255`,
  `tests/api/test_api_transfers.py:179`, `:319`). None of them closes the client of the login
  the test then acts as (they use `api` = admin, or close Ben's client while acting as Ann), so
  switching to `close_client_of` is safe.
- The read-only tests (`test_client_status_is_read_only` etc.) assign to a read-only property
  on purpose, so they need `# type: ignore[misc]` with a short reason, as the repo already does
  for runtime guards.
- `User.deactivate()` is idempotent while `Client.close()` / `Account.close()` raise on a second
  call. That is a deliberate asymmetry (no 409 exists for a login), and one sentence in Q11
  would stop a reviewer from "making them consistent".

### N7. CR 15 compatibility (checked)

`close_client` calls `client.close()` before `users.get_by_client`, so closing an ANONYMISED
client (no login) raises `ClientClosedError`, not the `RuntimeError` branch. Keep that order and
pin it with a comment. `_require_active` using `is not ACTIVE` already blocks rename and close of
an anonymised client. CR 15's anonymise needs only the client lock (no balances), which fits the
global order.

## Checklist

- **Completeness:** AC1-AC5 each map to domain, `Bank` and API tests. Q5 (closed client
  can't be renamed or get an account) and Q6 (serialised client writes) have tests. Gaps: S4,
  S5, S6.
- **Architecture:** layering is respected. The concurrency change is explicit, flagged for the
  owner (Q6) and justified (Reasoning §3, §5). Docs gap: S7.
- **Standards:** no getters/setters (read-only properties plus domain verbs), `Decimal`
  money, custom exceptions with a flat hierarchy and complete mapping, `Protocol`
  repositories, locks enclosing the commit, existence check before every lock. Test-standard
  gap: S1.
- **Steps:** small, ordered, test-first, including exports, error mapping, docs and the
  mutation run. Step 11 needs S1. Step 8 needs S2.
- **Risks / open questions:** realistic, with sensible defaults. Add Q16 (S6).
- **Secrets / private data:** none in `plan.md` or `request.md` (only placeholder names and
  test constants).

## Verdict

**approved with changes:** apply S1-S7 (all test-plan and doc edits, no design change). The
concurrency design (client lock, global lock order, `AsyncExitStack`, three units of work in
`close_client`) is sound and needs no change.
