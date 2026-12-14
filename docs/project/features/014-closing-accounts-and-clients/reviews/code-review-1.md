# Code review

> CR-014: Closing accounts and clients (soft close). Code review round 1 (python-reviewer,
> code mode), against [plan.md](../plan.md) revision 2 (Approved) and [request.md](../request.md).
> Scope: the uncommitted working tree on `feature/014-closing-accounts-and-clients` (git diff
> plus the untracked feature files). CR 16 is dropped, so in-memory storage is the only storage.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | **1179 passed**, coverage **100.00 %** (1778 statements, 286 branches, 0 missed); no untested lines in changed code |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 90 files already formatted |
| `mypy` | Success: no issues found in 83 source files |
| `mypy --no-incremental` | Success: no issues found in 83 source files |
| gitleaks working-tree scan (`git ls-files -co --exclude-standard -z \| xargs -0 -n1 gitleaks dir --config .gitleaks.toml --redact --no-banner --log-level warn`, from `development.md`) | No findings (exit 0) |
| Manual private-data grep of the added lines and the feature folder (home paths, real names, email domains, private IPs) | Clean: only fictional test names (`Ann Smith`, `Ben Jones`) and test placeholders (`wrong-password-0000`) |

**Mutations re-run by the reviewer.** Each one was applied alone to a throwaway copy of
`src/` and `tests/` outside the repository. The named test was run, and the copy was then
restored. The repository was never edited.

| # | Mutation | Result |
| --- | --- | --- |
| G | `close_account` without the account lock | caught |
| H | `close_client` without the account-lock loop | caught |
| J | `sorted(..., reverse=True)` in `close_client` | caught (the deadlock test times out) |
| K | `close_client` without `users.update` | caught |
| L | the `continue` for accounts closed earlier replaced by `pass` | caught |
| O | `rename_client` without the client lock | caught |
| P | `open_account` without the client lock | caught |
| R | close-account route with `CurrentUserDep` instead of `AdminDep` | caught |
| T | `DOMAIN_ERROR_DETAILS` lookup removed | caught |
| U | `User.deactivate` body emptied | caught (domain, login and token tests) |
| W | `close_client` without the client lock | caught |
| X | `_account_ids_of` called before the client lock | caught |
| Y | payout not appended to the ledger | caught |
| extra | account locks taken with `lock.acquire()` and released only on success (no `finally`) | **survived the whole suite** (see S1) |

## Focus areas

- **Lock order.** Every lock site in `bank.py` checked: `create_client` / `create_admin` take
  only `_users_lock`; `rename_client` / `open_account` take only the client lock (then the
  unit of work); deposit / withdraw take one account lock and transfer takes two (sorted);
  `close_account` takes one account lock; `close_client` takes the client lock, then account
  locks in `sorted()` order, then the unit of work. No code path takes a client lock while
  holding an account lock, and no path ever waits on `_users_lock` while holding another
  lock. The idempotency claim is a try-lock. The order is acyclic. **OK.**
- **AsyncExitStack release.** Correct use: a bare `await` for the locks (mypy
  `func-returns-value`), the unit of work entered last, so it commits before any lock is
  released, and the stack unwinds in reverse on errors and cancellation. The behaviour is
  right, but **no test proves the release on the error path** (S1).
- **close_client atomicity.** Payouts, account updates, the client, the user and all audit
  entries are staged in the one unit of work entered last on the stack.
  `test_close_client_stores_nothing_when_any_write_fails[1..9]` fails each of the nine writes
  in turn, and the IDs match the real write order (dollar payout, dollar account, euro payout,
  euro account, client, login, 3 audit entries). The asserts use loaded state, not
  `repr(storage)`. **OK.**
- **Account opened after the IDs are read.** `_account_ids_of` runs under the client lock, and
  `open_account` holds that lock through its commit. Mutations W and X are both caught by
  `test_concurrent_close_client_and_open_account_leave_no_open_account`. **OK.**
- **Ledger invariant.** `pay_out` goes through `_check_operation` / `_record`, so the entry is
  built before the balance is set. `CLOSING_PAYOUT` is a debit, and
  `test_close_client_keeps_the_ledger_invariant` plus the concurrent deposit test (payout
  150.00) pin it. Mutation Y is caught. **OK.**
- **Tokens of a deactivated user.** `get_current_user` re-reads the user and checks
  `is_active`. `test_closed_clients_token_is_rejected_at_once` shows a token that worked before
  the close gets `401 Could not validate credentials` right after it. The login form gives the
  same JSON as a wrong password (`test_closed_clients_login_returns_401_like_a_wrong_password`).
  **OK.**
