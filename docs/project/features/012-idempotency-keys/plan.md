# Plan for CR-012: Idempotency keys

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

A client whose deposit, withdrawal or transfer timed out doesn't know if the money moved. With
this CR it can send the request again with the same `Idempotency-Key` header. At most one money
movement happens per key:

- The three money `POST`s (`/accounts/{id}/deposits`, `/accounts/{id}/withdrawals`, `/transfers`)
  **require** the header. Without it the request fails with `422 validation_error`.
- A key belongs to the **logged-in user** who sent it. The same key from two users is two
  different keys. A key is remembered for **24 hours** from the operation, measured with the
  `Bank`'s injectable clock.
- A retry with the same key and the same request gets the **original response** (status `201`
  and the same body), and no money moves again.
- The same key with a **different** request gets `422 idempotency_key_reused`.
- Two **concurrent** requests with the same key move money at most once.
- The records live in an in-memory store behind an async `Protocol`, like the other
  repositories.

Out of scope: idempotency on other endpoints, a persistent store (CR 16 was dropped on
2026-12-13, so nothing here is planned for SQLite), and purging expired records (see Q8).

The CR leaves several points to the architect: where the check runs, what happens to a
concurrent duplicate, what "the same request" means, and which outcomes are remembered. The
earlier plans also left a question open: CR 06 to CR 10 asked "a per-key lock in the idempotency
layer, or the key passed into `Bank`?", and CR 11 said to store keys under `(user.id, key)`. The
answers are below. Q1, Q2 and Q3 **change the agreed design** and are flagged. They have been
reported to the owner, and the defaults stand until the owner replies.

## Open questions

Each question has a default that this plan uses. Plans run on autopilot, so the defaults stand
unless the owner says otherwise. **⚑** marks a decision that changes the agreed design or the
CR's wording.

| # | Question | Default used in this plan |
| --- | --- | --- |
| Q1 ⚑ | Where does the check run? The CR says "dependency/middleware for the three endpoints". | **In `Bank`**, with an `IdempotencyRepository` reached through the unit of work. The record is staged in the **same unit of work** as the money movement, so both are stored or neither is (pinned by `test_crash_while_saving_the_record_moves_no_money`). `api/idempotency.py` only declares the required, validated header. See Reasoning §1. *Awaiting the owner's reply.* |
| Q2 ⚑ | A second request arrives while the first one with the same key is still running. Should it wait, or be rejected? | **Rejected with `409 idempotency_key_in_use`**, which is new and not in the CR. This follows the IETF draft (409 Conflict) and Stripe. `Bank` claims the key in a set of keys in flight, so nothing waits and nothing can deadlock. While the first request runs, the 409 wins even over a different body: nothing is known yet. Once the first request finishes, a retry gets the definitive answer (replay or `reused`). *Awaiting the owner's reply.* |
| Q3 ⚑ | Which outcomes are remembered? | **Only successes (`201`).** A failed operation stores nothing: its unit of work is discarded, and the record goes with it. A retry after an error runs again, which is safe because the failure changed nothing. Stripe API v1 and the IETF draft replay stored errors instead; see Reasoning §3. Requests rejected before `Bank` runs (401, 403, `validation_error`, `invalid_amount` from parsing) are never remembered, as at Stripe. **Acceptance criterion 3 is therefore read as "returns the original *successful* response (status and body)".** An original `4xx` from `Bank` isn't replayed, so a retry may now succeed. The scribe records this reading. *Awaiting the owner's reply.* |
| Q4 | What counts as "the same request body"? | **The same operation with the same arguments, compared as the domain stores them.** The fingerprint is a SHA-256 of the operation name, the account ID(s), the amount *value*, the currency and (for transfers) the **stripped** title. `"10.5"` and `"10.50"` are the same request, because `Money` treats them as equal. `" Rent"` and `"Rent"` are the same request, because the domain stores both as `"Rent"`. JSON key order and whitespace don't matter, because `Bank` never sees the body. Reason: one rule ("what would be stored"), applied to every field. |
| Q5 | Missing header: `400` (IETF draft) or `422` (the CR)? | **`422 validation_error`**, as the CR says. All our request validation errors are 422 (CR 09), and the problem's `errors` list names `["header", "Idempotency-Key"]`. |
| Q6 | Key format? | An opaque string of **1 to 255 visible ASCII characters** (`!` to `~`, no spaces). 255 is Stripe's limit. A UUID is recommended. The value is not parsed as an RFC 8941 structured-field string, so quotes count as part of the key. Anything else is `422 validation_error`. |
| Q7 | Is a key shared across the three endpoints? | **Yes, one key space per user.** Using a deposit's key for a withdrawal is a different request, so it gets `422 idempotency_key_reused`. The operation name is part of the fingerprint. |
| Q8 | How does expiry work? | A record stores `expires_at` = **the original transaction's timestamp + 24 hours**. At exactly that moment it has expired (`now >= expires_at`). Expiry is **lazy**: `Bank` ignores an expired record and overwrites it when the key is used again. Records are never deleted, because the `ChainMap` staging can't delete committed entries (CR 04's note). Memory grows by one small record (IDs, a digest and a datetime) per keyed operation, which is the same order as the ledger. Purging is a follow-up. |
| Q9 | Should a replay be marked, for example with Stripe's `Idempotent-Replayed: true` header? | **No.** A replay is byte-for-byte the original response, which is what the CR asks. Marking it would change `Bank`'s return type. |
| Q10 | Is the key required in `Bank` too? | **No. It is an optional keyword argument, `idempotency_key: str \| None = None`**, where `None` means the call isn't idempotent. Retries happen at the HTTP edge, where the header is required. Python callers and the roughly 60 existing `Bank` tests keep working, with exactly the old check order. A per-route replay test catches a route that forgets to pass the key. |
| Q11 | Should the 409 carry `Retry-After`? | **No.** Operations finish in milliseconds, so the client's normal retry backoff is enough. Adding it later is one line in `PROBLEM_HEADERS`. |
| Q12 | What does a replay return if the account changed since the original request (balance spent, or closed by CR 14)? | **The original result**, read back from the ledger by ID. A replay reports what happened then and doesn't run the operation again. Access is still checked before the replay, because "not yours" is "not found". An account's owner never changes, so the answer is the same as for the original request. |
| Q13 | Keyed calls read `money` and `title` before `Account` does, to build the fingerprint. What changes in the check order? | **Only keyed calls change. Unkeyed calls keep CR 05's order exactly**, because the fingerprint (and its guards) are computed only when a key is given. For keyed calls, `Bank` runs three guards after the ID, actor and (for transfers) same-account checks, and before the existence and access check: `_require_idempotency_key` (`TypeError` / `ValueError`), `_require_money` (`TypeError`), and for transfers `_require_title` (`TypeError`, with the domain's own message "Transfer title must be a str or None, not bytes"). The three order changes, all for programming errors only: (1) a non-`Money` argument raises `TypeError` before an unknown or foreign account's `AccountNotFoundError`; (2) a non-`str` title does the same; (3) a malformed key does the same. The same-account check still comes first, so `transfer(x, x, "10", idempotency_key=k)` is still `SameAccountTransferError`. The money and title *rules* (positive, decimals, currency, length) are still checked by `Account`, after the lookup. The `deposit` / `withdraw` / `transfer` docstrings say "the account is looked up before the money's rules are checked". |
| Q14 | A replay reads the transaction back by ID. What does `TransactionRepository.get` raise for an unknown ID? | **A new `TransactionNotFoundError`**, like `AccountNotFoundError` for accounts. It maps to `404 transaction_not_found`, so `test_every_banking_error_has_an_error_code` stays true. No HTTP request can trigger it today: a record and its transaction are committed together, and the ledger is append-only. It is there for consistency with the other repositories, and for a future `GET /transactions/{id}`. |

## Design

### Where it fits

```
HTTP ─▶ route (api/): header validated by FastAPI (IdempotencyKeyHeader), body parsed (Money.parse)
          └─await─▶ Bank.deposit / withdraw / transfer(..., idempotency_key=key)
                      guards ─▶ (keyed: key/money/title guards, fingerprint)
                      ─▶ existence/access check (own read-only UoW) ─▶ claim (user, key)
                      └─▶ account lock(s) ─▶ UoW: replay? reused? ─▶ domain ─▶ stage writes + record ─▶ commit
```

