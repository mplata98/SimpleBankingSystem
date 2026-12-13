# Code review

> Reviewer: python-reviewer agent, code mode, round 1. Feature: CR-012 Idempotency keys.
> Reviewed: the uncommitted changes on `feature/012-idempotency-keys` (`git diff` plus the
> untracked files) against `request.md` and `plan.md` revision 3, including the binding
> "Revision 3 changes" note. CR 16 is dropped, so nothing about SQLite was expected.

## Checks run

| Check | Result |
| --- | --- |
| `pytest --cov=banking --cov-report=term-missing` | 984 passed; coverage **100%** (1529 statements, 242 branches, 0 missed). Every new module is at 100%. |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 85 files already formatted |
| `mypy` | Success: no issues found in 78 source files |
| `mypy --no-incremental` | Success: no issues found in 78 source files |
| gitleaks working-tree scan (`git ls-files -co --exclude-standard -z \| xargs -0 -n1 gitleaks dir --config .gitleaks.toml --redact ...`, from `docs/project/development.md`, using the binary in the pre-commit cache) | No findings (exit 0) |
| Private-data grep (local paths, real e-mail addresses, the owner's name) over all files git would commit | Nothing in the CR 12 changes. The only hit is the pre-existing GitHub badge URL in `README.md`, which is public and outside this CR. |

**Independent verification.** All of this ran outside the repository, and nothing in the
working tree was changed:

- **Mutations**, on a scratch copy of `src/` and `tests/`. Every mutation was caught:
  - **A**, the claim check removed: 4 tests fail.
  - **B**, the claim released before the locks and the commit: the different-accounts race
    test fails.
  - **C**, the `finally` removed: both "key is free again" tests fail.
  - **H**, `>` instead of `>=`: 3 tests fail.
  - **I**, expiry ignored: 2 tests fail.
  - **N**, the header pattern not anchored: 9 tests fail.
  - **P**, for the transfer: `_remember` in its own unit of work fails the crash test.
  - **R**, the keyed guards run for unkeyed calls too: the unkeyed-order test fails.
  - **T**, the title not stripped: 1 test fails.
  - **V**, the transfer remembers `incoming`: 3 tests fail.
  - **N8**, a truthiness gate (`if idempotency_key:`) instead of `is not None`: 2 tests fail.
- **Concurrency probes** on the real `Bank` over `YieldingUnitOfWork`:
  - 40 opposite-direction keyed transfers with distinct keys finish with no deadlock and leave
    `_keys_in_flight` empty.
  - A keyed deposit cancelled while it **waits for the account lock** (the lock held by the
    probe) releases its claim.
  - The same key used for a transfer A→B and a deposit to B at the same moment gives one
    `Transaction` and one `IdempotencyKeyInUseError`.
  - A transfer replay with `" x "` after `"x"` returns the original `TRANSFER_OUT` of the
    sender's account.
- **Header probe** (Pydantic, default Rust regex engine): `"abc\n"`, `"a b"` and `" ab"` give
  `string_pattern_mismatch`, and 256 characters give `string_too_long`. This matches what
  `api-errors.md` documents.

## Must fix

None.

## Should fix

None.

## Nice to know

**N1. The claim is a try-lock, and its correctness rests on three facts the code shows well
(`bank.py`, `_claim` and the two `with self._claim(request):` sites).**

- The `in` check and the `add` have no `await` between them.
- The `finally` runs when the exception is thrown into the generator at `yield`. That covers
  `CancelledError` too: I confirmed it for a task cancelled both at the gated commit and while it
  waited for the account lock.
- The claim never waits, so it is never an edge in a wait-for graph.

The nesting `with claim: async with (locks..., uow):` is the important part. Context managers
exit in reverse order, so the commit happens first, then the locks are released, then the claim.
Mutation B shows the account lock alone isn't enough, because two requests with the same key on
different accounts take different locks. Java comparison: this is `Set.add()` on
`ConcurrentHashMap.newKeySet()` returning `false`, but here the single-threaded event loop gives
the atomicity for free. ([contextlib.contextmanager](https://docs.python.org/3/library/contextlib.html#contextlib.contextmanager))

**N2. Atomicity is pinned by behaviour, not by reading the code.** The new
`CrashingIdempotencyRecords` stages the record and *then* raises (the binding note's N5).
`test_crash_while_saving_the_record_moves_no_money[deposit|withdraw|transfer]` then checks the
balances, the ledgers and the absence of a record. Mutation P, which saves the record in a
separate unit of work, fails it for the transfer as well. This is the same pattern as a database
transaction that writes the idempotency row and the money in one `COMMIT`.

**N3. Expiry boundary.** `expires_at = transaction.timestamp + IDEMPOTENCY_KEY_TTL`, and
`is_expired` is `now >= expires_at`. Three test files pin both sides:

- `test_idempotency.py` tests 1 µs before, exactly at, and after `expires_at`.
- `test_bank.py`: a retry at 24 h minus 1 µs replays; a retry at exactly 24 h runs again and
  then replays the *new* transaction; an expired key can be used for a different operation.

`SettableClock` is a real object with a `__call__`. That is the Pythonic replacement for
patching `datetime.now`, and Java developers will recognise it as an injected `java.time.Clock`.
One theoretical edge, already accepted in the plan's Risks: a clock that returns naive datetimes
*after* a record exists gives a `TypeError` in `is_expired`, not a `ValueError`. It needs a
`Bank` built with a broken clock that changes its behaviour halfway, so leave it.

**N4. Fingerprint canonicalisation is "as the domain would store it", applied consistently.**

- `f"{money.amount:.2f}"` is exact because `Money` caps the amount at two decimals.
- The title is stripped (`None` stays `None`, and `None` is distinct from `"null"`, which is
  tested).
- The operation name comes from `TransactionType`. It is a `StrEnum`, so `json.dumps` writes
  its value (`"TRANSFER_OUT"`); I checked this.
- A JSON array with `ensure_ascii=True` makes the encoding unambiguous and pure ASCII, including
  for a lone surrogate.

Teaching point: `json.dumps([...])` is a cheap and *injective* way to serialise a tuple of
strings before hashing. `"|".join` is not injective, and `test_fingerprint_encoding_is_unambiguous`
shows the collision it avoids.

**N5. A replay can't leak the receiver's data (`bank.py`, `transfer`).**

- `_remember(uow, request, outgoing)` stores the sender's entry ID, with a comment that says why.
- `test_transfer_retry_with_same_key_returns_original_without_moving_money` asserts
  `retry == original` and `retry.type is TransactionType.TRANSFER_OUT`.
- The HTTP replay test compares `json()` for the transfer route too.
- Mutation V (remember `incoming`) fails 3 tests.

The record itself holds only IDs, a digest and a time (`IdempotencyRecord`), so the store keeps
no personal data even though it is never purged.

**N6. The keyed-only guard order (Q13) is implemented exactly as planned.** Both
`_change_balance` and `transfer` compute `_KeyedRequest` only under
`if idempotency_key is not None:`. In both, this comes after `_require_uuid` / `_require_user`
(and, for transfers, the same-account check) and before `_require_accessible`.

- `test_unkeyed_deposit_with_non_money_and_unknown_account_raises_account_not_found` pins the
  old order.
- `test_keyed_transfer_to_the_same_account_still_raises_same_account_first` pins that the
  same-account check still wins over a `str` money and a malformed key.
- The `""` case pins `is not None` over truthiness (mutation N8).

Small gap: Q13's change (2), "a non-`str` title raises `TypeError` before
`AccountNotFoundError`", has no test with an *unknown* account. The bytes-title test uses real
accounts. It is still effectively pinned: without `_require_title`, `json.dumps` fails first
with a different message, so mutation Q is caught. If you want the order spelled out:

```python
async def test_keyed_transfer_with_bytes_title_raises_type_error_before_lookup(
    bank: Bank, admin: User
) -> None:
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    with pytest.raises(TypeError, match=re.escape("title must be a str or None, not bytes")):
        await transfer(uuid4(), uuid4(), usd("10.00"), actor=admin, title=b"Rent",
                       idempotency_key=KEY)
```

**N7. Header validation (`api/idempotency.py`) and `Bank` agree.**

- The header uses `pattern="^[!-~]{1,255}$"` plus `max_length`, and `Bank` uses
  `IDEMPOTENCY_KEY_PATTERN.fullmatch`, from the same constant, so no key can pass the edge and
  then fail in `Bank` with a 500.
- Why `^...$` is safe here: Pydantic's default Rust engine treats `$` as end of text. Python's
  `re` treats `$` as "end, or before a final `\n`", so under `regex_engine="python-re"`
  `"abc\n"` would pass the header and then `Bank`'s `fullmatch` would reject it. That would be a
  `ValueError` and a 500. Nothing selects that engine today, and HTTP servers reject newlines in
  header values anyway, so this is a fact to remember, not a fix.
- The OpenAPI test pins `required`, `maxLength` and the exact pattern.
- The `401` before `422` ordering is pinned for all three routes.

**N8. Two rule texts exist twice.**

- `_require_money` and `_require_title` in `bank.py` copy `Account`'s messages. This is plan
  review 2's N6, which wasn't adopted. Tests pin both copies to the same text, so drift would
  be caught.
- The key rule has two spellings: `"Idempotency key must be 1 to 255 ..."` in
  `IdempotencyRecord` and `"idempotency_key must be 1 to 255 ..."` in
  `_require_idempotency_key`. The first is about a record field and the second about an
  argument, so the difference can be defended.

Leave both as they are. If a third copy appears, a module constant such as
`IDEMPOTENCY_KEY_RULE = "1 to 255 visible ASCII characters (no spaces)"` is the idiomatic fix.

**N9. `SimulatedCrashError` is now defined in three test files.** They are `test_bank.py`,
`in_memory/test_in_memory_unit_of_work.py`, and the new
`in_memory/test_in_memory_idempotency_repository.py`. The pattern predates this CR. When a
fourth copy is needed, move it to `tests/helpers.py`, as `YieldingUnitOfWork` was moved in this
CR (guide 07: shared helpers live in `helpers.py`).

**N10. `test_fingerprint_changes_with_every_part` in `tests/test_idempotency.py` needs a
`str(operation)`.** This is because the parametrized tuple types the operation as
`str | None`. Splitting it into two parameters, `("operation", "arguments")`, would remove the
conversion and keep the test free of logic (guide 07: no logic in tests). This is cosmetic.

**N11. Docs.**

- `architecture.md` line 322 was reflowed to 131 characters, which is longer than the
  surrounding text. Cosmetic.
- The new sections in `api-errors.md`, guide 08 §5 ("a try-lock without a lock") and guide 09
  (required headers) are accurate against the code. I checked `string_too_long` and
  `string_pattern_mismatch`, the `loc`, and the 409 precedence.
- Guide 06's `_BALANCE_OPERATIONS` snippet was updated, so the guide no longer shows the old
  `Account.deposit` argument.

**N12. Gated tests feed units of work from an iterator** (`iter([...])` in
`test_request_while_same_key_is_in_flight_raises_in_use` and its siblings), so they depend on
how many units each call opens. The coupling was known since CR 10, and the comments say which
unit serves which call. If `Bank` ever opens another unit, these tests fail loudly with
`StopIteration`, so they can't pass silently.

## Acceptance criteria

| AC | Status | Evidence |
| --- | --- | --- |
| Header required on the three money routes; missing → 422 problem | Met | `test_money_route_without_idempotency_key_returns_422_validation_error[3 routes]` (exact `errors` entry), the malformed and 255-character tests, the 401-before-422 test, and the OpenAPI test |
| Keys scoped per user and remembered for 24 hours | Met | `test_same_key_from_two_users_performs_both_operations`, `test_same_key_from_admin_and_customer_both_return_201`, `test_records_are_kept_per_user`, the 24 h boundary tests (N3) |
| A retry with the same key and body returns the original response, without repeating the operation (read as the original *successful* response, Q3) | Met | `test_retry_with_same_key_and_body_returns_the_original_response[3 routes]`, `..._amount_written_differently_...`, `..._even_if_the_operation_would_now_fail`, the `Bank` replay tests, `test_failed_operation_is_not_remembered`, the crash test |
| The same key with a different body → 422 `idempotency_key_reused` | Met | The HTTP test with 5 variants (amount, currency, account, route, title); the `Bank` tests for operation, account, money, title, swapped accounts |
| Two concurrent same-key requests perform it at most once | Met | Exact counts under `racing_bank` (10 deposits, 10 transfers, different accounts); the gated in-use test; "free again" after failure and after cancellation; other keys and users don't wait; the tolerant HTTP test |
| In-memory store behind an async Protocol | Met | `IdempotencyRepository` Protocol, `InMemoryIdempotencyRepository`, `uow.idempotency`, repository and unit-of-work tests; mypy checks conformance through the Protocol-typed property |

## Plan deviations

The developer's own list of 9 deviations was not in the feature folder when I reviewed
(`notes.md` has no implementation entry yet). Below are the 9 differences from `plan.md` rev. 3
that I found in the diff, each judged. The scribe should match them against the developer's
list.

1. **The deposit and withdraw replay tests are merged** into one
   `test_retry_with_same_key_returns_original_without_moving_money[deposit|withdraw]` (with
   `@OPERATIONS`), instead of separate `test_deposit_retry_...` and `test_withdraw_retry_...`.
   **Justified**: guide 07 prefers parametrize over copy-paste. The mutation table's J and U
   names now refer to the `[deposit]` case.
2. **Tests beyond the plan**: `None` vs `"null"` in the fingerprint; key-pattern tests;
   non-UTC zero-offset expiry; an expired key used for a different request; a failed keyed
   request retried with another body; swapped transfer accounts; concurrent keyed transfers;
   keyed transfer with non-`Money`; a malformed key before the lookup.
   **Justified**: each pins a stated rule, and none of them duplicates another test.
3. **`tests/api/test_api_main.py` not changed**, although the plan's file table lists it.
   **Justified**: it only lists routes and OpenAPI metadata and makes no money `POST`.
4. **Guide 06 updated** (the `_BALANCE_OPERATIONS` snippet and a note), which is not in the
   plan's doc list. **Justified**: the old snippet would have shown code that no longer exists.
5. **The header description adds "don't put personal data in it"**. **Justified**: it puts the
   plan's CR 15 note ("the API docs advise against personal data in them") into practice.
6. **The crash fake wraps the real repository**: `get` delegates, and `save` stages and then
   raises. The plan's snippet had `get` return `None` and `save` raise at once.
   **Justified**: this is the binding note's N5, so the "no record" assertion can actually
   fail.
7. **The malformed-header test sends every case as `bytes`**, not `str | bytes`.
   **Justified**: one parameter type and no branching in the test. The non-ASCII case still
   travels as raw bytes, as the plan requires.
8. **`"klucz-ż"` added** to the `Bank` malformed-key test, next to the binding `""`.
   **Justified**: it pins the ASCII-only rule at the `Bank` level too, not only at the HTTP edge.
9. **Smaller wording and documentation additions**:
   - an extra `IdempotencyRecord` docstring line ("Raises (on construction)");
   - a comment on the `TransactionNotFoundError` row in `DOMAIN_ERROR_CODES`;
   - the `api-errors.md` check-order paragraph naming where the idempotency checks run;
   - `IdempotencyRepository.get` explaining in its docstring why it returns `None`.

   **Justified**: these are clarifications only, with no change in behaviour.

Not a deviation: plan review 2's N1 rewording and N6/N7 were not in the binding note. The code
matches the note (the "Not returned by any endpoint today" wording is in `api-errors.md` anyway).

## Verdict

**ready**

No Must-fix or Should-fix items. All six acceptance criteria are implemented and tested. All
checks pass with 100% coverage, and the gitleaks working-tree scan is clean. The concurrency,
atomicity, expiry, fingerprint, replay and guard-order claims hold under independent mutation
and probe checks. The Nice-to-know items are optional.
