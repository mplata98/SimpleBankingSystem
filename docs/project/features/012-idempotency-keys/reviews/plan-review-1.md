# Plan review

> Reviewer: python-reviewer agent, plan mode. Reviewed: `request.md` and `plan.md` revision 1,
> against `CLAUDE.md`, `docs/project/architecture.md`, python-guide pages 06 to 09, the current
> code on the branch (stacked on CRs 01 to 11), and the later CRs 13 to 15 in `docs/project/inbox/`.
> The risky claims were checked with a throwaway prototype (not committed) that runs the plan's
> claim, replay and fingerprint code on top of the real `banking` package, FastAPI 0.168.0,
> Pydantic 2.14.4 and httpx 0.29.0 from the project's virtual environment.

## Summary

The plan is strong. Putting the check in `Bank` and staging the record in the same unit of
work as the money is the right call, and the plan explains it well (Reasoning §1). The claim
set is a correct, deadlock-free try-lock. Every acceptance criterion maps to tests, and the
mutation table is unusually thorough. No Must-fix items. Five Should-fix items: one missing
test for the headline atomicity property, one design inconsistency about what the record keeps
(it matters for CR 15), one encoding bug in the fingerprint, one gap in the Q13 ordering change,
and one test case that can't be sent the way it's written.

### What the prototype confirmed

| Claim in the plan | Result |
| --- | --- |
| Same key, same account, 10 racing requests (`YieldingUnitOfWork`-style pauses) | 1 money movement; the others get `IdempotencyKeyInUseError` |
| Same key, **different accounts**, racing | 1 movement, the loser gets in-use; once the first has finished, the same pair gets `IdempotencyKeyReusedError` |
| Mutation A (claim never raises), different accounts | 2 movements: the test catches it |
| Mutation B (claim released before the commit), different accounts | 2 movements: the test catches it |
| Cancelled while waiting for the account lock | The claim is released by the `finally`, nothing is stored, and a retry succeeds |
| Deadlock freedom: 40 opposite-direction transfers with shared keys, plus withdrawals, under `asyncio.timeout(2)` | Finishes; exactly one transfer per key |
| Expiry: 1 µs before 24 h replays; exactly at 24 h runs again; then replays the *new* transaction; an expired key may be used for a different operation | All as planned |
| `type IdempotencyKeyHeader = Annotated[str, Header(...)]` (PEP 695 alias) | Works: missing gives `422`, `loc == ["header", "idempotency-key"]`, `type == "missing"`; OpenAPI shows `required: true` with the pattern and `maxLength` |
| Missing key and bad body reported together | Yes, one `422` lists both |
| Anonymous request without a key | `401` (dependencies run first) |
| Unanchored pattern | Accepts `"a b"`: anchoring is required, and mutation N catches it |
| 256-character key | Only `string_too_long` is reported (max_length is checked before the pattern), as the plan's comment says |
| `f"{amount:.2f}"` | Exact for `10.5`, `1E+1`, `0.1E+1`, `1.00E+2` and `999999999999999.99` |
| `json.dumps` of a `TransactionType` (StrEnum) | `["DEPOSIT"]`: the value, as intended |
| The plan's `idempotency.py` and `_claim` code under `mypy --strict` (Python 3.12 target) | No issues |

## Must fix

None.

## Should fix

### S1. The headline property, "record and money are committed together", has no test

- **Where:** Test plan (lines 568 to 577), Mutation checks (lines 591 to 611), Reasoning §1.
- **What is wrong:** Reasoning §1 is the main argument for the whole design (the record is
  staged in the same unit of work as the balance and the ledger entry, so both are stored or
  neither is). No test pins it. `test_failed_operation_is_not_remembered` covers a *domain*
  failure, which raises before anything is staged, so it would pass even if `_remember` used
  its own unit of work after the commit. Mutation J only checks that `_remember` is called at
  all.
- **Standard:** 07 §8 (test what matters), CLAUDE.md "every acceptance criterion needs a test";
  the earlier CRs pin all-or-nothing with the `Crashing*UnitOfWork` fakes in `tests/test_bank.py`.