- **Domain (sync), new `banking/idempotency.py`:** `IdempotencyRecord`, `request_fingerprint()`,
  `IDEMPOTENCY_KEY_PATTERN`, `MAX_IDEMPOTENCY_KEY_LENGTH`, `IDEMPOTENCY_KEY_TTL`. It holds only
  data and pure functions, with nothing to wait for.
- **Storage (async):** a new `IdempotencyRepository` Protocol in `repositories.py`, reached as
  `uow.idempotency`, and a new `TransactionRepository.get(transaction_id)`. The in-memory version
  lives in `in_memory/idempotency_repository.py`, and `InMemoryStorage` gets one more dict.
- **Service (async), `Bank`:** the three money methods take
  `idempotency_key: str | None = None`. `Bank` holds a set of keys in flight next to its account
  locks.
- **API:** `api/idempotency.py` declares the header type. The three routes require it and pass
  it on. `errors.py` maps three new exceptions. Routes still make exactly one `Bank` call.

The layering in `architecture.md` doesn't change. What changes is the CR's suggested placement
in a dependency or middleware (Q1).

### Domain: `src/banking/idempotency.py`

```python
"""Idempotency: what Bank remembers about a keyed request, and how requests are compared."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

MAX_IDEMPOTENCY_KEY_LENGTH: Final = 255  # Stripe's limit
IDEMPOTENCY_KEY_PATTERN: Final = re.compile(rf"[!-~]{{1,{MAX_IDEMPOTENCY_KEY_LENGTH}}}")
"""A key: 1 to 255 visible ASCII characters (no spaces). Use with fullmatch()."""

IDEMPOTENCY_KEY_TTL: Final = timedelta(hours=24)
"""How long a key is remembered, counted from the original transaction's timestamp."""


def request_fingerprint(operation: str, *arguments: str | None) -> str:
    """Return a SHA-256 hex digest that is equal for equal requests and different otherwise.

    The parts are encoded as a JSON array before hashing, so the encoding is unambiguous: with a
    plain "|".join, a title containing "|" could make two different requests collide. json's
    default ensure_ascii=True escapes every non-ASCII character, so the text is pure ASCII and
    encoding it can't fail, not even for a lone surrogate such as "\\ud800".
    """
    payload = json.dumps([operation, *arguments], separators=(",", ":"))
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class IdempotencyRecord:
    """One remembered request: whose key, what was asked, which transaction answered it.

    Holds IDs, a digest and a time, and no personal data: the transaction itself stays in the
    ledger, the one source of truth, and a replay reads it from there.

    Raises:
        ValueError: If key breaks IDEMPOTENCY_KEY_PATTERN, or expires_at is not a UTC datetime.
    """

    user_id: UUID
    key: str
    fingerprint: str
    transaction_id: UUID
    expires_at: datetime  # the transaction's timestamp + IDEMPOTENCY_KEY_TTL, set by Bank

    def __post_init__(self) -> None: ...  # the two ValueError checks above

    def is_expired(self, now: datetime) -> bool:
        """Return True from expires_at on (at exactly 24 hours the key is free again)."""
        return now >= self.expires_at
```

The generated `__repr__` is fine now. The record holds nothing personal, and the key is an
opaque value the client chose for this purpose. There's no `__str__`, because nothing is
user-facing. `expires_at` must have `tzinfo is UTC`, the same rule as `Transaction.timestamp`,
so every comparison is between aware UTC datetimes.

### Exceptions: `src/banking/exceptions.py`

```python
class IdempotencyKeyReusedError(BankingError):
    """An idempotency key was sent again with a different request (422)."""

    def __init__(self) -> None:
        # The key is left out of the message: it is the client's data.
        super().__init__("This idempotency key was already used for a different request")


class IdempotencyKeyInUseError(BankingError):
    """A request with this idempotency key is still being processed (409)."""

    def __init__(self) -> None:
        super().__init__("A request with this idempotency key is still in progress; retry later")


class TransactionNotFoundError(BankingError):
    """No ledger entry with the given ID is stored (404)."""

    def __init__(self, transaction_id: UUID) -> None:
        super().__init__(f"Transaction {transaction_id} not found")
        self.transaction_id = transaction_id
```

All three are re-exported from `banking/__init__.py`. `IdempotencyRecord` isn't: a `Bank`
caller only ever passes a `str`.

### Storage: Protocols and in-memory implementations

```python
# repositories.py
class TransactionRepository(Protocol):
    ...  # append, list_by_account as before

    async def get(self, transaction_id: UUID) -> Transaction:
        """Return the ledger entry (frozen, so not a copy).

        Raises:
            TransactionNotFoundError: If no transaction has this ID.
        """
        ...


class IdempotencyRepository(Protocol):
    """Remembers keyed requests, per user. Records are replaced, never deleted.

    Expiry is Bank's business (it owns the clock): get() returns expired records too.
    """

    async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
        """Return the user's record for key, or None if there is none."""
        ...

    async def save(self, record: IdempotencyRecord) -> None:
        """Stage the record, replacing any record of the same user and key.

        Raises:
            TypeError: If record is not an IdempotencyRecord.
        """
        ...
```

`IdempotencyRepository.get` returns `None` rather than raising, unlike the other `get`s. For
them a missing ID is an error, but here "no record" is the normal case on almost every request.

- `unit_of_work.py`: `UnitOfWork` gains `@property def idempotency(self) -> IdempotencyRepository`.
- `in_memory/transaction_repository.py`: `get` looks the ID up in the `ChainMap` view, so it
  sees staged entries too, and raises `TransactionNotFoundError(...) from None`.
- `in_memory/idempotency_repository.py`: `InMemoryIdempotencyRepository(*, committed, staged)`,
  where both are `dict[tuple[UUID, str], IdempotencyRecord]`. It reads and writes through a
  `ChainMap(staged, committed)`, as the other repositories do, and makes no copies because
  records are frozen. `__repr__` shows counts only.
- `in_memory/unit_of_work.py`: `InMemoryStorage` gets
  `idempotency: dict[tuple[UUID, str], IdempotencyRecord]`, one more line in `apply`, and
  `idempotency=N` in its repr. `InMemoryUnitOfWork` gets the `idempotency` property and builds
  the repository in `__aenter__`.
- **Test fakes:** the `TransactionRepository` Protocol grows, so the existing `CrashingLedger` and
  `CountingLedger` in `tests/test_bank.py` each gain `get` (delegating, or raising), or mypy
  rejects them.

### Service: `Bank`

New public signatures (everything else is unchanged):

```python
async def deposit(
    self, account_id: UUID, money: Money, *, actor: User, idempotency_key: str | None = None
) -> Transaction: ...

async def withdraw(
    self, account_id: UUID, money: Money, *, actor: User, idempotency_key: str | None = None
) -> Transaction: ...

async def transfer(
    self,
    from_account_id: UUID,
    to_account_id: UUID,
    money: Money,
    *,
    actor: User,
    title: str | None = None,
    idempotency_key: str | None = None,
) -> Transaction: ...
```

Each `Raises` section gains these entries: `TypeError` (keyed calls only: the key isn't a `str`,
money isn't `Money`, or the title isn't a `str` / `None`), `ValueError` (the key breaks the
pattern), `IdempotencyKeyInUseError` and `IdempotencyKeyReusedError`. The sentence "the account
is looked up before the money is checked" becomes "the account is looked up before the money's
rules are checked" (Q13).

**One operation table instead of two parameters that must agree (review N4).** Today `deposit`
passes `Account.deposit` to `_change_balance`. With a fingerprint it would also have to pass
`TransactionType.DEPOSIT`, and the two could disagree. Instead, a module-level mapping makes the
`TransactionType` the only argument. That is a Java-habit check: in Python a dict of functions
often replaces a strategy class.

```python
_BALANCE_OPERATIONS: Final[Mapping[TransactionType, _BalanceOperation]] = {
    TransactionType.DEPOSIT: Account.deposit,
    TransactionType.WITHDRAWAL: Account.withdraw,
}
```

