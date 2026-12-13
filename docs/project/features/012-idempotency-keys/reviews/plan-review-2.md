# Plan review

> Reviewer: python-reviewer agent, plan mode, round 2 (focused). Reviewed: `plan.md` revision 2
> against [plan review 1](plan-review-1.md), `request.md`, `CLAUDE.md`, python-guide pages 06 to 09
> and the current code on the branch. Scope: does revision 2 resolve S1 to S5 and the applied N
> items, and do the changes bring in new problems (the record shape and the ledger read on
> replay, `TransactionNotFoundError` and its 404, the crash fake, the keyed-only guards and their
> order, mutations P to U)?
> The risky claims were checked with a throwaway prototype (not committed). It runs revision 2's
> record, ledger `get`, guards, claim, replay and crash fake on top of the real `banking`
> package (the real `InMemoryUnitOfWork`, `Account` and `Bank` helpers), plus FastAPI's header
> handling, in the project's virtual environment. Nothing was installed.

## Summary

Revision 2 resolves all five Should-fix items from round 1, and applies every Nice-to-know item
it lists, correctly. The new design is better than revision 1: the record now holds only IDs, a
digest and a time, and a replay reads the ledger, which really is the one source of truth. The
prototype confirmed every risky claim (table below). No Must-fix items. One new Should-fix: the
three new error codes have no status test, so the `409` for `idempotency_key_in_use` is not
pinned anywhere. The Nice-to-know items are small test-design improvements and an answer to the
Q14 question.

### Round 1 items

| Item | Resolved? | Where in revision 2 |
| --- | --- | --- |
| S1 atomicity test | Yes | `CrashingIdempotencyUnitOfWork`, `test_crash_while_saving_the_record_moves_no_money` (3 operations), mutation P, Reasoning §1 |
| S2 record keeps the `Transaction` | Yes, by the preferred fix | `IdempotencyRecord.transaction_id`, `TransactionRepository.get`, `_replay`, Reasoning §4/§5, CR 15 note, Alternatives row |
| S3 `ensure_ascii=False` | Yes | `request_fingerprint` (default `ensure_ascii`, `.encode("ascii")`), step 2 test, mutation S |
| S4 Q13 order | Yes | Q13 rewritten, `_KeyedRequest \| None`, `_require_title`, check order list, docstring wording, mutations Q and R |
| S5 non-ASCII header | Yes | Test plan row 1 (`str \| bytes`, bytes param), Risks |
| N1 to N10 | All applied as described | Risks, Q2, Q3, Q4, `_BALANCE_OPERATIONS`, Reasoning §2/§6, test plan |

### What the prototype confirmed

| Claim in revision 2 | Result |
| --- | --- |
| Crash fake: save fails after the money writes are staged | Deposit, withdraw and transfer each raise `SimulatedCrashError`; balance unchanged, no new ledger entry |
| Mutation P (`_remember` in its own unit of work after the locked block) | Deposit: balance 105 and one new entry; withdraw: 95 and one new entry. The test catches it |
| Replay through `TransactionRepository.get` | Returns the very same ledger object; for a transfer, the `TRANSFER_OUT` |
| Stripped title (`" Rent"` then `"Rent"`) | Replays; mutation T gives `IdempotencyKeyReusedError` |
| Mutation U (wrong ID) | `TransactionNotFoundError` |
| `transfer(x, x, "10", idempotency_key=k)` | Still `SameAccountTransferError` |
| Keyed deposit, non-`Money`, unknown account | `TypeError: Account operations take Money, not str` |
| Unkeyed deposit, non-`Money`, unknown account | `AccountNotFoundError` (CR 05 order kept); mutation R turns it into `TypeError` |
| Keyed transfer with a `bytes` / `int` title | `TypeError: Transfer title must be a str or None, not bytes` (and `int`) |
| Mutation Q (no `_require_title`) | `bytes`: json's `TypeError: Object of type bytes is not JSON serializable`; `int`: `AttributeError: 'int' object has no attribute 'strip'` |
| `""` and `5` as keys | `ValueError` and `TypeError` (the `is not None` gate treats `""` as a malformed key, not as "no key") |
| Whitespace-only title, keyed | `InvalidTransferTitleError`, and no record is stored |
| Lone surrogate title, keyed | Fingerprinted and stored without error; mutation S raises `UnicodeEncodeError` (also for plain non-ASCII text) |
| Mutation G (records keyed by key only) | The customer's request with the admin's key is replayed, and no money moves: `test_same_key_from_two_users_performs_both_operations` catches it |
| `transaction.timestamp + IDEMPOTENCY_KEY_TTL` | Keeps `tzinfo is UTC`, so `IdempotencyRecord.__post_init__` accepts it |
| `Header(alias="Idempotency-Key", pattern=..., max_length=255)` in a PEP 695 alias | Missing: `422`, `loc == ["header", "Idempotency-Key"]`, `type == "missing"`. `""`, `"a b"` and `"klucz-ż".encode()`: `string_pattern_mismatch`. 256 characters: `string_too_long`. 255 characters: accepted. A lower-case header name still matches. OpenAPI: name `Idempotency-Key`, `required: true` |
| The plan's typed snippets under `mypy --strict`: the record, `_KeyedRequest`, `_claim`, `_BALANCE_OPERATIONS: Final[Mapping[TransactionType, _BalanceOperation]]` with `Account.deposit` / `Account.withdraw`, and `CrashingIdempotencyUnitOfWork` overriding the `idempotency` property with `@property @override` | No issues |
| `ErrorCode` in OpenAPI | Published as the `ErrorCode` enum in `components.schemas`, so every new code is part of the public contract |