- **Fix:** add a fake in the existing style and two tests, plus a mutation row:

  ```python
  class CrashingIdempotencyUnitOfWork(InMemoryUnitOfWork):
      """Raises when Bank saves the idempotency record: after the money writes were staged."""
      ...

  async def test_crash_while_saving_the_record_moves_no_money(...) -> None:
      # balance unchanged, no new ledger entry, no record
  ```

  | P | `_remember` runs in its own `async with self._new_uow()` after the locked block | `test_crash_while_saving_the_record_moves_no_money` |

- **Why:** the fake makes the staged money writes exist *before* the failure, which is the
  case that atomicity is about. Without it, the property the plan is built on rests on reading
  the code.

### S2. The record keeps the whole `Transaction`, which contradicts Reasoning §4 and gets in CR 15's way

- **Where:** `IdempotencyRecord` (lines 114 to 150), Reasoning §4 (lines 689 to 693) and §5
  (lines 695 to 700), Q8 (records are never deleted), Notes for later CRs.
- **What is wrong:** §4 rejects storing the transfer title in the record because it is free
  text that may hold personal data and "shouldn't be copied into a second store". But the
  record holds the full `Transaction`, which contains that same `title` and also `client_name`.
  In memory it is the same object as the ledger entry, but as a *store* it is a second copy,
  and any later persistent store would have to serialise it. That matters for CR 15 (hard
  close): if its architect decides to anonymise historic `client_name` snapshots by replacing
  ledger entries, the idempotency store still points at the old, named objects. Because Q8
  never deletes records, it would keep them **forever**, not only for 24 hours. A replay would
  also show the old name.
- **Standard:** the plan's own §4 and §5 ("one source of truth"); requirements and CR 15 (personal
  data must be removable).
- **Fix (preferred):** store the reference, not the value, and read the ledger on replay:

  ```python
  @dataclass(frozen=True, slots=True, kw_only=True, repr=False)
  class IdempotencyRecord:
      user_id: UUID
      key: str
      fingerprint: str
      transaction_id: UUID
      expires_at: datetime  # the transaction's timestamp + IDEMPOTENCY_KEY_TTL, set by Bank
  ```

  `_replay` then returns `await uow.transactions.get(record.transaction_id)`, which means one
  new `TransactionRepository.get(transaction_id)` method (a few lines with tests, like
  `AccountRepository.get`). The record holds no personal data, `__repr__` gets simpler, and the
  ledger really is the single source of truth.
  **Fix (minimum):** keep the design, but correct §4 (the record does hold the title and the
  name, by reference) and add a CR 15 bullet under "Notes for later CRs": "anonymising must also
  scrub or drop idempotency records of the client's accounts, because they are never deleted."
- **Why:** a plan's reasoning is part of the committed study record, so it shouldn't argue one
  thing and do another. Storing IDs instead of copies is the usual relational habit (a foreign
  key), and here it also keeps personal data in one place.

### S3. `ensure_ascii=False` makes `request_fingerprint` crash on strings that do reach `Bank`

- **Where:** `request_fingerprint` (lines 104 to 111).
- **What is wrong:** `json.dumps(..., ensure_ascii=False)` followed by `.encode()` (strict
  UTF-8) raises `UnicodeEncodeError` for a `str` that contains a lone surrogate such as
  `"\ud800"`. Such strings get through: the prototype sent `{"title": "\ud800"}` in a JSON body
  and Pydantic parsed it into `TransferCreate.title`. So a keyed transfer with that title would
  fail with a 500 from inside the fingerprint, which is a pure function that should accept any
  `str` its signature allows.
- **Standard:** 06 (clear failures through custom exceptions, never accidental ones); the
  fingerprint is meant to be a total function over its inputs.
- **Fix:** keep the default, which escapes every non-ASCII character. It is still an
  unambiguous (injective) encoding, so §4's collision argument is unchanged:

  ```python
  payload = json.dumps([operation, *arguments], separators=(",", ":"))  # ensure_ascii=True
  return hashlib.sha256(payload.encode("ascii")).hexdigest()
  ```

  Add `"\ud800"` to the fingerprint tests.
- **Why:** with `ensure_ascii=True` the JSON text is pure ASCII, so encoding can't fail. The
  digest only has to be deterministic, not readable.
- **Related, pre-existing, out of scope (please record a follow-up):** on the current branch a
  transfer with the title `"\ud800"` **moves the money and then fails** while serialising the
  response (`PydanticSerializationError`, a 500 in production). The prototype confirmed one
  `TRANSFER_OUT` stored. With this CR and S3's fix, a retry with the same key would replay and
  fail the same way, without moving money again. The real fix is to reject lone surrogates at
  the schema edge (titles and client names), which is a separate CR.