`deposit` calls `self._change_balance(TransactionType.DEPOSIT, ...)`. A transfer's fingerprint
uses `TransactionType.TRANSFER_OUT`, so every operation name comes from one enum.

**The keyed request as one value.** A small private frozen dataclass in `bank.py`, next to
`_BalanceOperation`, bundles what the idempotency helpers need. Then mypy narrows a single
`request is None`, instead of a key and a fingerprint that are optional separately:

```python
@dataclass(frozen=True, slots=True)
class _KeyedRequest:
    """Who sent which key for which request (the fingerprint)."""

    user_id: UUID
    key: str
    fingerprint: str
```

New state in `__init__`:

```python
# (user ID, key) of every keyed operation in progress. A claim is checked and added with no
# await in between, so two tasks can't both take it: a set is a complete try-lock here.
# Entries are removed when the operation ends, so the set never holds more than the
# requests running right now.
self._keys_in_flight: Final[set[tuple[UUID, str]]] = set()
```

The private helpers:

```python
@contextmanager  # contextlib: sync, because claiming never waits
def _claim(self, request: _KeyedRequest | None) -> Iterator[None]:
    """Hold the request's (user, key) for the block; IdempotencyKeyInUseError if taken.

    No key: nothing to claim.
    """
    if request is None:
        yield
        return
    claim = (request.user_id, request.key)
    if claim in self._keys_in_flight:
        raise IdempotencyKeyInUseError()
    self._keys_in_flight.add(claim)
    try:
        yield
    finally:  # also on an error or a cancellation: the key is free for the next retry
        self._keys_in_flight.remove(claim)

async def _replay(self, uow: UnitOfWork, request: _KeyedRequest | None) -> Transaction | None:
    """The transaction an earlier request with this key made, or None if it must run now.

    Raises:
        IdempotencyKeyReusedError: If the key's live record is for a different request.
    """
    if request is None:
        return None
    record = await uow.idempotency.get(request.user_id, request.key)
    if record is None or record.is_expired(self._clock()):
        return None  # never used, or forgotten: an expired record is overwritten below
    if record.fingerprint != request.fingerprint:
        raise IdempotencyKeyReusedError()
    return await uow.transactions.get(record.transaction_id)  # the ledger: one source of truth

async def _remember(
    self, uow: UnitOfWork, request: _KeyedRequest | None, transaction: Transaction
) -> None:
    """Stage the record in the operation's unit of work: stored with the money, or not at all."""
    if request is None:
        return
    record = IdempotencyRecord(
        user_id=request.user_id,
        key=request.key,
        fingerprint=request.fingerprint,
        transaction_id=transaction.id,
        expires_at=transaction.timestamp + IDEMPOTENCY_KEY_TTL,
    )
    await uow.idempotency.save(record)
```

`_change_balance` becomes:

```python
async def _change_balance(
    self,
    kind: TransactionType,
    account_id: UUID,
    money: Money,
    actor: User,
    idempotency_key: str | None,
) -> Transaction:
    _require_uuid(account_id, "account_id")
    _require_user(actor)
    request: _KeyedRequest | None = None
    if idempotency_key is not None:  # unkeyed calls keep CR 05's check order exactly
        _require_idempotency_key(idempotency_key)
        _require_money(money)  # the fingerprint reads money before Account does
        request = _KeyedRequest(
            user_id=actor.id,
            key=idempotency_key,
            fingerprint=request_fingerprint(kind, str(account_id), *_money_parts(money)),
        )
    await self._require_accessible(actor, account_id)
    # Claim first, so it is released last: only after the commit (and the lock) are done.
    # Released any earlier, a retry could miss the record and move the money again.
    with self._claim(request):
        async with (
            self._lock_for(account_id),
            self._new_uow() as uow,
        ):
            replay = await self._replay(uow, request)
            if replay is not None:
                return replay  # nothing staged: the commit is a no-op
            account = await uow.accounts.get(account_id)
            client = await uow.clients.get(account.client_id)
            transaction = _BALANCE_OPERATIONS[kind](
                account, money, client=client, performed_by=actor.id, clock=self._clock
            )
            await uow.accounts.update(account)
            await uow.transactions.append(transaction)
            await self._remember(uow, request, transaction)  # same UoW: atomic with the money
    return transaction
```

`transfer` follows the same pattern:

1. The ID and actor guards, then the same-account check, all unchanged.
2. When a key is given: `_require_idempotency_key`, `_require_money`, `_require_title(title)`,
   then the `_KeyedRequest` with this fingerprint:

   ```python
   request_fingerprint(
       TransactionType.TRANSFER_OUT,
       str(from_account_id),
       str(to_account_id),
       *_money_parts(money),
       None if title is None else title.strip(),  # as the domain stores it (Q4)
   )
   ```
3. `_require_accessible`.
4. `with self._claim(request):` around the existing two-lock `async with`, which gains `_replay`
   at the top and `_remember(uow, request, outgoing)` after the four writes.

Module-level helpers in `bank.py`:

```python
def _require_money(money: Money) -> None:
    """Raise TypeError if money is not Money (keyed calls: the fingerprint reads it early)."""

def _require_title(title: str | None) -> None:
    """Raise TypeError if title is neither a str nor None, with the domain's own message.

    Only the type: the length and emptiness rules stay in Account, after the lookup.
    """

def _require_idempotency_key(key: str) -> None:
    """Raise TypeError for a non-str, ValueError for a key that breaks the pattern.

    The message never contains the key.
    """

def _money_parts(money: Money) -> tuple[str, str]:
    """The amount as a value ("10.50" for both 10.5 and 10.50) and the currency code."""
    return f"{money.amount:.2f}", money.currency.value
```

**Check order** for a keyed money operation (unkeyed: steps 2, 4, 6 and 8's claim are skipped,
which is exactly the CR 05 to CR 11 order):

1. ID guards, actor guard, then (for transfers) the same-account check.
2. Keyed only: the key, money and (transfers) title type guards; the fingerprint.
3. The existence and access check, in its own short read-only unit of work (`404`).
4. Keyed only: the claim (`409 idempotency_key_in_use`).
5. The account lock(s) and the unit of work.
6. Keyed only: the record lookup. Return the replay, or raise `422 idempotency_key_reused`.
7. The account and owner lookups and the domain checks.
8. The staged writes and the record, then the commit. The locks are released, then the claim.

**Why the claim plus the account lock covers every race:**

- *Same key, same request.* Both requests name the same account(s), so the account lock alone
  would serialise them. The claim makes the second one fail fast with a 409 instead of waiting.
- *Same key, different request on different accounts.* The two requests take different account
  locks, so only the claim stops both from missing the record. The claim is per user, so two
  users never block each other.
- *Lookup and write in one unit of work.* They are a read-check-write like every other, staged
  and committed together. The claim is released only after that commit.
- *No deadlock.* The claim never waits, so it can't be part of a wait cycle, and the account
  locks keep their sorted order.

### API

`src/banking/api/idempotency.py`:

```python
"""The Idempotency-Key request header of the money routes (CR 12).

The header is only declared and validated here. Bank does the checking and remembering, in the
same unit of work as the money movement (see docs/project/architecture.md).
"""

from typing import Annotated, Final

from fastapi import Header

from banking.idempotency import IDEMPOTENCY_KEY_PATTERN, MAX_IDEMPOTENCY_KEY_LENGTH

IDEMPOTENCY_KEY_HEADER: Final = "Idempotency-Key"

type IdempotencyKeyHeader = Annotated[
    str,
    Header(
        # The alias makes /docs show the header as clients write it. Lookup stays
        # case-insensitive; validation errors name it as loc ["header", "Idempotency-Key"].
        alias=IDEMPOTENCY_KEY_HEADER,
        # Pydantic's pattern is a search (the Rust regex engine has no fullmatch): anchor it.
        pattern=f"^{IDEMPOTENCY_KEY_PATTERN.pattern}$",
        max_length=MAX_IDEMPOTENCY_KEY_LENGTH,  # checked first: the clearer message
        description=(
            "Required. A unique value per operation (a UUID is recommended), 1 to 255 visible "
            "ASCII characters. Retrying with the same key and body returns the original "
            "response; keys are per user and remembered for 24 hours."
        ),
    ),
]
"""A route parameter ``idempotency_key: IdempotencyKeyHeader`` reads the required header."""
```