- **Read-only property refactor.** `Client.status`, `Account.status` and `User.is_active` are
  properties over `_status` / `_is_active` slots. Each has a `pytest.raises(AttributeError)` test
  with a targeted `# type: ignore[misc]`. No reader changed, and every writer moved to
  `close()` / `deactivate()` or to the arrange callable. `copy.deepcopy` of the slotted objects
  still works (the repositories rely on it). **OK.** One stale docstring is listed in S2.
- **Admin-only routes.** `/clients/{id}/close` sits behind the router's `require_admin`, and
  `/accounts/{id}/close` takes `AdminDep` on the route. Both are in `ADMIN_ROUTES`, the
  403-before-422 test covers the close-account path, and
  `test_customer_closing_own_account_returns_403_forbidden` checks the case where only the
  role can fail. **OK.**
- **Fixed 401 detail.** `DOMAIN_ERROR_DETAILS` maps `UserNotFoundError` to
  `INVALID_CREDENTIALS`. The test asserts the exact detail and that the ID is absent from the
  whole body. Importing `api.security` from `errors.py` creates no cycle. **OK.**
- **Private-data rule.** Clean (see Checks). The audit `details` hold IDs only, and the
  no-personal-data test now includes a close with a payout. **OK.**

## Must fix

None.

## Should fix

### S1. No test proves `close_client` releases its locks when it fails

- **Location:** `tests/test_bank.py`, the close-client tests (for example
  `test_close_client_without_a_login_raises_runtime_error_and_stores_nothing`).
- **What is wrong:** one focus area of this CR is that `AsyncExitStack` releases every lock
  when the close fails halfway. The code is right, but the suite can't tell. I replaced the
  account-lock entry with `await self._lock_for(account_id).acquire()` and released the locks
  only just before `return client` (the classic "forgot the `finally`" bug). All 1179 tests
  still passed. No test calls a lock-taking method on the same `Bank` after a failed
  `close_client`. The fail-each-write test uses a separate `crashing_bank` whose locks are
  thrown away.