### S4. Q13 is incomplete: the title is read before `Account` too, and the transfer order changes as well

- **Where:** Q13 (line 53), `Bank` check order (lines 369 to 378), Risks (lines 755 to 757),
  the `deposit` docstring.
- **What is wrong:**
  1. The transfer fingerprint passes `title` to `json.dumps` before the domain checks it. A
     `bytes` or other non-JSON title now raises json's
     `TypeError: Object of type bytes is not JSON serializable` before the 404 check, instead
     of the domain's `"Transfer title must be a str or None, not bytes"`. An `int` title
     happens to pass, and the domain catches it later.
  2. The `_require_money` guard runs before the same-account check, so `transfer(x, x, "10")`
     changes from `SameAccountTransferError` to `TypeError`. Q13 only mentions the unknown
     account case.
  3. The `deposit` docstring says "The account is looked up before the money is checked". That
     is now only true of the money *rules*.
  4. The fingerprint is computed even when `idempotency_key is None`, so unkeyed calls, such as
     every existing `Bank` test, change order for no benefit.
- **Standard:** 06 §7 (clear exceptions), CR 05's check-order rule, which the plan narrows.
- **Fix:** compute the fingerprint only for keyed calls, and guard the title in the transfer
  path:

  ```python
  fingerprint = (
      None if idempotency_key is None
      else request_fingerprint(kind, str(account_id), *_money_parts(money))
  )
  ```

  (`_replay` and `_remember` already return early on `None`.) In `transfer`, call
  `_require_optional_str(title, "title")` next to the other guards, or let the domain's
  `_validated_title` rule be reused. Update Q13 to list all three order changes and to reword
  the docstring ("the account is looked up before the money's rules are checked").
- **Why:** a guard that names the argument gives a useful message, while json's message
  points at serialisation, which the caller never asked for. Limiting the change to keyed
  calls keeps CR 05's documented order intact wherever idempotency isn't used.

### S5. The `"klucz-ż"` malformed-key case can't be sent as a `str` header

- **Where:** Test plan, first row (line 572),
  `test_money_route_with_malformed_idempotency_key_returns_422_validation_error`.
- **What is wrong:** httpx encodes `str` header values as ASCII and raises
  `UnicodeEncodeError` in the *client*, so the test errors before any request is sent. This
  was confirmed in the prototype.
- **Fix:** send that case as bytes. The server decodes header bytes as Latin-1 (here as
  `"klucz-Å¼"`), and the pattern rejects it with a `422`:

  ```python
  pytest.param("klucz-ż".encode(), id="non-ascii"),  # httpx sends str headers as ASCII only
  ```

  Type the parameter as `str | bytes`.
- **Why:** HTTP header values are bytes on the wire. Starlette decodes them as Latin-1, so the
  non-ASCII case really means "bytes above 0x7E", and the test should say so.

## Nice to know

- **N1. The Header-in-type-alias risk is retired.** FastAPI 0.168.0 unwraps PEP 695 aliases
  for `Header` exactly as it does for `Depends` (`BankDep`). The fallback in Risks (lines 737 to
  740) can say "verified during plan review", while the step 8 test still pins it. Two more
  facts from the prototype: when the header is sent twice, FastAPI uses the **first** value,
  and `ASGITransport` does not strip surrounding spaces (real servers such as uvicorn/h11 do).
  So `"  ab  "` is a `422` in tests but would reach the app as `"ab"` in production. Neither
  matters for correctness.

- **N2. `IDEMPOTENCY_KEY_HEADER` is declared but never used** (line 409). Either use it as
  `Header(alias=IDEMPOTENCY_KEY_HEADER, ...)` or keep it for tests only. With the alias, `/docs`
  shows the header as `Idempotency-Key` instead of `idempotency-key` (lookup stays
  case-insensitive, as verified), but the error `loc` becomes `["header", "Idempotency-Key"]`,
  and the planned assertion must follow.