Each of the three routes gains one parameter and passes it on, for example:

```python
async def deposit(
    account_id: UUID,
    body: MoneyIn,
    bank: BankDep,
    user: CurrentUserDep,
    idempotency_key: IdempotencyKeyHeader,
) -> TransactionOut:
    """Add money to the account; returns the DEPOSIT transaction (or, on a retry, the same one)."""
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.deposit(
        account_id, money, actor=user, idempotency_key=idempotency_key
    )
    return TransactionOut.from_domain(transaction)
```

A replay returns the same ledger entry, and `TransactionOut.from_domain` is deterministic, so
the replayed body is identical to the original. The route's `status_code=201` makes the status
identical too.

`errors.py` and `schemas/problems.py`:

- `ErrorCode.IDEMPOTENCY_KEY_REUSED = "idempotency_key_reused"` maps to
  `ProblemType(UNPROCESSABLE_ENTITY, "Idempotency key reused")`.
- `ErrorCode.IDEMPOTENCY_KEY_IN_USE = "idempotency_key_in_use"` maps to
  `ProblemType(CONFLICT, "Idempotency key in use")`.
- `ErrorCode.TRANSACTION_NOT_FOUND = "transaction_not_found"` maps to
  `ProblemType(NOT_FOUND, "Transaction not found")`.
- All three get a row in `DOMAIN_ERROR_CODES`.
- The three money routes add the first two codes to `problem_responses(...)`. No route can
  return the third (Q14).

**HTTP check order:**

1. A body that isn't JSON.
2. The token (`401`).
3. FastAPI's validation of path, header and body, reported together in one `422
   validation_error`, so a missing key and a bad body are listed side by side.
4. `Money.parse`.
5. `Bank`'s order above.

So an anonymous request without a key is a `401`, never a `422`, because dependencies run
first (guide 09 §8).

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/idempotency.py` | **New.** `IDEMPOTENCY_KEY_PATTERN`, `MAX_IDEMPOTENCY_KEY_LENGTH`, `IDEMPOTENCY_KEY_TTL`, `request_fingerprint()`, `IdempotencyRecord`. |
| `src/banking/exceptions.py` | `IdempotencyKeyReusedError`, `IdempotencyKeyInUseError`, `TransactionNotFoundError`. |
| `src/banking/__init__.py` | Re-export the three exceptions and add them to `__all__`. |
| `src/banking/repositories.py` | `TransactionRepository.get`; `IdempotencyRepository` Protocol; the module docstring mentions it. |
| `src/banking/unit_of_work.py` | `idempotency` property on `UnitOfWork`. |
| `src/banking/in_memory/transaction_repository.py` | `get`. |
| `src/banking/in_memory/idempotency_repository.py` | **New.** `InMemoryIdempotencyRepository`. |
| `src/banking/in_memory/unit_of_work.py` | Storage field, `apply` line, repr; `idempotency` property; built in `__aenter__`, cleared in `__aexit__`. |
| `src/banking/in_memory/__init__.py` | Export `InMemoryIdempotencyRepository`. |
| `src/banking/bank.py` | `idempotency_key=` on `deposit`, `withdraw` and `transfer`; `_BALANCE_OPERATIONS`; `_KeyedRequest`; `_keys_in_flight`; `_claim`, `_replay`, `_remember`; `_change_balance(kind, ...)`; `_require_money`, `_require_title`, `_require_idempotency_key`, `_money_parts`; the class docstring and the `Raises` / check-order sentences (Q13). |
| `src/banking/api/idempotency.py` | **New.** `IDEMPOTENCY_KEY_HEADER`, `IdempotencyKeyHeader`. |
| `src/banking/api/routes/accounts.py`, `routes/transfers.py` | Required `idempotency_key: IdempotencyKeyHeader` on the three money routes, passed to `Bank`; two more codes in `problem_responses`. |
| `src/banking/api/schemas/problems.py`, `api/errors.py` | Three `ErrorCode`s, their `PROBLEM_TYPES` and `DOMAIN_ERROR_CODES` rows. |
| `tests/test_idempotency.py` | **New.** Fingerprint and record tests. |
| `tests/test_exceptions.py` | The three new exceptions. |
| `tests/test_package.py` | `__all__` set grows by three. |
| `tests/in_memory/test_in_memory_transaction_repository.py` | `get` of a committed entry, of a staged one, and of an unknown ID. |
| `tests/in_memory/test_in_memory_idempotency_repository.py` | **New.** Repository tests. |
| `tests/in_memory/test_in_memory_unit_of_work.py` | `"idempotency"` in the two outside-block parametrize lists; the two pinned storage reprs; the `__all__` set; commit and discard of a record. |
| `tests/helpers.py` | `idempotency_header(key: str \| None = None) -> dict[str, str]` (a fresh `uuid4` key when `None`), `SettableClock`, and `YieldingUnitOfWork` (moved from `test_bank.py`). |
| `tests/test_bank.py` | `get` on `CrashingLedger` and `CountingLedger`; the new `CrashingIdempotencyUnitOfWork` fake; an "Idempotency" section (see the test plan). |
| `tests/api/test_api_idempotency.py` | **New.** HTTP contract of the header, replays, reuse, concurrency, per-user scope, OpenAPI. |
| `tests/api/test_api_accounts.py`, `test_api_transfers.py`, `test_api_main.py`, `test_api_dependencies.py` | Every money `POST` that reaches `Bank` sends `headers=idempotency_header()` (about 33 call sites). Tests that expect a 401 before validation are left without it on purpose. |
| `tests/api/test_api_errors.py` | Nothing new to write: the table tests pick the new codes up. Check that they pass. |
| `docs/project/architecture.md` | Status line (CR 12), package layout (`idempotency.py`, `in_memory/idempotency_repository.py`, `api/idempotency.py` comment), a "Details (implemented, CR 12)" block under Security, the storage bullet (and `TransactionRepository.get`), the claim under Concurrency, the `Bank` check order (keyed vs unkeyed) and the narrowed "ID type guards" bullet (Q13), the exceptions tree, the 404, 409 and 422 rows of the error table, and Key decisions rows. |
| `docs/project/api-errors.md` | `transaction_not_found` (404, "not reachable today"), `idempotency_key_in_use` (409: "wins while the first request runs; retry to get the definitive answer"), `idempotency_key_reused` (422) sections; the check order section; `validation_error` mentions the missing or malformed header. |
| `docs/python-guide/08-async.md` | §5: "a try-lock without a lock": the claim set, why `in` plus `add` is atomic with no `await` between them, why the `finally` in a `@contextmanager` also runs on `CancelledError`, why a claim that never waits can't deadlock, and why it's released only after the commit. |
| `docs/python-guide/09-fastapi.md` | A subsection on required header parameters and idempotency keys: `Header(alias=...)`, the anchored `pattern`, and why `Bank` (not a middleware) does the checking. |
| `docs/python-guide/07-testing.md` | §10: `SettableClock` for expiry tests (an injectable clock that a test can move); exact assertions where the interleaving is deterministic (`racing_bank`), and the tolerant "at most once" style only where it isn't (HTTP). |

No new doc page, so no footer or index changes. `CLAUDE.md` isn't edited (see Risks).

## Implementation steps