- **Standard:** [07 Testing](../../../../python-guide/07-testing.md) ("every behaviour needs a
  test"; mutation checks prove a test can fail) and
  [08 §5](../../../../python-guide/08-async.md#5-shared-state-and-locks) (locks enclose the
  commit and must always be released).
- **Fix:** extend the no-login test (or add a sibling) so that, after the `RuntimeError`, a
  deposit and a rename on the same bank complete within a timeout:

  ```python
      with pytest.raises(RuntimeError, match=re.escape(f"Client {client.id} has no login")):
          await bank.close_client(client.id, performed_by=TEST_USER_ID)

      # The failed close released every lock it took: a leaked one would make these wait for
      # ever, and the timeout turns that hang into a failure.
      async with asyncio.timeout(1):
          await bank.deposit(account.id, usd("1.00"), actor=admin)  # the account's lock
          await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)  # the client's
  ```

  Then re-run the "release only on success" mutation and confirm it is caught.
- **Why:** `AsyncExitStack` is correct today, but a later refactor (for example someone
  "simplifying" it to manual `acquire()` calls) would leave locks held after any 409 or 500.
  The next operation on that client would then hang for ever. This is the Python version of
  testing that a Java `finally { lock.unlock(); }` is really there. The
  [`asyncio.timeout`](https://docs.python.org/3/library/asyncio-task.html#asyncio.timeout)
  guard is the same one the race tests already use.

### S2. `Account.balance` docstring still lists only three writers

- **Location:** `src/banking/account.py:120`.
- **What is wrong:** it says `"""Current balance. Changes only through deposit(), withdraw()
  and transfer_to()."""`, but `pay_out()` now changes it too. The class docstring, the
  `_record` docstring and `architecture.md` were updated; this one line was missed.
- **Standard:** [06 Pythonic practices](../../../../python-guide/06-pythonic-practices.md),
  "docstrings on public classes and methods" (a docstring that is wrong is worse than none).
- **Fix:**

  ```python
      @property
      def balance(self) -> Money:
          """Current balance. Changes only through deposit(), withdraw(), transfer_to() and pay_out()."""
  ```

  (Wrap it to fit ruff's line length, for example "Changes only through the money verbs:
  deposit(), withdraw(), transfer_to() and pay_out().")
- **Why:** `help(Account.balance)` and IDE tooltips show this text. A reader who trusts it
  would miss that closing a client moves money.

## Nice to know

### N1. `in` on a `defaultdict` versus `[]`

`test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind` asserts
`UNKNOWN_ID not in bank._client_locks`. Python's `defaultdict.__missing__` runs only for `d[key]`,
never for `key in d` or `d.get(key)`, so the assertion can't create the lock it checks for. A
Java `HashMap.computeIfAbsent` is the closest match to `[]` here. A plain `get` never inserts.
That is why every lock-taking method runs `_require_*_exists` first.
([docs](https://docs.python.org/3/library/collections.html#collections.defaultdict.__missing__))

### N2. The deadlock test swallows unexpected errors

`test_concurrent_close_client_and_transfers_do_not_deadlock` gathers with
`return_exceptions=True` and asserts only the end state (plan review S3 asked for that). A
transfer that failed with an *unexpected* exception (say a `RuntimeError` from a future bug)
would be swallowed silently. One cheap extra line keeps the end-state focus and still catches
that:

```python
    results = await asyncio.gather(..., return_exceptions=True)
    assert {type(r) for r in results if isinstance(r, BaseException)} <= {AccountClosedError}
```

### N3. `get_by_client` returns the *first* login of a client

The in-memory `get_by_client` uses `next(..., None)` over every user. Today a client has
exactly one login, which `create_client` enforces. If a later CR ever allows several logins
per client, this method (and the `CLIENT_CLOSED` `user_id` detail) would silently deactivate
only one of them. Nothing to change now. It is worth one line in the "Notes for later CRs" of
whichever CR adds a second login.

### N4. Equality of read models in "logs nothing" tests

`assert await bank.audit_log() == before` works because `AuditLogPage` is a frozen dataclass,
so `==` compares field by field, entries included. That is a value-object comparison, like a
Java `record`'s generated `equals`. It is a neat way to say "nothing changed" in one line, and
it is stronger than comparing `total`.

### N5. History in code comments

`client.py:49` says "A plain attribute until CR 14; a read-only property now…". The lesson
belongs in guide 06 §2, which this CR already updates. In code, a comment that describes the
current rule ("read-only: changes only through close()") ages better than one that tells how
the code got here. The repo uses CR references widely, so this is a matter of taste, not a
defect.

## Plan deviations

| # | Deviation | Verdict |
| --- | --- | --- |
| 1 | `tests/test_package.py` gains `AccountNotEmptyError` / `ClientClosedError` (not in Changes by file) | **Justified.** The existing test lists every public name, so adding the two re-exports requires it. The plan simply missed the file. |
| 2 | Mutations W and X run in step 8 instead of step 7 | **Justified.** Both are detected by the open-account race test, which can only pass once `open_account` takes the client lock (step 8). Running them earlier would have shown a failure for the wrong reason. Both are caught (re-run above). |
| 3 | `keep_active` lives in `tests/helpers.py` | **Justified.** Two test modules use it (`test_user.py`, `test_api_security.py`), so the shared helper is the right home (07: shared setup in shared places). Guide 07 names the file correctly. |
| 4 | Mutation F split into F (type) and F2 (title) | **Justified.** The plan's F was two mutations joined by "or". Split, each is applied alone, as the mutation rules require, and `test_pay_out_records_closing_payout_of_the_whole_balance` asserts both. |
| 5 | Extra tests beyond the test plan (for example `test_close_account_emptied_by_a_withdrawal_marks_it_closed`, `..._checks_the_status_before_the_amount`, `..._checks_the_status_before_the_name`, `test_pay_out_with_non_client_raises_type_error`, `test_close_account_with_malformed_id_returns_422_validation_error`, `test_customer_closing_own_account_returns_403_forbidden`) | **Justified.** They pin Q13's check order, the `Decimal` `0.00 == 0` comparison and the "only the role fails" case. Each has a reason, none duplicates an existing assert, and none adds logic to a test. |
| 6 | `test_rejected_close_logs_nothing` parametrizes an `arrange` callable (`leave_as_is` / `close_its_client`) | **Justified.** The three cases need different arrangements, and a callable keeps `if` out of the test, the same pattern as plan review S1 and guide 07. |
| 7 | `CrashingUsers` docstring changed to "whose every method fails" | **Justified.** It was already inaccurate (`get` and `get_by_username` raised too), and the two new methods raise as well. |
| 8 | Guide 06 §3 `__slots__` text updated (`("_name", "_status", "id")`, "`name` and `status` must not also appear") | **Justified.** The refactor made the quoted tuple stale. CLAUDE.md requires the matching guide page to be kept current. |

No unjustified deviations. All 13 plan steps are done. Every acceptance criterion (AC1 to
AC5) and Q5, Q6, Q10, Q11 and Q16 is implemented and covered by the named tests.

## Verdict

**ready**: no Must-fix items. S1 (a lock-release test) and S2 (one docstring) are small and
should be applied before the commit. Neither changes the design.