- **N3. Canonicalisation is applied to the amount but not to the title.** Q4 treats `"10.5"` and
  `"10.50"` as the same request because they mean the same thing. But `_validated_title`
  strips the title, so `" Rent"` and `"Rent"` produce identical transfers and still get
  `422 idempotency_key_reused`. The plan chooses this on purpose (line 44), and a real retry
  resends the same bytes, so this is harmless. The rule would read more consistently as
  "compared as the domain stores it": `title.strip()` when the title is a `str`. Either way,
  state the reason in Q4.

- **N4. Two parameters that must agree.** `_change_balance(operation, kind, ...)` takes
  `Account.deposit` and `TransactionType.DEPOSIT` separately, and the transfer uses the literal
  `"TRANSFER"`, which is not a `TransactionType`. A small private mapping
  (`_OPERATIONS = {DEPOSIT: Account.deposit, WITHDRAWAL: Account.withdraw}`) would make `kind`
  the only argument, and `TransactionType.TRANSFER_OUT` would keep every operation name from
  one enum. Java habit check: in Python a dict of functions often replaces a strategy class.

- **N5. A naive clock with a stored record raises a different error.** `is_expired` compares
  the clock's value with an aware `expires_at`. A clock that returns a naive datetime therefore
  raises `TypeError: can't compare offset-naive and offset-aware datetimes` (confirmed), not
  the documented `ValueError` from `Transaction`. This only happens for keyed calls whose key
  has a record. You can accept it and say so in `Raises`, or check the clock's value in
  `_replay`.

- **N6. Q3 reinterprets acceptance criterion 3.** The AC says a retry "returns the original
  response (status and body)". Under Q3, an original `4xx` from `Bank` is *not* replayed: the
  retry runs again and may now succeed. The plan flags this with ⚑ and argues it well (the
  failed unit of work stores nothing, and Stripe v2 behaves the same way). The owner should
  accept it explicitly when approving, and the scribe should record that the AC is read as
  "the original *successful* response".

- **N7. Precedence of the two new errors.** While a request with key `k` is in flight, a second
  request with `k` and a *different* body gets `409 idempotency_key_in_use`, not `422 reused`,
  because the claim comes before the record lookup. That is correct (nothing is known yet),
  but `api-errors.md` should say "409 wins while the first request runs; retry to get the
  definitive answer".

- **N8. Why the claim set is a complete try-lock (teaching point).** asyncio switches tasks
  only at an `await`. `if claim in s: raise` followed by `s.add(claim)` contains no `await`, so
  it is atomic in the same way that `ConcurrentHashMap.newKeySet().add()` is atomic in Java.
  Releasing the claim in a `finally` inside a `@contextmanager` generator also runs on
  `CancelledError`, because `contextlib` throws the exception into the generator at its
  `yield`, as the prototype's cancellation case shows. Because the claim never waits, it can't
  be an edge in a wait-for graph, so it can't cause a deadlock. Add this to guide 08 §5 as the
  plan proposes.

- **N9. Make the different-accounts race test exact.** Under `racing_bank` the interleaving is
  deterministic: the loser always gets `IdempotencyKeyInUseError`. In `tests/test_bank.py`,
  assert exactly that, rather than "in-use or reused". Keep the tolerant
  `{201, 409}` assertion only for the API test, where the HTTP stack adds scheduling you don't
  control.

- **N10. Expiry uses wall-clock time.** Because the TTL is measured from the transaction's
  timestamp on the injected clock, a backwards clock step (NTP) makes a record live a little
  longer, and a forwards step makes it expire early. Both are harmless for a 24-hour window,
  and the injectable clock is what makes the boundary testable at all. A monotonic clock
  would be wrong here, because the deadline has to be comparable with the ledger's timestamps.

- **N11. CR 13 and CR 14 fit.** The audit entry for admin actions is one more staged write in
  the same unit of work (the same pattern as the record). CR 14 closing an account doesn't
  affect replays: the access check ignores the status (Q12), and closing a client disables
  its login, so the customer can't send retries anyway. Nothing in the plan blocks either CR.

- **N12. No secrets or private information** appear in `request.md` or `plan.md`. The external
  links are public specifications and documentation.

## Plan deviations

Not applicable (plan mode).

## Verdict

**approved with changes**: address S1 to S5 (S2 can be resolved either way, as long as the
reasoning and the CR 15 note match the chosen design), then the owner approves, explicitly
accepting the flagged Q1, Q2 and Q3 and the reading of AC 3 in N6.