> **Revision 3 changes (plan review 2), binding over the steps below where they differ:**
> - **S1:** add three rows to `test_domain_error_maps_to_problem_response` in
>   `tests/api/test_api_errors.py`: `IdempotencyKeyReusedError` → 422 `idempotency_key_reused`,
>   `IdempotencyKeyInUseError` → 409 `idempotency_key_in_use`, `TransactionNotFoundError` → 404
>   `transaction_not_found` (that file is no longer "nothing new to write").
> - **N2:** the title-guard test uses `match="title must be a str or None, not bytes"`.
> - **N3:** add mutation **V**: the transfer remembers `incoming` instead of `outgoing`; the replay
>   test must fail (it would leak the receiver's entry).
> - **N4:** mutation P is repeated for transfer.
> - **N5:** the crash fake saves the record and *then* raises (like `CrashingAccountUpdates`), so
>   the "no record" assertion can fail.
> - **N8:** add `""` to the Bank test for malformed keys.

Each step starts with failing tests, then the code. After each step run `pytest`, `ruff check
.`, `ruff format --check .` and `mypy`.

1. **Exceptions.** Tests in `test_exceptions.py`: the three are `BankingError`s with the exact
   messages. `test_api_errors.py`'s `test_every_banking_error_has_an_error_code` now fails, so
   in the same step add the three `ErrorCode`s, `PROBLEM_TYPES` and `DOMAIN_ERROR_CODES` rows,
   plus the exports in `__init__.py` (and `test_package.py`).
2. **Domain module.** `tests/test_idempotency.py` first:
   - fingerprint equal for equal parts and different for each changed part (parametrized);
   - `"a|b", None` doesn't collide with `"a", "b"`;
   - a lone surrogate `"\ud800"` and non-ASCII text are fingerprinted without error;
   - record validation (`ValueError` for a bad key, or for a naive or non-UTC `expires_at`);
   - `is_expired` just before and exactly at `expires_at`.

   Then `banking/idempotency.py`.
3. **Ledger `get`.** Repository tests (committed, staged, unknown) first, then
   `TransactionRepository.get`, the in-memory `get`, and `get` on the two ledger fakes in
   `test_bank.py`.
4. **Idempotency repository and unit of work.** Repository tests first:
   - `get` returns `None` for an unknown key;
   - read-your-writes inside a block;
   - visible after commit, gone after discard;
   - `save` replaces;
   - keyed per user;
   - `TypeError` for a non-record;
   - repr counts.

   Then the unit-of-work tests (outside-block `RuntimeError`, storage repr). Then the Protocol,
   the in-memory class, the storage field and the property.
5. **`Bank`: replay and reuse (deposit and withdraw).** Tests first:
   - a replay returns the original and moves nothing;
   - a different amount, account or operation raises reused;
   - an amount written differently (`10.5` / `10.50`) replays;
   - two users with the same key both act;
   - a failure isn't remembered;
   - a crash while saving the record moves no money;
   - the keyed guards;
   - unkeyed calls keep the old order.

   Then `_BALANCE_OPERATIONS`, `_KeyedRequest`, the guards, `_money_parts`, `_replay` and
   `_remember`, without a claim yet.
6. **`Bank`: expiry.** Tests with `SettableClock`: a retry 1 µs before 24 h replays, and one at
   exactly 24 h runs again and then replays the *new* transaction. Wire the clock into
   `_replay`.
7. **`Bank`: the claim.** Tests:
   - a gated first request makes a second same-key request raise `IdempotencyKeyInUseError`;
   - a racing same-key, same-request pair moves money once;
   - a racing same-key pair on **different accounts** moves money once, and the loser gets
     exactly `IdempotencyKeyInUseError`;
   - the key is free again after a failed request and after a cancelled one;
   - other keys and other users don't wait for a held claim.

   Then `_keys_in_flight` and `_claim`, wrapped around the locked block.
8. **`Bank.transfer`.** The same replay, reuse (including the title, and the stripped title that
   replays), crash, title-guard and race tests for transfers. Then the transfer changes.
9. **API.**
   - Move `YieldingUnitOfWork` to `helpers.py`. Add `idempotency_header()` there, and the
     header to the existing money-route tests. They still pass, because the routes don't read
     it yet.
   - Write `tests/api/test_api_idempotency.py`. Its missing-header and replay tests fail.
   - Add `api/idempotency.py` and the route parameters, and pass the key on.
10. **Docs.** `architecture.md`, `api-errors.md`, guides 07, 08 and 09, as listed above.
11. **Finish.** `pytest --cov=banking` (at least 90%, and the new modules at 100%), ruff, mypy,
    then the mutation checks below, one at a time, each reverted afterwards (with
    `PYTHONDONTWRITEBYTECODE=1`).

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `Idempotency-Key` is **required** on deposit, withdrawal and transfer; missing → 422 problem response | In `tests/api/test_api_idempotency.py`: `test_money_route_without_idempotency_key_returns_422_validation_error` (parametrized over the 3 routes; checks `errors[0].loc == ["header", "Idempotency-Key"]` and `type == "missing"`), `test_money_route_with_malformed_idempotency_key_returns_422_validation_error` (parametrized `str \| bytes`: `""`, 256 characters, `"a b"`, and `pytest.param("klucz-ż".encode(), id="non-ascii")` sent as **bytes**, because httpx encodes `str` header values as ASCII and would fail in the client), `test_money_route_accepts_a_255_character_key`, `test_anonymous_money_request_without_idempotency_key_returns_401`, and `test_money_routes_document_a_required_idempotency_key_header` (OpenAPI). In `tests/test_bank.py`: `test_keyed_operation_with_malformed_idempotency_key_raises_value_error`, `test_keyed_operation_with_non_str_idempotency_key_raises_type_error`, `test_keyed_deposit_with_non_money_raises_type_error_before_lookup`, `test_keyed_transfer_with_bytes_title_raises_type_error_naming_the_title`, `test_keyed_transfer_to_the_same_account_still_raises_same_account_first`, and `test_unkeyed_deposit_with_non_money_and_unknown_account_raises_account_not_found` (the old order is kept). |
| Keys are scoped per user and remembered for 24 hours | `test_same_key_from_two_users_performs_both_operations`, `test_retry_just_before_24_hours_returns_original_transaction`, `test_retry_at_24_hours_performs_the_operation_again` (`tests/test_bank.py`); `test_record_is_expired_exactly_at_expires_at`, `test_record_is_not_expired_just_before_expires_at`, `test_record_rejects_a_naive_expiry` (`tests/test_idempotency.py`); `test_same_key_from_admin_and_customer_both_return_201` (`tests/api/test_api_idempotency.py`); `test_records_are_kept_per_user` (`tests/in_memory/test_in_memory_idempotency_repository.py`) |
| A retry with the same key and body returns the original response (status and body) without performing the operation again. Read as the original **successful** response (Q3). | In `tests/api/test_api_idempotency.py`: `test_retry_with_same_key_and_body_returns_the_original_response` (parametrized over the 3 routes: status 201, `json()` equal, ledger and balance unchanged), `test_retry_with_amount_written_differently_returns_the_original_response`, `test_retry_returns_the_original_even_if_the_operation_would_now_fail` (withdraw everything, retry: 201 again, balance 0.00). In `tests/test_bank.py`: `test_deposit_retry_with_same_key_returns_original_without_moving_money`, `test_withdraw_retry_...`, `test_transfer_retry_...`, `test_transfer_retry_with_title_spaced_differently_replays`, `test_failed_operation_is_not_remembered`, `test_crash_while_saving_the_record_moves_no_money` (parametrized over the 3 operations: balance(s) unchanged, no new ledger entry, no record) |
| The same key with a different body → 422 `idempotency_key_reused` | `test_same_key_with_different_body_returns_422_idempotency_key_reused` (parametrized: other amount, other currency, other account, other route, other title) in `tests/api/test_api_idempotency.py`; `test_same_key_for_a_different_operation_raises_reused` (deposit, then withdrawal), `test_same_key_for_a_different_account_raises_reused`, `test_transfer_with_same_key_and_different_title_raises_reused` in `tests/test_bank.py`; `test_fingerprint_changes_with_every_part`, `test_fingerprint_encoding_is_unambiguous` in `tests/test_idempotency.py` |
| Two concurrent requests with the same key perform the operation at most once | In `tests/test_bank.py`: `test_request_while_same_key_is_in_flight_raises_in_use` (`GatedUnitOfWork`, deterministic), `test_concurrent_requests_with_one_key_move_money_once` (`racing_bank`, 10 tasks: exactly 1 `Transaction` and 9 `IdempotencyKeyInUseError`), `test_concurrent_requests_with_one_key_on_different_accounts_move_money_once` (exactly one `Transaction` and one `IdempotencyKeyInUseError`: the interleaving under `racing_bank` is deterministic), `test_key_is_free_again_after_a_failed_request`, `test_key_is_free_again_after_a_cancelled_request`, `test_held_key_does_not_block_other_keys_or_users`. In `tests/api/test_api_idempotency.py`: `test_concurrent_requests_with_one_key_deposit_once`, which asserts exactly one new ledger entry, every status in {201, 409}, at least one 201, and every 201 body equal. That tolerant form is kept only here, because the HTTP stack adds scheduling the test doesn't control. |
| In-memory idempotency store behind an async Protocol | In `tests/in_memory/test_in_memory_idempotency_repository.py`: `test_get_unknown_key_returns_none`, `test_saved_record_is_visible_in_the_same_unit_of_work`, `test_committed_record_is_visible_to_a_later_unit_of_work`, `test_discarded_record_is_not_stored`, `test_save_replaces_the_record_for_the_same_user_and_key`, `test_save_non_record_raises_type_error`, `test_repr_shows_counts_only`. In `test_in_memory_transaction_repository.py`: `test_get_returns_committed_transaction`, `test_get_returns_staged_transaction`, `test_get_unknown_transaction_raises_transaction_not_found`. In `test_in_memory_unit_of_work.py`, the outside-block parametrize lists gain `"idempotency"`. The `new_uow` fixture is typed as the Protocol alias, so mypy checks that `InMemoryUnitOfWork` satisfies `UnitOfWork`. |

Test-writing notes:

- **The atomicity fake (review S1).** It follows the existing `Crashing*UnitOfWork` style in
  `tests/test_bank.py`. The money writes are already staged when the save fails, and that is
  exactly the case atomicity is about:

  ```python
  class CrashingIdempotencyRecords:
      """An IdempotencyRepository whose save() always fails; get() finds nothing."""

      async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
          return None

      async def save(self, record: IdempotencyRecord) -> None:
          raise SimulatedCrashError


  class CrashingIdempotencyUnitOfWork(InMemoryUnitOfWork):
      """Raises when Bank saves the idempotency record: after the money writes were staged."""

      @property
      @override
      def idempotency(self) -> IdempotencyRepository:  # Protocol type: mypy checks the fake
          return CrashingIdempotencyRecords()
  ```

  `test_crash_while_saving_the_record_moves_no_money` builds a `Bank` over it, then checks:
  `pytest.raises(SimulatedCrashError)`, balance(s) unchanged, no new ledger entry, and no record
  read back through a plain unit of work.
- Concurrency tests reuse `racing_bank`, `GatedUnitOfWork` and the `asyncio.timeout(1)` hang
  guard. The API concurrency test overrides `get_bank` with a `Bank` over `YieldingUnitOfWork`,
  which moves to `tests/helpers.py` (the CR 06 and CR 07 follow-up "move the fakes when another
  file needs them").
- `SettableClock` is a tiny class with a public `now` attribute and `__call__`. The test moves
  time by assigning `clock.now = FIXED_TIME + IDEMPOTENCY_KEY_TTL`. It is a real clock object,
  not a mock.
- Tests compare transactions by `id` and fields, and replays by `json()` equality. No test
  reads the real time.

### Mutation checks

Apply each mutation alone, run the named test, and confirm it fails. Then revert.

| # | Mutation | Must fail |
| --- | --- | --- |
| A | `_claim` never raises (the `in` check removed) | `test_request_while_same_key_is_in_flight_raises_in_use`, `test_concurrent_requests_with_one_key_on_different_accounts_move_money_once` |
| B | Claim released before the commit (`with self._claim(...)` wraps only the `_replay` call instead of the whole `async with`) | `test_concurrent_requests_with_one_key_on_different_accounts_move_money_once` |
| C | `finally` removed from `_claim` (the claim leaks on error) | `test_key_is_free_again_after_a_failed_request` |
| D | `_replay` skips the fingerprint comparison | `test_same_key_for_a_different_account_raises_reused` |
| E | `kind` left out of the fingerprint | `test_same_key_for_a_different_operation_raises_reused` |
| F | `title` left out of the transfer fingerprint | `test_transfer_with_same_key_and_different_title_raises_reused` |
| G | Records keyed by key only (`user_id` ignored in the repository) | `test_records_are_kept_per_user`, `test_same_key_from_two_users_performs_both_operations` |
| H | `is_expired` uses `>` instead of `>=` | `test_record_is_expired_exactly_at_expires_at` |
| I | `_replay` ignores expiry | `test_retry_at_24_hours_performs_the_operation_again` |
| J | `_remember` not called in `_change_balance` | `test_deposit_retry_with_same_key_returns_original_without_moving_money` |
| K | `_require_money` removed | `test_keyed_deposit_with_non_money_raises_type_error_before_lookup` (an `AttributeError` from `_money_parts` instead) |
| L | The deposit route doesn't pass `idempotency_key` to `Bank` (repeat for withdraw and transfer) | `test_retry_with_same_key_and_body_returns_the_original_response[deposit]` |
| M | `IdempotencyKeyHeader` given a default of `None` | `test_money_route_without_idempotency_key_returns_422_validation_error` |
| N | Pattern not anchored (`pattern=IDEMPOTENCY_KEY_PATTERN.pattern`) | `test_money_route_with_malformed_idempotency_key_returns_422_validation_error["a b"]` |
| O | `_money_parts` uses `str(money.amount)` instead of `:.2f` | `test_retry_with_amount_written_differently_returns_the_original_response` |
| P | `_remember` runs in its own `async with self._new_uow()` after the locked block | `test_crash_while_saving_the_record_moves_no_money` |
| Q | `_require_title` removed | `test_keyed_transfer_with_bytes_title_raises_type_error_naming_the_title` (json's "not JSON serializable" instead) |
| R | The fingerprint and keyed guards computed for unkeyed calls too | `test_unkeyed_deposit_with_non_money_and_unknown_account_raises_account_not_found` |
| S | `ensure_ascii=False` in `request_fingerprint` | `test_fingerprint_accepts_a_lone_surrogate` |
| T | Transfer title not stripped in the fingerprint | `test_transfer_retry_with_title_spaced_differently_replays` |
| U | `_replay` returns a fresh `Transaction` lookup on the wrong ID (`record.transaction_id` replaced by `uuid4()`) | `test_deposit_retry_with_same_key_returns_original_without_moving_money` (`TransactionNotFoundError`) |

## Standards that apply

- [06 §3 data classes](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  `IdempotencyRecord` and `_KeyedRequest` are frozen and slotted.
- [06 §4 not everything needs a class](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  `_BALANCE_OPERATIONS` is a dict of functions, not a strategy hierarchy.
- [06 §5 Protocol](../../../python-guide/06-pythonic-practices.md#5-interfaces-duck-typing-and-protocol):
  `IdempotencyRepository` is structural, with one implementation and no ABC.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): custom
  `BankingError`s, with messages that never echo the client's key; guards that name the
  argument instead of letting json fail.
- [06 §11 context managers](../../../python-guide/06-pythonic-practices.md#11-resources-and-context-managers):
  `_claim` is a `@contextmanager` generator with `try` / `finally`.
- [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste)
  and [07 §10 async tests](../../../python-guide/07-testing.md#10-async-tests).
- [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks): the claim is released
  after the commit, lock order is unchanged, and nothing reentrant is needed.
- [08 §7 unit of work](../../../python-guide/08-async.md#7-async-context-managers-and-iterators):
  the record is one more staged write.
- [09 §3 routes](../../../python-guide/09-fastapi.md#3-a-route-step-by-step),
  [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place),
  [09 §8 dependencies run before validation](../../../python-guide/09-fastapi.md#8-authentication-and-authorization).

## Reasoning: why this approach

**1. The check lives in `Bank`, so the record and the money are committed together (Q1).** The
interview-classic failure of idempotency keys is the gap between doing the work and remembering
that it was done. If the API layer called `Bank` and then saved the response in a separate
store, anything between the two would lose the record: a bug while building the response, a
cancellation, or (with a database) a crash. The client's retry would then move the money a
second time, the exact failure the CR is about. Stripe-style implementations close the gap by
writing the key in the **same database transaction** as the work. Here that is the unit of work:
`_remember` stages the record next to the balance update and ledger entry, so all three commit
together or not at all. `test_crash_while_saving_the_record_moves_no_money` pins this
(mutation P), so the property doesn't rest on reading the code. Only `Bank` owns that unit of
work and the account locks, so only `Bank` can do this. A FastAPI middleware has a second
problem: it runs before authentication, so it doesn't know the user that keys are scoped to
(CR 11), and it sees raw body bytes (Q4). The CR's "dependency" survives as
`IdempotencyKeyHeader`: FastAPI still enforces "required and well-formed" at the edge, and
`Bank` stays free of HTTP. A key is a general retry token that a Python caller could use too.

**2. A claim set, not a lock, for concurrent duplicates (Q2).** CR 06 left two options open: a
per-key `asyncio.Lock`, or the key passed into `Bank`. This plan passes the key into `Bank` and
adds a third piece, a *try-lock*.

- *A per-key lock would make the second request wait.* That needs a registry of locks keyed by
  client-chosen strings, and every request brings a new key. The registry would grow forever,
  because the CR 06 rule is that locks are never removed while a task might hold them. A
  `weakref.WeakValueDictionary` could fix the growth, but it is subtle.
- *Waiting also isn't what the standard asks.* The IETF draft says a request whose key is still
  being processed SHOULD get `409 Conflict`, and Stripe returns 409 `idempotency_key_in_use`.
  Rejecting needs no waiting, and with no waiting, a set is enough.
- *Why a plain set is a complete try-lock.* asyncio switches tasks only at an `await`, and
  `if claim in s: raise` followed by `s.add(claim)` contains none, so it is atomic in the same
  way that `ConcurrentHashMap.newKeySet().add()` returning `false` is in Java. `_lock_for`'s
  `defaultdict` relies on the same fact (guide 08 §5).
- *Releasing on cancellation.* `contextlib` throws a `CancelledError` into the generator at its
  `yield`, so the `finally` releases the claim then too (the review prototype confirmed it).
- *The set only holds what is running,* so it can't grow without bound.
- *A claim that never waits can't be part of a deadlock* (it is never an edge in a wait-for
  graph), so the sorted account-lock order needs no new rule.

The claim must enclose the commit, for the same reason the lock does in CR 06 (mutation B).

**3. Only successes are remembered (Q3).** In this design a failed operation stages nothing:
the domain raises before any write, and the unit of work discards everything. Remembering the
error would need a *second* write outside the failed unit of work, which brings back the gap
from §1, the other way round. Re-running a failed request is safe, because the failure changed
nothing, and it is often what the client wants: a withdrawal refused for insufficient funds
can succeed after a deposit. Stripe's newer API v2 works the same way ("retries don't repeat
successful operations", and failed work is retried), while API v1 replays stored errors,
including 500s. "At most one money movement per key" holds either way. This is why AC 3 is read
as "the original *successful* response". A 500 that happens *after* the commit, while building
the response, is the one case where the record exists and a retry replays the stored
transaction. That is correct: the money did move.

**4. The fingerprint is the domain request, hashed, and the record holds no personal data
(Q4).** `Bank` doesn't see the HTTP body, and it shouldn't. It fingerprints what the operation
*means*, as the domain would store it: the operation, the account IDs, the amount *value*
(`f"{amount:.2f}"`, exact because `Money` never has more than two decimals), the currency and
the stripped title. So `{"currency": "USD", "amount": "10.5"}` and
`{"amount": "10.50", "currency": "USD"}` are the same request, as a person would expect. A real
retry resends the same bytes anyway, so this only removes surprises. Three choices are
deliberate:

- *The parts are encoded as a JSON array before hashing,* so a title containing a separator
  can't make two different requests collide. json's default `ensure_ascii=True` is kept: it
  escapes every non-ASCII character, so the encoding stays unambiguous and the payload is pure
  ASCII. Revision 1's `ensure_ascii=False` crashed (`UnicodeEncodeError`) on a lone surrogate
  that Pydantic lets through (review S3, mutation S).
- *The record keeps only a SHA-256 digest* of the request, not the title.
- *The record keeps the transaction's ID, not the transaction* (review S2). Revision 1 kept the
  whole `Transaction`, which contradicted the previous point: a `Transaction` carries the title
  and the client's name. Records are never deleted (Q8), so they would have kept that personal
  data for good, out of reach of CR 15's anonymisation. Now the record is IDs, a digest and a
  time, like a foreign key in a relational table. A replay reads the entry from the ledger
  (`TransactionRepository.get`), which is the one place that holds it.

**5. A replay is rebuilt from the ledger entry, not from stored JSON (Q9).** For the three money
routes the response *is* `TransactionOut.from_domain(transaction)` with status 201 (CR 10
designed it that way). Reading the entry back by ID means one source of truth and a
byte-identical replay, with no second copy of the response that could drift from the ledger. If
CR 15 ever rewrites what a ledger entry shows, a replay shows the same thing, never an older
copy. Stripe stores the HTTP response because its endpoints are arbitrary. Ours are three known
ones.

**6. Expiry is lazy, and the clock is `Bank`'s (Q8).** The CR wants "expiry with an injectable
clock". `Bank` already owns one. `expires_at` is the transaction's timestamp plus 24 hours, so
tests move time with a `SettableClock` instead of patching `datetime`. It is wall-clock time:
a backwards step (NTP) makes a record live a little longer, and a forwards step makes it expire
a little early. Both are harmless for a 24-hour window. A monotonic clock would be wrong here,
because the deadline must be comparable with the ledger's timestamps. Deleting expired records
would hit CR 04's known `ChainMap` limit: a delete only reaches the staging map. Overwriting an
expired record needs no delete, because a staged write shadows the committed one, and that is
all the CR's behaviour requires.

**7. Optional in `Bank`, required over HTTP (Q10, Q13).** Python differs from Java here: a
keyword-only argument with a default is the idiomatic way to add an optional capability without
an overload or a builder. Requiring it in `Bank` would touch about 60 tests for no safety gain.
The danger is a route that forgets to pass the key, and the per-route replay test (mutation L)
catches that. All the new work (guards, fingerprint, claim, lookup) is skipped without a key, so
CR 05's documented check order is untouched wherever idempotency isn't used (mutation R). For
keyed calls, the guards name the argument (`Transfer title must be a str or None, not bytes`)
instead of letting `json.dumps` fail with a message about serialisation, which the caller never
asked for.

**8. Sync where nothing waits.** `_claim` is a plain `@contextmanager`, not an
`@asynccontextmanager`: it never awaits, and an async one would suggest that it might. It wraps
the `async with` from outside, so the nesting shows the release order: the claim is released
last.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| A FastAPI dependency or helper that checks a separate store around the `Bank` call (the CR's wording) | `Bank` untouched; idempotency stays an HTTP concern | The record is saved after the commit, in a separate step, so a failure in between moves money twice on retry; it needs its own per-key concurrency control, outside the locks | Loses atomicity, the core of the CR (Reasoning §1) |
| ASGI middleware hashing the raw body | Generic; covers any route | Runs before authentication, so no user to scope keys to; byte-level body comparison rejects harmless reformatting; must buffer and replay the response | Wrong layer for per-user keys |
| Per-key `asyncio.Lock`: the duplicate waits, then gets the replay | Clients never see a 409 | A registry that grows with every key, or a `WeakValueDictionary`; differs from the IETF draft and Stripe | More machinery for a non-standard answer (Q2) |
| One lock per user around every keyed operation | Bounded registry; simple | Serialises *all* of one user's operations, including an admin's across every account | Too coarse; the claim set serialises only the same key |
| Remember errors too (Stripe v1) | Retries see exactly the first answer, even errors | Needs a write outside the discarded unit of work (the gap again); a refused withdrawal could never succeed later under that key | Q3 |
| Store the whole `Transaction` in the record (revision 1) | No ledger read on replay | A second copy of the title and client name, kept forever because records are never deleted; contradicts §4; in CR 15's way | Review S2: store the ID |
| Store the response JSON instead of a reference | Generic for any endpoint | Two copies of one fact; the API layer would have to write to storage | Q9 / Reasoning §5 |
| Key required in `Bank` | Can't be forgotten anywhere | About 60 test call sites change; Python callers have no retries | Q10 |
| Fingerprint every call, keyed or not | One code path | Changes CR 05's check order for every caller, for no benefit | Review S4 / Q13 |
| Purge expired records (a `delete` in the repository) | Bounded memory | `ChainMap` can't delete committed entries without a tombstone design (CR 04's note) | Follow-up; lazy expiry meets the CR |
| Store the request fields instead of a digest | Readable when debugging | Copies the free-text title (possible personal data) into a second store | Digest is enough to compare |
| `TransactionRepository.get` returning `None` for an unknown ID | No new exception or error code | Unlike every other repository `get`; a "can't happen" would become a silent `None` | Q14 |

## Risks

- **FastAPI and `Header` inside a `type` alias: verified during plan review.** FastAPI 0.168.0
  unwraps the PEP 695 alias for `Header` as it does for `Depends` (`BankDep`). It also confirmed
  that a missing header gives `type == "missing"`, and that OpenAPI shows `required: true` with
  the pattern and `maxLength`. Step 9's missing-header test still pins it. Two harmless details
  from the review prototype: when the header is sent twice, FastAPI uses the **first** value;
  and `ASGITransport` doesn't strip surrounding spaces, while uvicorn/h11 do. So `"  ab  "` is a
  `422` in tests but arrives as `"ab"` in production. No test depends on either.
- **Pydantic patterns are searches.** Pydantic's string `pattern` uses search semantics (the
  default Rust engine has no fullmatch), so it must be anchored. Mutation N and the `"a b"` case
  pin this. Source: [pydantic-core PR 1362](https://github.com/pydantic/pydantic-core/pull/1362)
  aligned the Python engine to `search`. The character class and `{1,255}` are valid in both the
  Rust and Python engines.
- **Non-ASCII header bytes.** Starlette decodes header bytes as Latin-1, so `"klucz-ż".encode()`
  arrives as `"klucz-Å¼"` and fails the pattern. The test sends bytes on purpose (review S5).
- **A naive clock with a stored record** raises `TypeError: can't compare offset-naive and
  offset-aware datetimes` in `is_expired`, not `Transaction`'s documented `ValueError`. It can
  only happen for keyed calls whose key has a record, and only with a wrongly built `Bank`. The
  composition root always passes `utc_now`, and the tests pass `fixed_clock` or
  `SettableClock`, both UTC. Accepted, and noted in the `Raises` sections as "the clock must
  return a UTC datetime".
- **Single instance only.** The claim set lives in one `Bank`, like the account locks and the
  users lock. That is the agreed single-instance design. A second process would need the
  database's unique constraint on `(user_id, key)`.
- **Memory.** Expired records are never removed (Q8). They are small, they grow at the same rate
  as the ledger (which is never removed either), and everything is lost on restart. Recorded as
  a follow-up.
- **Many test edits.** About 33 existing API calls gain `headers=idempotency_header()`. It's
  mechanical, and step 9 adds the header before the routes require it, so the suite stays green
  between commits. A test that must *not* reach validation (401/403 ordering) deliberately keeps
  no header. The two ledger fakes gain `get` (step 3).
- **Fingerprint stability.** `TransactionType` values and the JSON encoding feed the digest. A
  later rename would make old records "different requests". In memory that only matters within
  24 hours of a deploy, which is harmless.
- **`CLAUDE.md`'s async conventions** could gain one line ("keyed money operations claim
  `(user, key)` before taking account locks; the claim is released after the commit"). Agents
  don't edit `CLAUDE.md`, so this is left to the owner.

Sources checked for this plan:
[IETF draft-ietf-httpapi-idempotency-key-header-09](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)
(latest revision, 2026-11-21: 400 for a missing key, 422 for a reused one, 409 while the first
is in progress, expiry policy left to the resource),
[draft -07 text](https://datatracker.ietf.org/doc/html/draft-ietf-httpapi-idempotency-key-header-07)
(optional fingerprint; a composite lookup key with client attributes is suggested),
[Stripe: Idempotent requests](https://docs.stripe.com/api/idempotent_requests) (255 characters,
24 h, parameters compared, no result saved for validation failures or concurrent conflicts, v1
replays errors and v2 doesn't), and
[pydantic-core PR 1362](https://github.com/pydantic/pydantic-core/pull/1362) (pattern search
semantics).

### Notes for later CRs (not acted on here)

- **CR 13 (audit log):** the audit entry is one more staged write in the same unit of work, the
  same pattern as `_remember`. No idempotency is needed on admin endpoints (out of scope here).
- **CR 14 (closing):** `close_account` and closing a client aren't keyed. A replay of an old
  deposit to a since-closed account still returns its original 201 (Q12). That is intended.
  Closing a client disables its login, so its customer can't send retries anyway.
- **CR 15 (hard close):** idempotency records hold no personal data (user ID, opaque key,
  digest, transaction ID, expiry), so anonymising needs nothing from this store. A replay reads
  the ledger entry by ID, so whatever CR 15 decides about `client_name` snapshots in the ledger,
  replays show the same as the ledger, never an older copy. Keys are opaque values chosen by
  clients; the API docs advise against personal data in them (as Stripe does).
- **Follow-up (pre-existing, not CR 12 scope; review S3):** a transfer whose title contains a
  lone surrogate such as `"\ud800"` passes Pydantic, **moves the money**, and then fails while
  serialising the response (`PydanticSerializationError`, a 500). With this CR a keyed retry
  replays and fails the same way, without moving money again. Fix: reject lone surrogates at
  the schema edge for titles and client names. That needs its own CR.
- **Follow-up:** purge expired idempotency records (needs a delete design for the `ChainMap`
  staging, or a purge on `InMemoryStorage` outside units of work).

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. Resolves the open question from CR 06, CR 07 and CR 10 (per-key lock vs key into `Bank`): the key goes into `Bank`, and a claim set returns 409 for duplicates still in flight. Applies CR 11's note (keys under `(user.id, key)`) and CR 09's note (`idempotency_key_reused` as 422; a missing header is already `validation_error`). Flags Q1 to Q3 as changes to the CR's wording or the agreed design. IETF draft-09 and Stripe semantics checked; CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must-fix) | **S1:** `CrashingIdempotencyUnitOfWork` fake and `test_crash_while_saving_the_record_moves_no_money` (parametrized over the 3 operations); mutation P (`_remember` in its own unit of work). **S2:** `IdempotencyRecord` now holds `transaction_id`, `fingerprint` and `expires_at` instead of the `Transaction`; new `TransactionRepository.get` with `TransactionNotFoundError` (`404 transaction_not_found`, Q14); `_replay` reads the ledger; Reasoning §4 and §5 corrected; a CR 15 note; generated repr (no personal data left); mutation U. **S3:** `request_fingerprint` keeps json's default `ensure_ascii=True` and encodes as ASCII; lone-surrogate test and mutation S; the pre-existing lone-surrogate 500 on transfers recorded as a follow-up, outside CR 12. **S4:** the fingerprint and its guards run only for keyed calls (`_KeyedRequest \| None`), so unkeyed calls keep CR 05's order; new `_require_title` guard; Q13 lists all order changes, including that the same-account check still comes first; docstring wording "before the money's rules are checked"; tests for both orders; mutations Q and R. **S5:** the non-ASCII header case is sent as bytes (`str \| bytes` parameter). **Nice to know:** N1 (alias risk marked verified; first-value and spacing details in Risks), N2 (`Header(alias=IDEMPOTENCY_KEY_HEADER)`, `loc` now `["header", "Idempotency-Key"]`), N3 (title compared stripped, as stored: Q4, mutation T), N4 (`_BALANCE_OPERATIONS` mapping; `TRANSFER_OUT` as the transfer's operation name), N5 (naive clock accepted, in Risks), N6 (Q3 records that AC 3 is read as "the original successful response"), N7 (409 precedence in Q2 and `api-errors.md`), N8 (try-lock teaching in Reasoning §2 and guide 08 §5), N9 (exact `IdempotencyKeyInUseError` assertion in the Bank race test), N10 (wall-clock expiry in Reasoning §6). Q1 to Q3 have been reported to the owner and await a reply; the defaults are kept. |
| 3 | [Plan review 2](reviews/plan-review-2.md) (approved with changes) | Orchestrator edit: S1 (three error-mapping test rows), N2, N3 (mutation V), N4, N5, N8, written as a binding note at the top of Implementation steps. Q14 kept (the reviewer judged the new code justified). No design change; no third review round. |