## Must fix

None.

## Should fix

### S1. The three new error codes get no status test, so the `409` is pinned nowhere

- **Where:** Changes by file, `tests/api/test_api_errors.py` row (line 572: "Nothing new to
  write: the table tests pick the new codes up").
- **What is wrong:** the "table tests" that pick up new codes automatically only check that a
  mapping *exists* (`test_every_banking_error_has_an_error_code`,
  `test_every_error_code_has_exactly_one_status_source`, `test_every_error_code_is_documented`).
  The test that checks the *status and code* of each domain error,
  `test_domain_error_maps_to_problem_response`, has a hand-written parameter list. Every earlier
  CR added its rows there (for example `UsernameTakenError`, 409, in CR 11). Without new rows:
  - `idempotency_key_in_use` is never asserted as `409`. The only HTTP test that can see it,
    `test_concurrent_requests_with_one_key_deposit_once`, accepts `{201, 409}` and needs at
    least one 201, so mapping the code to `422` (or anything else) would pass every test.
  - `transaction_not_found` is never asserted as `404`.
  - `idempotency_key_reused` is covered by `test_same_key_with_different_body_returns_422_...`,
    but only indirectly.
- **Standard:** 07 §8 (test what matters), CLAUDE.md "every acceptance criterion needs a test";
  the 409 is the plan's own Q2 contract.
- **Fix:** add three rows in step 1 (where the codes are added), and correct the Changes-by-file
  row:

  ```python
  (IdempotencyKeyReusedError(), 422, "idempotency_key_reused"),
  (IdempotencyKeyInUseError(), 409, "idempotency_key_in_use"),
  (TransactionNotFoundError(SOME_ID), 404, "transaction_not_found"),
  ```

  | `tests/api/test_api_errors.py` | Three rows in `test_domain_error_maps_to_problem_response`; the existence tests pick the codes up by themselves. |

  Optionally add a mutation row: "`IDEMPOTENCY_KEY_IN_USE` mapped to `UNPROCESSABLE_ENTITY`"
  must fail `test_domain_error_maps_to_problem_response[...in_use...]`.
- **Why:** a status code is a contract that clients branch on, and the table test is this
  project's single place that pins it. A deterministic HTTP 409 test would need a gated unit of
  work behind the API, which is more machinery than one parameter row.

## Nice to know

- **N1. Q14: is a new error code justified for a path no request can reach?** Yes, on balance,
  but for a different reason than the plan gives first.
  - *The exception is justified.* `TransactionRepository.get` needs a documented failure for an
    unknown ID, and every other repository `get` raises a `*NotFoundError`. Returning `None`
    would turn a broken invariant into a silent `None` (the plan's Alternatives row says this
    well).
  - *The code follows from an existing rule, not from a future endpoint.* Every `BankingError`
    must have a code (`test_every_banking_error_has_an_error_code`). The table could map it to an
    existing code, as `UserNotFoundError` maps to `not_authenticated`, but no existing code
    fits. `internal_error` would be the honest status for a broken invariant, but the
    `BankingError` handler returns a response and does **not** re-raise, so the traceback would
    never be logged. That is worse than a 404. There is precedent for an unreachable 404, too:
    `uow.clients.get(account.client_id)` inside the locked block can't fail either, and it maps
    to `client_not_found`.
  - *Costs to state honestly in Q14:* the code is published in the OpenAPI `ErrorCode` enum (the
    prototype confirmed it), so clients see a code that no endpoint returns. And if it ever did
    happen on a money `POST`, a 4xx would tell the client "your request failed" when the money
    had in fact moved. It can't happen, because the record and its transaction are committed
    together, and the S1 crash test of round 1 now pins that.
  - *Suggested wording:* make "every `BankingError` has a code" the first reason in Q14, and the
    possible `GET /transactions/{id}` the second (no CR asks for it). In `api-errors.md`, say
    "Not returned by any endpoint today".

- **N2. Mutation Q only fails if the test matches the message.** Without the guard, a `bytes`
  title still raises a `TypeError`, only json's one. A bare `pytest.raises(TypeError)` passes
  under mutation Q. The test name says "naming the title", so write the match explicitly:

  ```python
  with pytest.raises(TypeError, match="title must be a str or None, not bytes"):
  ```

  A good habit for every "same exception type, different cause" test: match the part of the
  message that only the intended check produces.

- **N3. One more mutation worth a row: the transfer remembers the wrong entry.** If `transfer`
  calls `_remember(uow, request, incoming)` instead of `outgoing`, a replay returns the
  receiver's `TRANSFER_IN`. That is a different body, and it **leaks the receiver's balance and
  client name** to the sender. `transfer()`'s docstring says it deliberately never returns that
  entry. The prototype confirmed the replay returns the `TRANSFER_IN`. The planned tests catch it
  (`test_transfer_retry_...` compares by `id`, and the API replay test compares `json()`), so
  this is only a missing table row:

  | V | `transfer` remembers `incoming` instead of `outgoing` | `test_transfer_retry_with_same_key_returns_original_without_moving_money`, `test_retry_with_same_key_and_body_returns_the_original_response[transfer]` |

- **N4. Mutation P names only `_change_balance`.** The crash test is parametrized over the three
  operations, so a transfer whose `_remember` runs in its own unit of work is caught too. Say
  "repeat for `transfer`", as mutation L does for the routes.

- **N5. The crash test's "no record" assertion can't fail.** `CrashingIdempotencyRecords.save`
  raises before storing anything, so no record exists, with or without the bug (the prototype
  found 0 records both normally and under mutation P). The meaningful checks are the balance and
  the ledger. Either drop that assertion, or make it meaningful by following
  `CrashingAccountUpdates`: delegate to the real repository, stage the record, then raise. That
  pins "the record was staged and then discarded with the money":

  ```python
  class CrashingIdempotencyRecords:
      """An IdempotencyRepository that stages the record, then fails (reads work normally)."""

      def __init__(self, inner: IdempotencyRepository) -> None:
          self._inner: Final = inner

      async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
          return await self._inner.get(user_id, key)

      async def save(self, record: IdempotencyRecord) -> None:
          await self._inner.save(record)
          raise SimulatedCrashError
  ```

  with `return CrashingIdempotencyRecords(super().idempotency)` in the unit of work.

- **N6. Two copies of one message.** `_require_title` repeats `account._validated_title`'s
  message, "Transfer title must be a str or None, not ...". They can drift apart. Add a
  one-line comment at the guard pointing to the domain rule, and let N2's `match=` pin the text.
  Importing `_validated_title` across modules would break the leading-underscore convention, so
  the copy is the smaller cost.

- **N7. Is the key the client's data or not?** `IdempotencyKeyReusedError` leaves the key out of
  its message "because it is the client's data", but the record's generated `__repr__` prints
  it, and reprs end up in logs (see `InMemoryStorage.__repr__`'s comment). Both choices are
  defensible, but for different reasons. Keeping the key out of the *response* avoids echoing
  arbitrary client input. Showing it in a *repr* helps debugging, and the API docs tell clients
  not to put personal data in keys. Reword the exception comment to that reason ("not echoed
  back: it is client input"), or use `field(repr=False)` on `key` if you prefer one rule.

- **N8. Pin the `is not None` gate with `""`.** The plan correctly writes
  `if idempotency_key is not None:`. With `if idempotency_key:`, a Python caller passing `""`
  would silently get an unkeyed, non-idempotent call. (Over HTTP it can't happen, because the
  header pattern rejects `""`.) Include `""` in
  `test_keyed_operation_with_malformed_idempotency_key_raises_value_error`. Java habit check:
  Python's truthiness treats `""`, `0` and `[]` as false, so "was it given?" is spelled
  `is not None`.

- **N9. No secrets or private information** appear in `plan.md` revision 2. The external links
  are public specifications and documentation.

## Plan deviations

Not applicable (plan mode).

## Verdict

**approved with changes**: add the three status rows of S1 (and correct the Changes-by-file
row). This needs no further review round. N2 to N5 are cheap and worth folding in at the same
time. Then the owner approves, explicitly accepting the flagged Q1, Q2 and Q3 and the reading of
AC 3 recorded in Q3.
