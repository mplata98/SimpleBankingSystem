# Plan for CR-015: Hard close (anonymise client)

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

An admin can permanently erase a client's personal data once the client has been soft-closed
(CR 14), while every financial record stays:

- **`POST /api/v1/clients/{id}/anonymise`** (admin only). A client that is still `ACTIVE` is
  refused with `409 client_not_closed`: a hard close comes only after a soft close.
- The client's **name becomes a fixed placeholder**, `"Anonymised client"`, its **status
  becomes `ANONYMISED`**, and its **customer login (`User`) is deleted**, not just disabled.
- The **ledger is kept**: every transaction stays, under the same transaction, account and
  client IDs, with the same amounts, balances and timestamps. Nothing financial is ever
  deleted. The CR leaves one decision to the architect: whether the historic `client_name`
  snapshots in the ledger are replaced too. **This plan proposes yes** (Q1, flagged), through
  one narrow, explicit ledger operation that changes only that field.
- **Irreversible** (there is no "un-anonymise", and the old name is not kept anywhere), and
  **written to the audit log** (`CLIENT_ANONYMISED`, which CR 13 already defined).

What is already in place: `ClientStatus` was designed for a third value (CR 02), `Client`'s
`_require_active` uses "not `ACTIVE`" so an anonymised client is already refused for rename,
close and new accounts (CR 14), `close_client` checks the status before it looks up the login
(so an anonymised, login-less client gets `409 client_closed`, CR 14 Q13),
`UserRepository.get_by_client` returns `None` rather than raising (CR 14 Q10),
`AuditAction.CLIENT_ANONYMISED` exists (CR 13 Q4), the audit log and idempotency records hold
no personal data (CR 13 Q1, CR 12 review S2), and `TransactionOut` never exposes `client_name`
(CR 10 Q5). What is missing: the domain verb, two storage operations (a login delete and a
ledger redaction), one `Bank` method, one endpoint and two error codes.

Notes from earlier CRs that this plan applies:

- **CR 04 follow-up (`ChainMap` delete limit) and CR 11 note:** deleting the login needs a
  delete in `UserRepository`, which `ChainMap(staged, committed)` can't express (`del` reaches
  only the staged map). Solved with a per-unit-of-work set of deleted IDs (tombstones), Q6.
  CR 11 also asked whether the username becomes free, and if so under `_users_lock` (Q4, Q5).
- **CR 04 / CR 08 / CR 12 notes:** anonymising the ledger's `client_name` snapshots conflicts
  with "append-only, no updates ever". Decided in Q1; statements and `repr`s then show the
  placeholder (CR 08 note), and a CR 12 replay reads the redacted entry (CR 12 Reasoning §5:
  "whatever CR 15 decides, a replay shows the same thing").
- **CR 12:** idempotency records hold user ID, key, digest, transaction ID and expiry: nothing
  to anonymise (Q7).
- **CR 13:** audit entries hold IDs and codes only, so the log needs no change; a
  `CLIENT_CREATED` / `CLIENT_CLOSED` entry's `user_id` then points at a deleted login, which is
  intended (CR 13 plan review N7).
- **CR 14 notes:** the login delete holds the **client lock** (and no account lock: no balance
  changes); `Client.anonymise()` requires `CLOSED`, not `ACTIVE`; a closed client's username
  stays taken until now.
- **CR 16 is dropped:** storage is in memory only; nothing here is planned for a database,
  though each new storage operation is shaped so a database would do it in one statement.

## Open questions

The owner pre-approved autopilot plans, so every question has a default that this plan uses.
**Flagged** marks a default that changes the agreed design or departs from the CR's wording.
**Owner** marks one the owner should confirm; the default stands until they reply (Q1, Q2,
Q5, Q6 and Q8 are with the owner).

| # | Question | Default (used by this plan) |
| --- | --- | --- |
| Q1 | **Flagged, Owner: changes the agreed design ("the ledger is append-only: no updates or deletes, ever").** Are the ledger's historic `client_name` snapshots replaced too? | **Yes: they are redacted to the placeholder**, by one new, narrow ledger operation, `TransactionRepository.redact_client_name(client_id, *, placeholder=...)`. It replaces *only* the `client_name` field of that client's entries; ID, account, client ID, type, amount, timestamp, `balance_after`, `performed_by`, `transfer_id` and title are kept, and no entry is added or removed. The ledger becomes "append-only, with one documented exception: a hard close redacts a client's name snapshots". The audit log stays *strictly* append-only. Why: the name is personal data and the snapshot is a display convenience ("snapshot for humans", CR 03), not a financial fact; leaving it would make the hard close erase the name from one place while every statement keeps printing it (Reasoning §2). **Fallback if the owner refuses:** drop the redaction (one call in `Bank` and one repository method); the ledger stays strictly append-only, and the privacy test then excludes the ledger's `client_name`. |
| Q2 | **Flagged, Owner.** Are transfer **titles** in the ledger erased too? | **No: titles are kept.** A title is the payment reference, part of the financial record, and it sits on *both* halves of a transfer, so erasing it would change the other client's statement. It is free text, so there is no way to remove "the personal parts" of it. Risk noted: a title may contain a name. Fallback: redact the titles of the anonymised client's own entries only (both halves would then disagree). |
| Q3 | What is the placeholder? | **`"Anonymised client"`**, the CR's own example, as the constant `ANONYMISED_CLIENT_NAME` in `client.py`. The same for every anonymised client (no ID or counter in it: the ID is already on the record, and a per-client placeholder would just be a new identifier). It meets the name rules (17 characters), so an active client could also be given it (Risks). |
| Q4 | Does the deleted login's **username become free** (CR 11 note)? | **Yes.** The login is deleted, so nothing holds the username any more, and `create_client` can register it again. Safe: tokens carry the user *ID* (`sub`), never the username, so an old token of the deleted login resolves to no user (`401`), and a new user with the same username has a new ID and its own password (tested over HTTP, S3). |
| Q5 | **Flagged, Owner: departs from the CR 11 note** ("if the username becomes free, under `_users_lock`"). Does the delete take `_users_lock`? | **No.** That lock protects one invariant, *no two users share a username*, during the read-check-write of a creation. A delete only removes a user, so it can't break that invariant; a creation racing it either sees the username taken (and stores nothing) or sees it free after the commit, both correct. **Writes to an *existing* customer login are covered by a different rule, which this CR writes down (lock invariant 1, Q11): every write to a client record or to its customer login (`users.update`, `users.delete`) holds that client's lock.** Not taking `_users_lock` keeps the lock order unchanged. |
| Q6 | **Flagged, Owner: changes the storage design ("`add` / `update` / `append`, no deletes").** How is a login deleted through the staged `ChainMap`? | **Tombstones:** `InMemoryStorage` gets a `deleted_users: set[UUID]` (used in a unit of work's staging area; always empty in committed storage). `InMemoryUserRepository.delete(user_id)` unstages the user if staged and adds its ID to that set; every read of the repository skips IDs in it; `InMemoryStorage.apply()` removes them from the committed users on commit, **after** the users' `update` (`pop(user_id, None)`, so it can't fail halfway). A failed unit of work drops the set with the rest of its staging area. Only users get a delete; the other stores stay as they are. Like any soft "deleted" flag in a hand-written unit of work, a tombstone only holds if nobody writes the row back later: `apply()` is an upsert, so lock invariant 1 (Q11) is what keeps a deleted login deleted. |
| Q7 | What happens to the deleted login's **idempotency records** (CR 12)? | **Kept.** They hold the user ID, the client-chosen key, a SHA-256 digest of the request, the transaction ID and an expiry: no name, no username. Nobody can authenticate as the deleted user ID any more, so they are unreachable; deleting them would need a second tombstone mechanism for no personal data. (The key is client-chosen text; the API docs already advise against personal data in it.) |
| Q8 | **Owner: beyond the CR's wording.** Anonymising **twice**? | **`409 client_anonymised`**, a new `ClientAnonymisedError` (the CR names only the `ACTIVE` case). Like closing twice (CR 14, `409 client_closed`): a repeated irreversible action is a request error, and the code tells the caller "already done", which `client_not_closed` would misstate. |
| Q9 | What does the endpoint return? | **`200 OK` with `ClientOut`** (`name: "Anonymised client"`, `status: "ANONYMISED"`), like the close endpoints (CR 14 Q1): nothing is created, and the new state is worth showing. |
| Q10 | What `details` does the `CLIENT_ANONYMISED` audit entry carry? | **`{"user_id": "<the deleted login's ID>"}`**, like `CLIENT_CREATED` and `CLIENT_CLOSED`: IDs only (CR 13 Q1). No count of redacted entries (the ledger itself shows them) and, of course, not the old name. |
| Q11 | Which locks? | **Only the client's lock** (after the usual existence check), enclosing the one unit of work and its commit. No account lock, no `_users_lock` (Q5); the global lock order (client, then accounts sorted) is unchanged. That is enough because of **two lock invariants, which later CRs must keep** (written into `architecture.md` Concurrency): **1.** Every write to a client record or to a customer's login (`clients.update`, `users.update`, `users.delete`) holds that client's lock. In memory, `apply()` is an upsert: a staged update committed after a delete would bring the deleted login (or the old name) back. **2.** No ledger entry is ever appended for a `CLOSED` account (`Account` checks its status inside the account lock), and no account is opened for a non-active client (`open_account`, under the client lock). So once `CLOSED` is committed, the client's ledger entries are final. Reasoning §5. |
| Q12 | A `CLOSED` client without a login? | **`RuntimeError`** (`500 internal_error`), like `close_client` (CR 14 Q10): `create_client` stores both in one unit of work and only `anonymise_client` deletes a login (in the same unit that sets `ANONYMISED`), so a closed client always has one. Never `UserNotFoundError` (it maps to 401). |
| Q13 | Check order? | ID guards (`TypeError`, both parameters), unknown client (`ClientNotFoundError`, before the lock), the client lock and unit of work, then `client.anonymise()` (`ClientAnonymisedError`, then `ClientNotClosedError`), *then* the login lookup (`RuntimeError`), then the writes. Over HTTP: token (401), role (403), path UUID (422), then `Bank`'s order. |
| Q14 | `Idempotency-Key` on the endpoint? | **No**, like the close endpoints (CR 14): a repeat is simply `409 client_anonymised`. |

## Design

### Layers and flow

No new layer, and **no change to the lock order**. Two changes to the storage contract are
stated here because they change `architecture.md` (Q1, Q6), and two lock invariants that were
true but unwritten become documented rules (Q11):

```
POST /clients/{id}/anonymise ─▶ routes/clients.py (require_admin on the router) ─▶ Bank.anonymise_client
    exists? (own uow) ─▶ [client lock ─▶ uow: Client.anonymise(); users.get_by_client;
        users.delete(login); transactions.redact_client_name(client, placeholder);
        clients.update(client); _audit(CLIENT_ANONYMISED)] ─▶ commit, unlock
```

- **Domain (sync):** `ClientStatus.ANONYMISED`, `ANONYMISED_CLIENT_NAME`, `Client.anonymise()`;
  two exceptions.
- **Repository (async):** `UserRepository.delete` (tombstones in memory, Q6) and
  `TransactionRepository.redact_client_name` (the one sanctioned ledger rewrite, Q1).
- **Service (async):** `Bank.anonymise_client`.
- **API:** one route, two error codes.

### What is erased, what is kept, and why

This is the heart of the CR, so it is one table. "Personal data" here means anything that
names or identifies a person directly (names, usernames, password hashes); an opaque random
UUID that leads only to anonymised records is kept on purpose (CR 13 plan review N7).

| Where | Field | After a hard close | Why |
| --- | --- | --- | --- |
| clients | `name` | **Replaced** by `"Anonymised client"` | The client's identity; the record itself (ID, status) stays so accounts and ledger entries still point at something. |
| clients | `id`, `status` | Kept; status `ANONYMISED` | Required by the CR (same IDs); the status makes the state visible. |
| users | the whole login (`username`, `password_hash`, role, `client_id`) | **Deleted** | The CR says the login is deleted. The username is personal data and the hash is a credential; neither has any use for a client who can never log in again. The username becomes free (Q4). |
| ledger | `client_name` snapshot on the client's own entries | **Redacted** to the placeholder (Q1, flagged) | A copy of the name, printed by every statement and `str(transaction)`. Not a financial fact. |
| ledger | ID, `account_id`, `client_id`, type, amount, timestamp, `balance_after`, `transfer_id` | Kept, unchanged | The financial record: "never delete", and the invariant balance == sum of the ledger. |
| ledger | `performed_by` | Kept | A user ID (for a customer's own operations, now the ID of a deleted login): pseudonymous, and needed to say who moved money. |
| ledger | `title` | Kept (Q2, flagged) | The payment reference, shared with the counterparty's entry. |
| ledger | other clients' entries (e.g. their `TRANSFER_IN` from this client) | Unchanged | Each entry's `client_name` is its *own* account owner's (CR 07), so no other entry holds this client's name. |
| accounts | all fields | Kept (already `CLOSED` at 0.00) | No personal data: ID, client ID, currency, balance, status. |
| audit log | all entries | Kept, unchanged (strictly append-only) | IDs and codes only (CR 13 Q1); `user_id` in `CLIENT_CREATED` / `CLIENT_CLOSED` now points at a deleted login, intended. |
| idempotency records | all | Kept (Q7) | No name or username; unreachable once the login is gone. |
| `Bank` lock registries | client and account IDs | Kept | IDs only, never removed (CR 06). |
| process memory, logs | stray copies | Out of scope | Everything is in memory; snapshots already handed to callers live until garbage-collected. No log line contains names (exception messages and `repr`s of storage hold IDs and counts only). |

### Domain

**`exceptions.py`**: two direct `BankingError` subclasses (the exact-class lookup in
`errors.py` and the completeness test keep working), messages with the ID only:

```python
class ClientNotClosedError(BankingError):
    """Only a closed client can be anonymised; this one is still active (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is not closed; close it before anonymising")
        self.client_id = client_id


class ClientAnonymisedError(BankingError):
    """The client is already anonymised; anonymising is irreversible and done once (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is already anonymised")
        self.client_id = client_id
```

Both are re-exported from `banking/__init__.py` and added to `__all__`; `tests/test_package.py`
pins `__all__` exactly, so it gains both names.

**`client.py`**:

```python
ANONYMISED_CLIENT_NAME: Final = "Anonymised client"
"""The name of every anonymised client (CR 15); the ledger's name snapshots get it too."""


class ClientStatus(StrEnum):
    """Lifecycle status of a client: ACTIVE, then CLOSED, then (optionally) ANONYMISED."""

    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"
    ANONYMISED = "ANONYMISED"


class Client:
    ...

    def anonymise(self) -> None:
        """Replace the name with ANONYMISED_CLIENT_NAME, for good (a hard close).

        Only a closed client can be anonymised. The old name is not kept anywhere: there is
        no way back. Bank deletes the login and redacts the ledger in the same unit of work.

        Raises:
            ClientAnonymisedError: If the client is already anonymised.
            ClientNotClosedError: If the client is not closed (still active).
        """
        if self._status is ClientStatus.ANONYMISED:
            raise ClientAnonymisedError(self.id)
        # `is not CLOSED`, not `is ACTIVE`: a status added later is refused too.
        if self._status is not ClientStatus.CLOSED:
            raise ClientNotClosedError(self.id)
        # Assigned directly, not through _validated_name: the constant is a valid name, and
        # rename() refuses a client that is not active.
        self._name = ANONYMISED_CLIENT_NAME
        self._status = ClientStatus.ANONYMISED
```

`rename()`, `close()` and `Account.open` already refuse an anonymised client with
`ClientClosedError` ("Client X is closed", true for an anonymised client); only the comments
that say "CR 15 adds ANONYMISED" are updated.

### Repositories

**`repositories.py`**: the two new methods, with the exception stated in the Protocol's own
docstring, where every future implementation will read it. The audit log's docstring is made
unambiguous, since "like the ledger" no longer means "never changes":

```python
class TransactionRepository(Protocol):
    """The ledger: append-only, with one exception.

    Entries are never deleted, and no field of an entry ever changes, except that a hard
    close (CR 15) redacts a client's name snapshots with redact_client_name(). There is
    deliberately no general update or delete.
    """

    ...

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        """Stage the client's entries with client_name replaced by placeholder.

        Only client_name changes: ID, account, type, amount, timestamp, balance_after,
        performed_by, transfer_id and title are kept, and no entry is added or removed.
        Entries that already show the placeholder are left alone; a client without
        entries stages nothing. Only a hard close calls it.

        Raises:
            TypeError: If client_id is not a UUID or placeholder is not a str.
        """
        ...


class UserRepository(Protocol):
    ...

    async def delete(self, user_id: UUID) -> None:
        """Stage the user's removal: no lookup in this unit of work finds it any more.

        Only a hard close (CR 15) deletes a login. Its username becomes free. Callers must
        serialise every write to this user (Bank: the client's lock): an update staged
        elsewhere and committed after the delete would restore the user.

        Raises:
            TypeError: If user_id is not a UUID.
            UserNotFoundError: If no user has this ID.
        """
        ...


class AuditLogRepository(Protocol):
    """The audit log: strictly append-only, no update or delete, ever (unlike the ledger,
    whose name snapshots a hard close redacts)."""
```

A database would do each new method in one statement (`UPDATE transactions SET client_name = ?
WHERE client_id = ?`, `DELETE FROM users WHERE id = ?`), which is why they take IDs rather than
objects.

**`in_memory/transaction_repository.py`**:

```python
import dataclasses

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        if not isinstance(client_id, UUID):
            raise TypeError(f"client_id must be a UUID, not {type(client_id).__name__}")
        if not isinstance(placeholder, str):
            raise TypeError(f"placeholder must be a str, not {type(placeholder).__name__}")
        # list(): a snapshot of the entries, because the loop writes into the view it reads.
        for entry in list(self._view.values()):
            if entry.client_id == client_id and entry.client_name != placeholder:
                # replace() builds a new frozen Transaction from every field of the old one
                # (the ID included) except the one named. Written to the staged layer, it
                # shadows the committed entry; apply() replaces that entry on commit.
                self._view[entry.id] = dataclasses.replace(entry, client_name=placeholder)
```

`dataclasses.replace` re-runs `__post_init__`, so the timestamp check still holds.
(`copy.replace()` does the same from Python 3.13; the project targets 3.12.) The class
docstring changes from "Append-only: there is deliberately no update or delete" to
"append-only, with one exception (redact_client_name)".

**Order is kept.** Statements sort by timestamp with a stable sort, so equal timestamps keep
the ledger dict's insertion order. `dict.update` on an existing key replaces the value but
keeps the key's position, and `ChainMap` builds its key order from the last map to the first,
so a staged key that shadows a committed one keeps the committed position. (Java's
`LinkedHashMap.put` on an existing key behaves the same.)

**`in_memory/user_repository.py`**: the constructor takes the tombstone set; every read goes
through two small helpers. The class docstring gains: *"A deleted user (CR 15) stays in the
committed map until commit, so every read must go through `_exists` or `_live_users`, which
skip this unit of work's tombstones."*

```python
    def __init__(
        self, *, committed: dict[UUID, User], staged: dict[UUID, User], deleted: set[UUID]
    ) -> None:
        self._view: Final = ChainMap(staged, committed)
        # The IDs this unit of work deletes (tombstones). A ChainMap can't delete a committed
        # entry (del reaches only the staged map), so every read skips these instead, and
        # InMemoryStorage.apply() removes them from the committed users on commit.
        self._deleted: Final = deleted

    def _exists(self, user_id: UUID) -> bool:
        return user_id in self._view and user_id not in self._deleted

    def _live_users(self) -> Iterator[User]:
        return (user for user_id, user in self._view.items() if user_id not in self._deleted)

    async def delete(self, user_id: UUID) -> None:
        if not isinstance(user_id, UUID):
            raise TypeError(f"user_id must be a UUID, not {type(user_id).__name__}")
        if not self._exists(user_id):
            raise UserNotFoundError(user_id)
        self._view.pop(user_id, None)  # ChainMap.pop touches only the staged map
        self._deleted.add(user_id)
```

`get` and `update` use `_exists` (`UserNotFoundError` for a deleted ID); `get_by_username`,
`get_by_client` and `add`'s username check iterate `_live_users()`, so a username deleted in
the same unit of work is free there too (read-your-writes). `add`'s *ID* check stays
`user.id in self._view`: an ID is never reused. `__repr__` becomes
`InMemoryUserRepository(users=<live>, staged=<n>, deleted=<n>)` (counts only).

The unstage (`self._view.pop`) is not needed for correctness as long as `apply()` removes
tombstones *after* the users' update: without it, the staged user is still removed at commit,
and every read skips the tombstone anyway. It keeps the staging area honest (no staged copy
of a user that won't exist) and makes the two rules independent: if either is dropped, the
other still keeps the user out. Its test can observe it only through the staged count in the
repository's `repr`.

**`in_memory/unit_of_work.py`**:

```python
@dataclass(frozen=True, slots=True, eq=False, repr=False)
class InMemoryStorage:
    ...
    # A staging area's pending user deletes (CR 15, tombstones). Always empty in the
    # committed storage: apply() turns them into removals and never copies the set.
    deleted_users: set[UUID] = field(default_factory=set)

    def apply(self, changes: "InMemoryStorage") -> None:
        ...
        self.users.update(changes.users)
        # After the update, not before: a user staged and deleted in the same block (if it
        # was ever left staged) must not be committed.
        for user_id in changes.deleted_users:
            # pop with a default, never del: apply() must not be able to fail halfway.
            self.users.pop(user_id, None)
        ...
```

`__aenter__` passes `deleted=staging.deleted_users` to `InMemoryUserRepository`. The storage
`__repr__` is unchanged (its counts already reflect removals). Nothing changes in
`__aexit__`: a failed block drops its staging area, tombstones included. `apply()`'s docstring
gains one line: it is an upsert, so writers of the same user must be serialised (Q11
invariant 1).

### Service

**`bank.py`**:

```python
    async def anonymise_client(self, client_id: UUID, *, performed_by: UUID) -> Client:
        """Hard close: erase a closed client's personal data, for good; return the client.

        The name becomes ANONYMISED_CLIENT_NAME and the status ANONYMISED, the login is
        deleted (its username becomes free), and the client's name snapshots in the ledger
        are redacted. Every ledger entry stays, with its IDs, amounts and balances. All of
        it, and a CLIENT_ANONYMISED audit entry, is stored in one unit of work.

        Holds the client's lock only: every write to a client or its login holds that lock,
        and a closed client's balances and ledger entries can no longer change, so no account
        lock is needed.

        Raises:
            TypeError: If client_id or performed_by is not a UUID.
            ValueError: If the clock does not return a UTC datetime (nothing is stored).
            ClientNotFoundError: If no client has this ID.
            ClientAnonymisedError: If the client is already anonymised.
            ClientNotClosedError: If the client is not closed.
            RuntimeError: If the closed client has no login: a broken invariant.
        """
        _require_uuid(client_id, "client_id")
        _require_uuid(performed_by, "performed_by")
        await self._require_client_exists(client_id)  # before the lock: no lock for unknown IDs
        async with self._client_lock_for(client_id), self._new_uow() as uow:
            client = await uow.clients.get(client_id)
            client.anonymise()  # may raise: nothing is staged yet, so nothing is logged
            user = await uow.users.get_by_client(client_id)
            if user is None:
                # create_client stores a client with its login, and only this method deletes
                # one, in the same unit that sets ANONYMISED: a bug, never a 401.
                raise RuntimeError(f"Client {client_id} has no login")
            await uow.users.delete(user.id)
            await uow.transactions.redact_client_name(client_id, placeholder=client.name)
            await uow.clients.update(client)
            await self._audit(
                uow,
                AuditAction.CLIENT_ANONYMISED,
                target_id=client_id,
                performed_by=performed_by,
                details={"user_id": str(user.id)},  # the deleted login's ID, never its username
            )
        return client
```

`placeholder=client.name` rather than the constant: one source, so the client and its ledger
can't disagree. The class docstring's admin-method list and "Closing (CR 14)" paragraph gain
`anonymise_client`, and the lock paragraph states invariant 1: "every write to a client or to
its customer login holds the client's lock".

### API

**`api/schemas/problems.py`**: `CLIENT_NOT_CLOSED = "client_not_closed"` and
`CLIENT_ANONYMISED = "client_anonymised"` under a `# Hard close (CR 15).` comment.

**`api/errors.py`**: both in `PROBLEM_TYPES` (`HTTPStatus.CONFLICT`, titles "Client not
closed" / "Client anonymised") and `DOMAIN_ERROR_CODES`.

**`api/routes/clients.py`**:

```python
@router.post(
    "/{client_id}/anonymise",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND,
        ErrorCode.CLIENT_NOT_CLOSED,
        ErrorCode.CLIENT_ANONYMISED,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def anonymise_client(client_id: UUID, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Hard close: erase a closed client's personal data; the ledger is kept. Irreversible."""
    return ClientOut.from_domain(await bank.anonymise_client(client_id, performed_by=admin.id))
```

`ClientOut.status` is the `ClientStatus` enum, so `ANONYMISED` appears in the OpenAPI enum with
no schema change. No new schema. `TransactionOut` never shows `client_name`, so over HTTP a
keyed replay after the hard close returns exactly the JSON it returned before; the redaction
is visible only in the domain test.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/exceptions.py` | **New:** `ClientNotClosedError`, `ClientAnonymisedError`. |
| `src/banking/__init__.py` | Re-export both and add them to `__all__`. |
| `src/banking/client.py` | `ANONYMISED_CLIENT_NAME`; `ClientStatus.ANONYMISED`; `Client.anonymise()`; docstrings/comments that said "CR 15 adds ANONYMISED". |
| `src/banking/repositories.py` | `TransactionRepository` docstring (the one exception) and `redact_client_name`; `UserRepository.delete` (with the "callers serialise writes" line); `AuditLogRepository` docstring: "strictly append-only ... (unlike the ledger, whose name snapshots a hard close redacts)"; `UserRepository.get_by_client` docstring drops "from CR 15" wording. |
| `src/banking/in_memory/transaction_repository.py` | `redact_client_name` with `dataclasses.replace`; class docstring ("append-only, with one exception"). |
| `src/banking/in_memory/user_repository.py` | `deleted` constructor argument, `_exists`, `_live_users`, `delete`; every read skips tombstones; `__repr__` adds `deleted=`; class docstring (reads must go through the helpers). |
| `src/banking/in_memory/unit_of_work.py` | `InMemoryStorage.deleted_users` (with its comment); `apply()` removes them after the users' update, and its docstring notes it is an upsert; `__aenter__` passes the set. |
| `src/banking/bank.py` | `anonymise_client`; class docstring (method lists, lock invariant 1). |
| `src/banking/api/schemas/problems.py` | Two `ErrorCode`s. |
| `src/banking/api/errors.py` | Two `PROBLEM_TYPES` and two `DOMAIN_ERROR_CODES` entries. |
| `src/banking/api/routes/clients.py` | `POST /{client_id}/anonymise`; module docstring. |
| `tests/test_exceptions.py` | Messages of both exceptions (ID only). |
| `tests/test_package.py` | `__all__` is pinned exactly (line 56): add `ClientAnonymisedError` and `ClientNotClosedError`. |
| `tests/test_client.py` | `anonymise` tests (Test plan). |
| `tests/in_memory/test_in_memory_transaction_repository.py` | `redact_client_name` tests. |
| `tests/in_memory/test_in_memory_user_repository.py` | `delete` tests; the direct constructor call (line 185) passes `deleted=set()`; repr assertion gains `deleted=0`. |
| `tests/in_memory/test_in_memory_unit_of_work.py` | Delete committed on exit (and the committed `storage.deleted_users` stays empty), discarded on error; redaction committed on exit, discarded on error; `apply` with an unknown tombstone is a no-op. |
| `tests/test_bank.py` | `anonymise_client` tests; fakes gain the new methods so they still satisfy the Protocols under mypy: `CrashingLedger.redact_client_name` (raises), `CountingLedger.redact_client_name` (ticks), `CrashingUsers.delete` (raises), `CountingUsers.delete` (ticks); `test_audit_log_holds_no_personal_data` arrangement extended (total 6); `test_rejected_admin_action_logs_nothing` gains the active-client case; `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind` gains `anonymise-client`. |
| `tests/api/test_api_clients.py` | Endpoint tests (Test plan). |
| `tests/api/test_api_main.py` | `ADMIN_ROUTES` gains `("POST", f"/api/v1/clients/{UNKNOWN_ID}/anonymise", None)`, id `anonymise-client`. |
| `tests/api/test_api_auth.py` | The anonymised login's 401 regression test and the "old token and old password fail after the username is registered again" test. |
| `tests/api/test_api_errors.py` | Parametrized mapping table gains both exceptions. |
| `docs/project/architecture.md` | Status line (CR 15 implemented; all v1.0.0 CRs implemented). Client bullet (`ANONYMISED`, `anonymise()`). Transaction bullet (`client_name` is redacted by a hard close). **Line 279** (User bullet): "username stays taken until CR 15 deletes the login" → a closed client's username stays taken until a hard close deletes the login, then it is free. **Line 424** split in two: the ledger is append-only with the one redaction exception; the audit log stays *strictly* append-only, no updates or deletes ever. Storage: users get a delete with tombstones (Q6), and the `ChainMap` paragraph. `Bank` bullet for `anonymise_client` (check order, client lock only). **Concurrency:** the two lock invariants of Q11, as rules for later CRs. Closing section: "Details (implemented, CR 15)" with the erased/kept table in short. Exception tree (replace the "(hard-close errors)" placeholder). **Line 896** (409 row): add `client_anonymised` (and drop "(CR 15)" after `client_not_closed`). Key design decisions: three rows (redaction, tombstones, titles kept). |
| `docs/project/api-errors.md` | `### \`client_not_closed\`` and `### \`client_anonymised\`` sections (a test checks the headings) and the 409 table. |
| `docs/python-guide/06-pythonic-practices.md` | §3: a short "changing a frozen record: `dataclasses.replace`" note with `redact_client_name` as the example (Java: a "wither" or `toBuilder()`). |
| `docs/python-guide/08-async.md` | The `ChainMap` paragraph: how CR 15 expresses a delete (a tombstone set that reads skip and `apply` processes after the update), why a tombstone needs every writer serialised, and replacing "That suits the append-only ledger" with the ledger's one redaction. |
| `docs/project/features/README.md` | Row 015 → `Done` **in the feature's commit** (the scribe's job, N7). |
| `docs/project/features/015-hard-close/plan.md` | This plan. |

No change to `scripts/release_guard.py`, `release-please-config.json`,
`.release-please-manifest.json`, `pyproject.toml`'s version or `CHANGELOG.md`.

## Implementation steps

Each step starts with the named failing test(s), then the smallest code to pass, then
`pytest`, `ruff check .`, `mypy`.

1. **Exceptions and codes.** Tests: `test_exceptions.py` message tests; the
   `test_api_errors.py` mapping rows (`client_not_closed`, `client_anonymised`, 409); the
   `test_package.py` `__all__` list with both new names. The existing completeness and
   docs-heading tests then fail until `ErrorCode`, `PROBLEM_TYPES`, `DOMAIN_ERROR_CODES` and
   the two `api-errors.md` sections exist. Add the re-exports and `__all__` entries.
2. **Domain.** Tests in `test_client.py` (Test plan, AC1/AC2/AC4 domain rows). Add
   `ANONYMISED_CLIENT_NAME`, `ClientStatus.ANONYMISED`, `Client.anonymise()`. Run mutations A
   to C.
3. **Ledger redaction.** Tests in `test_in_memory_transaction_repository.py` and the two
   unit-of-work tests for it. Add the Protocol method and docstrings (ledger and audit log),
   the in-memory method, and the `CrashingLedger` / `CountingLedger` methods (mypy fails on
   the fakes until then). Run mutations F to H and R.
4. **Login delete.** Tests in `test_in_memory_user_repository.py` and the unit-of-work tests
   for delete. Add `InMemoryStorage.deleted_users`, `apply()`, the repository changes and
   docstrings, the `__aenter__` wiring, and the `CrashingUsers` / `CountingUsers` methods. Run
   mutations I to K and S.
5. **`Bank.anonymise_client`, behaviour.** Tests: the Bank rows for AC1, AC2, AC3, the check
   order and the "no lock behind" parameter. Run mutations D, E, M, P.
6. **Atomicity and concurrency.** Tests: `test_anonymise_client_stores_nothing_when_any_write_fails[1..4]`
   (through `CountingUnitOfWork`), `test_anonymise_client_without_a_login_raises_runtime_error_and_stores_nothing`,
   `test_concurrent_anonymise_twice_anonymises_once` and
   `test_anonymise_client_racing_money_operations_on_its_closed_accounts` (both on
   `racing_bank`). Run mutations L, N, O.
7. **Privacy and audit.** Tests: `test_anonymise_client_leaves_no_personal_data_in_storage`,
   `test_anonymised_clients_username_can_be_registered_again`, the audit tests, and the
   extended `test_audit_log_holds_no_personal_data`. Run mutation T.
8. **API.** Tests in `test_api_clients.py`, `test_api_auth.py`, `test_api_main.py`. Add the
   route. Run mutation Q.
9. **Docs** (Changes by file), including the stale lines at `architecture.md` 279, 424 and 896.
10. **Mutation checks** (below, each with `PYTHONDONTWRITEBYTECODE=1`), then
    `pytest --cov=banking` (≥ 90 %), `ruff check .`, `ruff format --check .`, `mypy`.
11. **Release guard check.** The scribe sets row 015 to `Done` in the backlog as part of the
    feature's commit (as CR 14 did); before the owner approves that commit, run the check in
    "Release guard (V1_CR_COUNT)" below. Nothing is changed by it.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| AC1: `POST /clients/{id}/anonymise`, admin only; on an `ACTIVE` client → 409 `client_not_closed` | Domain: `test_anonymise_active_client_raises_client_not_closed_and_keeps_name`. Bank: `test_anonymise_active_client_raises_client_not_closed_and_changes_nothing` (name, status, login and ledger unchanged), `test_anonymise_unknown_client_raises_client_not_found`, `test_anonymise_client_with_string_id_raises_type_error` (both parameters), `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[anonymise-client]`. API: `test_anonymise_client_returns_200_with_the_anonymised_client`, `test_anonymise_active_client_returns_409_client_not_closed`, `test_anonymise_unknown_client_returns_404_client_not_found`, `test_anonymise_client_with_invalid_id_returns_422`, `test_admin_endpoint_called_by_customer_returns_403_forbidden[anonymise-client]` |
| AC2: name replaced by a fixed placeholder, login deleted, status `ANONYMISED` | Domain: `test_anonymise_closed_client_replaces_name_and_marks_it_anonymised`. Repository: `test_delete_hides_the_user_from_every_lookup` (parametrized: `get`, `get_by_username`, `get_by_client`, `update`), `test_delete_unknown_user_raises_user_not_found`, `test_delete_deleted_user_raises_user_not_found`, `test_delete_non_uuid_raises_type_error`, `test_delete_of_a_user_staged_in_this_block_unstages_it` (see Notes: asserts the repr counts), `test_username_of_user_deleted_in_this_block_is_free`, `test_repr_counts_live_staged_and_deleted_users`; unit of work: `test_deleted_user_is_gone_after_commit` (and `storage.deleted_users == set()`), `test_user_added_and_deleted_in_one_block_is_never_committed`, `test_delete_is_discarded_when_the_block_fails`, `test_apply_ignores_a_tombstone_for_an_unknown_user`. Bank: `test_anonymise_client_replaces_the_name_and_marks_it_anonymised` (via `get_client`, `list_clients`, `balances_report`), `test_anonymise_client_deletes_the_login` (`get_user` and `get_user_by_username` raise `UserNotFoundError`), `test_anonymised_clients_username_can_be_registered_again`, `test_anonymise_client_leaves_no_personal_data_in_storage` (generic sweep, see Notes). API: **`test_old_token_and_password_fail_after_the_username_is_registered_again`** (the case where "deleted" and "disabled" differ), `test_anonymised_clients_login_still_returns_401_like_a_wrong_password` (a regression test: anonymising keeps CR 14's 401 behaviour), `test_anonymised_clients_username_can_be_registered_again_over_http` |
| AC3: ledger kept under the same client and account IDs, never deleted (snapshots: Q1) | Repository: `test_redact_client_name_changes_only_the_name` (`after == dataclasses.replace(before, client_name=...)` for each entry, same IDs), `test_redact_client_name_leaves_other_clients_untouched`, `test_redact_client_name_includes_entries_staged_in_this_block`, `test_redact_client_name_without_entries_stages_nothing`, `test_redact_client_name_with_wrong_types_raises_type_error` (parametrized); unit of work: `test_redaction_is_committed_on_exit`, `test_redaction_is_discarded_when_the_block_fails`. Bank: `test_anonymise_client_keeps_every_ledger_entry` (same IDs in the same order per account; each entry equal to its old self but for `client_name`; the counterparty's `TRANSFER_IN` unchanged, title kept), `test_anonymise_client_keeps_the_ledger_invariant` (each account: balance == sum of `signed_amount`), `test_statement_of_anonymised_clients_account_shows_the_placeholder` (`str(statement)`), `test_keyed_retry_after_anonymise_replays_the_redacted_entry` (admin's keyed deposit before the close; same key after anonymising returns the same transaction ID, now with the placeholder), `test_anonymise_client_racing_money_operations_on_its_closed_accounts` (lock invariant 2). API: `test_anonymised_clients_statement_keeps_every_transaction` (same IDs, amounts, `balance_after`) |
| AC4: irreversible, and written to the audit log | Domain: `test_anonymise_twice_raises_client_anonymised`, `test_anonymised_client_cannot_be_renamed_or_closed` (parametrized `rename` / `close`, `ClientClosedError`), `test_open_account_for_anonymised_client_raises_client_closed`. Bank: `test_anonymise_client_twice_raises_client_anonymised_and_logs_nothing_more`, `test_anonymised_client_cannot_be_renamed_closed_or_get_an_account` (parametrized, `ClientClosedError`), `test_anonymise_client_logs_client_anonymised_with_the_deleted_login` (`target_id`, `performed_by`, `details == {"user_id": ...}`), `test_rejected_admin_action_logs_nothing[anonymise-active-client]`, `test_audit_log_holds_no_personal_data` (extended, total 6), `test_anonymise_client_stores_nothing_when_any_write_fails[1..4]`, `test_anonymise_client_without_a_login_raises_runtime_error_and_stores_nothing`, `test_concurrent_anonymise_twice_anonymises_once`. API: `test_anonymise_client_twice_returns_409_client_anonymised`, `test_anonymise_client_records_the_logged_in_admin` |

### Notes for the tests

- **Fail each write in turn.** A closed client with one USD account (opening deposit and
  payout in the ledger) writes 4 times: `users.delete`, `transactions.redact_client_name`
  (one call, one tick), `clients.update`, the audit append. For `fail_at` 1 to 4, through
  `CountingUnitOfWork`, assert: the client `CLOSED` with its old name, `get_user` still finds
  the login, both ledger entries still show the old name, and the audit total unchanged.
- **The race tests** use `racing_bank` (a yield before every commit), under
  `asyncio.timeout(1)` with `return_exceptions=True`:
  - *Twice:* two `anonymise_client` calls. With the client lock the second waits, then raises
    `ClientAnonymisedError`; exactly one `CLIENT_ANONYMISED` entry. Without the lock
    (mutation L) both read `CLOSED`, both delete the still-committed login, and two entries
    are logged.
  - *Lock invariant 2:* `anonymise_client` together with an admin deposit into the closed
    account and a transfer *into* it from another client's open account. Assert: both money
    operations raise `AccountClosedError`, the client is anonymised, and no committed ledger
    entry of the client shows the old name. It pins the assumption behind "client lock only":
    a future change that lets entries be appended to closed accounts fails it.
- **The no-login test** arranges a `CLOSED` client without a login through `new_uow`
  (`Client("Ann Smith")`, `client.close()`, `uow.clients.add(client)`), then asserts
  `RuntimeError` and that the client is still `CLOSED` with its name.
- **The privacy sweep is generic** (review S2): it checks the property, "the name is nowhere",
  not a list of fields, so a future field or store that copies the name fails it without
  anyone updating the test. Arrangement: a rename (so two names), a keyed deposit by the
  customer (an idempotency record), a transfer titled `"Rent"` to another client,
  `close_client` (a payout), then `anonymise_client`. Parametrized over `"Ann Smith"`,
  `"Ann Jones"` and `"ann.smith"`. It reads the committed `storage` fixture directly
  (white-box on purpose, like `repr(storage)` in CR 05):

  ```python
  stores = (
      storage.clients, storage.accounts, storage.transactions,
      storage.users, storage.idempotency, storage.audit_log,
  )
  stored_text = " ".join(repr(value) for store in stores for value in store.values())
  stored_text += " ".join(str(entry) for entry in storage.audit_log.values())

  assert personal not in stored_text
  ```

  `User.__repr__` includes the username, `Client.__repr__` the name and `Transaction`'s
  generated repr `client_name` and `title`, so nothing is lost by using `repr`.
- **The "deleted, not disabled" API test** (review S3): after CR 14 a closed login is already
  inactive, and an inactive and an unknown user give the same 401, so a plain "401 after
  anonymising" test would pass even if the delete were forgotten. Arrange: mint a token for
  the client's login (`bearer`), close and anonymise the client, then register a new client
  with the same username and a different password. Act and assert: `GET /api/v1/me` with the
  old token → 401; log in with the username and the *old* password → 401; with the new
  password → 200. Without the delete (mutation D) the registration itself fails with
  `409 username_taken`.
- **The unstage test** (review S5) can only observe the unstage through the staged count:
  `add(user)` then `delete(user.id)` in one block, then assert
  `repr(repository) == "InMemoryUserRepository(users=0, staged=0, deleted=1)"`. "Absent after
  commit" is a separate test (`test_user_added_and_deleted_in_one_block_is_never_committed`),
  which holds through either the unstage or `apply()`'s order alone.
- **Entity equality:** clients and users are compared by `id` and fields (copies, CR 04);
  ledger entries by `==` (frozen dataclasses), which is what makes "equal but for
  `client_name`" one assertion. Order is compared with lists of IDs (every test uses
  `fixed_clock`, so order is insertion order).

### Mutation checks

Apply each mutation alone, run the named test, confirm it fails, revert.

| # | Mutation | Must fail |
| --- | --- | --- |
| A | `Client.anonymise` without the `is not CLOSED` check | `test_anonymise_active_client_raises_client_not_closed_and_keeps_name` |
| B | `Client.anonymise` without the `ANONYMISED` check | `test_anonymise_twice_raises_client_anonymised` (gets `ClientNotClosedError`) |
| C | `Client.anonymise` doesn't assign `_name` | `test_anonymise_closed_client_replaces_name_and_marks_it_anonymised` |
| D | `anonymise_client` forgets `uow.users.delete(user.id)` | `test_anonymise_client_deletes_the_login`, `test_old_token_and_password_fail_after_the_username_is_registered_again` |
| E | `anonymise_client` forgets `redact_client_name` | `test_anonymise_client_keeps_every_ledger_entry`, `test_anonymise_client_leaves_no_personal_data_in_storage` |
| F | `redact_client_name` drops the `client_id` filter | `test_redact_client_name_leaves_other_clients_untouched` |
| G | `redact_client_name` builds `Transaction(...)` without `id=` (a fresh UUID) | `test_redact_client_name_changes_only_the_name` |
| H | `redact_client_name` writes to the committed map (`self._view.maps[1]`) | `test_redaction_is_discarded_when_the_block_fails` |
| I | `apply()` ignores `deleted_users` | `test_deleted_user_is_gone_after_commit` |
| J | `get_by_username` iterates `self._view.values()` (ignores tombstones) | `test_delete_hides_the_user_from_every_lookup[get_by_username]` |
| K | `add`'s username check iterates `self._view.values()` | `test_username_of_user_deleted_in_this_block_is_free` |
| L | `anonymise_client` without `self._client_lock_for(client_id)` | `test_concurrent_anonymise_twice_anonymises_once` |
| M | `_require_client_exists` removed from `anonymise_client` | `test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind[anonymise-client]` |
| N | The `_audit` call moved to its own unit of work after the block | `test_anonymise_client_stores_nothing_when_any_write_fails[4]` |
| O | Each write in its own `async with self._new_uow()` | `test_anonymise_client_stores_nothing_when_any_write_fails` (some `fail_at`) |
| P | Login lookup moved before `client.anonymise()` | `test_anonymise_client_twice_raises_client_anonymised_and_logs_nothing_more` (gets `RuntimeError`) |
| Q | `ClientNotClosedError` mapped to `ErrorCode.CLIENT_CLOSED` | `test_anonymise_active_client_returns_409_client_not_closed` |
| R | `redact_client_name` iterates `self._view.maps[1].values()` (committed only) | `test_redact_client_name_includes_entries_staged_in_this_block` |
| S | `get_by_client` iterates `self._view.values()` (ignores tombstones) | `test_delete_hides_the_user_from_every_lookup[get_by_client]` |
| T | The audit `details` lose `user_id` (`details={}`) | `test_anonymise_client_logs_client_anonymised_with_the_deleted_login` |
| U | `delete` without the unstage (`self._view.pop`) | `test_delete_of_a_user_staged_in_this_block_unstages_it` (repr shows `staged=1`) |

### Release guard (V1_CR_COUNT)

CR 15 is the last v1.0.0 CR. `scripts/release_guard.py` counts `Done` rows in
`docs/project/features/README.md` against `V1_CR_COUNT = 15` and checks that the inbox holds no
CR (only `README.md` today). **This CR does not change `V1_CR_COUNT`**, and adds no
`Release-As` footer, `release-as` entry or 1.x version anywhere: releasing 1.0.0 is the
owner's decision, in a later step. (Once row 015 is `Done`, a `Release-As: 1.0.0` would pass
the guard; that is exactly why this plan adds none.)

Row 015 must say `Done` **in the feature's own commit** (CR 14 did the same), so the scribe sets
it before the commit and the check runs then (step 11):

```bash
python scripts/release_guard.py
# expected: "Release guard passed: ..." (nothing asks for 1.0.0, so it passes either way)
python -c "import sys; sys.path.insert(0, 'scripts'); from release_guard import v1_unfinished; print(v1_unfinished())"
# expected: []  (001-015 Done = 15 >= V1_CR_COUNT; 016 Dropped counts as finished, not as Done;
#                inbox empty)
```

Before row 015 is `Done`, the second command lists `1 feature(s) in the backlog are not Done`
and `only 14 of 15`; that is the expected state during implementation. If it reports
anything else after `Done` (for example a CR left in the inbox), stop and tell the owner;
never edit `V1_CR_COUNT` to make it pass.

## Standards that apply

- [06 §2 properties](../../../python-guide/06-pythonic-practices.md): `name` and `status` stay
  read-only, changed only by a domain verb (`anonymise()`).
- [06 §3 data classes](../../../python-guide/06-pythonic-practices.md): `dataclasses.replace`
  on a frozen record (new note).
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md): flat hierarchy, ID-only
  messages, `RuntimeError` for a broken invariant.
- [07 testing](../../../python-guide/07-testing.md): hand-written fakes through the unit-of-work
  factory, fail each write in turn, `racing_bank` for the races, parametrize over copy-paste,
  a test that fails without the behaviour (S3), a property-based privacy check (S2).
- [08 async](../../../python-guide/08-async.md): one unit of work per operation, the lock
  encloses the commit, existence check before the lock, a lock protects an invariant (Q11),
  the `ChainMap` overlay (and its delete limit).
- [09 FastAPI](../../../python-guide/09-fastapi.md): a thin route, errors mapped centrally,
  role checked by the router.

## Reasoning: why this approach

**1. Start from an inventory, not from the endpoint.** "Erase personal data" is only as good as
the list of places that hold it, so the Design section begins with the erased/kept table.
Earlier CRs did most of the work by keeping personal data *out* of stores that can't forget:
the audit log has IDs only (CR 13), idempotency records keep a digest and an ID (CR 12),
`TransactionOut` hides `client_name` (CR 10), error messages never echo a name (CR 02).
What is left holds the name in exactly three kinds of place: the client record, the login,
and the ledger's snapshots. The privacy test then checks the *property* over every stored
value, so the inventory can't silently go out of date (S2).

**2. Why the ledger's name snapshots are redacted (Q1, the flagged change).** The CR's
motivation is "personal data must be removable, but financial records can never be deleted".
Those two halves collide in exactly one field: `Transaction.client_name`, a copy of the name
taken "for humans" (CR 03) so a statement reads well after a rename. If it stays, the hard
close erases the name from the client record while every statement, `str(transaction)` and
`repr` keeps printing it, so the erasure would be cosmetic. If the whole entry were rewritten
or removed, the financial record would suffer. So the plan separates *what the ledger
guarantees* from *what it happens to store*:

- The ledger's promise is financial integrity: an entry, once written, is never removed, and
  its amount, balance, time, type, account and the IDs that link it never change. That is what
  keeps "balance == sum of the ledger" and every past statement's totals true. Redaction keeps
  all of it, and the order of entries too; the tests compare each entry to its old self field
  by field.
- The snapshot is a display copy of personal data. Replacing it changes no number, no order,
  no link.

So "append-only" becomes "append-only, with one exception", stated in the Protocol's
docstring, in `architecture.md`, and enforced by the shape of the API: there is still no
general `update` or `delete` on the ledger, only `redact_client_name`, which *cannot* touch a
money field because it receives no transaction. The audit log keeps the strict rule, and its
docstring now says so explicitly instead of "like the ledger". This is the usual compromise in
systems that must both retain financial records and honour erasure: keep the record,
pseudonymise the identifying fields. It is flagged because it changes a sentence the owner
agreed to ("no updates or deletes, ever"), and the fallback (keep the snapshots) is one line in
`Bank`.

**3. Why a narrow repository method, not a general `update(transaction)` or a domain
"redacted copy" method.** A general update would reopen the ledger to any change, and every
future reader would have to check that only names change. A narrow method makes the rule
structural, the way `__slots__` made "no history on `Account`" structural in CR 03. It also
maps onto one database statement (`UPDATE ... SET client_name = ? WHERE client_id = ?`), and
needs no per-account loop in `Bank`. `Bank` still decides *when* (only inside a hard close)
and *what* the placeholder is (`client.name` after `anonymise()`, so the client and its ledger
can't disagree). The `placeholder` parameter is a deliberate trade-off (review N1): it accepts
any string, so a careless later caller could use it as a "ledger rename"; a parameterless
`anonymise_client_entries(client_id)` would rule that out. The plan keeps the parameter
because it keeps the repository free of a domain constant and lets its unit tests use any
value, and guards misuse with the docstring ("Only a hard close calls it") and the name
"redact". See Alternatives.

**4. Why the login is really deleted, with tombstones (Q6).** The CR says "deleted", and a
disabled login keeps a username (personal data) and a password hash (a credential) for no
purpose. The obstacle is CR 04's `ChainMap(staged, committed)`: writes reach only the staged
map, so "delete a committed entry" has no direct expression, and a delete must still be
discarded if the unit of work fails. A set of deleted IDs in the staging area does both: reads
skip them (read-your-writes), `apply()` turns them into removals on commit (no `await`, no
error possible, so a commit stays all-or-nothing), and a failed block simply forgets the set.
In Java terms it is the "deleted" flag a hand-written unit of work keeps in its change set,
flushed at commit, and it shares that pattern's weakness: it only works if nobody writes the
row back. `apply()` is an upsert, so a stale `users.update` staged by another unit of work and
committed after the delete would restore the login (the review reproduced this with two raw
units of work; no code path does it today). A database would do better (its `UPDATE` would
match 0 rows); here the protection is lock invariant 1 (§5). A sentinel value
(`staged[user_id] = None`) would do the same as the set with fewer lines but would widen the
committed dict's type to `dict[UUID, User | None]` everywhere, which mypy would then make
every reader handle. Only the user store gets a delete: nothing else is ever deleted.

**5. Why only the client lock (Q11), and not `_users_lock` (Q5).** A lock protects an
invariant, not a method (CR 11). Three invariants are touched, and the first two become written
rules that later CRs must keep:

- *The client's record and its customer login* (**lock invariant 1**): every write to either
  (`rename_client`, `close_client`, `anonymise_client`, and any future password change,
  re-activation or "unlock user") holds the client's lock, which encloses the commit. That
  serialises two concurrent hard closes, a hard close racing a rename (the race test proves
  it), and, because of the upsert, it is what keeps a deleted login deleted and an erased name
  erased. Admin logins have no client and are never deleted, so they are outside this rule.
- *The ledger entries of this client* (**lock invariant 2**): a read-redact-write. Who else
  could write them? A new entry for this client needs an open account (deposit, withdrawal,
  transfer in or out) or an active client (`close_client`'s payouts). `close_client` closed
  every account under every account lock and committed before `anonymise_client` can read
  `CLOSED`; `Account` refuses every operation on a closed account inside the account lock; and
  `open_account` (under the client lock) refuses a closed client. So once `CLOSED` is
  committed, the set of this client's entries is final and nobody writes them concurrently: no
  account lock is needed. Other clients' entries are untouched; a commit writes only the
  redacted keys, so their concurrent appends are not lost. A race test pins this.
- *Unique usernames:* a delete can only remove a username, never create a duplicate. A
  `create_client` racing it reads either before the commit (taken: `UsernameTakenError`, nothing
  stored) or after (free: stored). Both are correct, so `_users_lock` would protect nothing
  here, and leaving it out keeps the lock order exactly as CR 14 left it (client, then
  accounts; `_users_lock` always alone).

**6. One unit of work, writes last, check order.** Like every admin action since CR 13: all
checks first (`client.anonymise()` raises before anything is staged), then the writes, then the
audit entry, in one block, so the hard close and its log entry are stored together or not at
all. The status check runs before the login lookup on purpose: an already anonymised client has
no login, and must get `409 client_anonymised`, not the `RuntimeError` meant for a broken
invariant (CR 14 made the same choice for `close_client`).

**7. Python notes for a Java reader.**

- `dataclasses.replace(entry, client_name=...)` is Python's built-in "wither": it copies every
  field of a frozen dataclass into a new instance except the ones named, and re-runs
  `__post_init__`. No builder, no copy constructor. Because `id` is an ordinary field with a
  default factory, `replace` copies it rather than drawing a new UUID; mutation G proves a test
  would notice otherwise. It behaves the same on 3.12 to 3.14 (the CI matrix).
- `ChainMap.pop` and `del` act only on the first map. That is why tombstones exist, and also
  why the redaction works with no extra machinery: writing a key that exists in the committed
  map just shadows it in the staged map, and `dict.update` in `apply()` replaces it while
  keeping the key's position (dicts keep insertion order since Python 3.7, like
  `LinkedHashMap`).
- `if self._status is not ClientStatus.CLOSED` rather than `is ClientStatus.ACTIVE`:
  enumerate what is allowed, so a status added later is refused by default (CR 14's idiom).
- `list(self._view.values())` before writing into the view: never mutate a mapping while
  iterating it. (A `ChainMap` happens to snapshot its keys when iteration starts, but code
  shouldn't rely on that.)

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| **Keep the ledger's `client_name` snapshots** (strictly append-only) | No architecture change; no new ledger method | The name survives in every statement and `str(transaction)`; the hard close erases it from one place out of two | The CR's motivation; offered as the owner's fallback (Q1) |
| Mask the name at read time (statements look up the client's status) | Storage stays untouched | The name is still stored, so nothing is erased; every reader must remember to mask | Not an erasure |
| Stop storing names in the ledger; look the name up by `client_id` when printing | No snapshot to erase, ever | Reverses CR 03's decision (a statement shows the name *at that time*, after renames); changes `Transaction`, `Account` operations, `Statement` and many tests in the last CR | Far too large for this CR; a redesign the owner didn't ask for |
| Crypto-shredding (encrypt names per client, delete the key) | Ledger bytes never change | Key management and a crypto dependency; an in-memory study project | Already rejected in CR 13 for the same reasons |
| General `TransactionRepository.update(transaction)` | Reusable | Opens the ledger to any change; review must check every caller | §3 |
| `anonymise_client_entries(client_id)` with the repository writing `ANONYMISED_CLIENT_NAME` itself (review N1) | Can't be misused as a general ledger rename | The repository imports a domain constant; unit tests can't use other values; the same narrowness is already given by "only `client_name`, only by client ID" | A trade-off, chosen on purpose (§3); easy to switch later |
| Redact in `Bank`: list each account's entries, build copies, call a per-entry write | Policy in the service | Needs a per-entry ledger write (again a general update) and a loop over accounts | §3 |
| Keep the login, disabled, with its username replaced by a random one | No delete in storage | `username` is `Final`; leaves a dead credential (hash) behind; contradicts "login is deleted" | CR wording; personal data minimisation |
| Tombstone as a `None` value in the staged dict | Fewer lines | Widens the users dict's type to `User \| None` for every reader | §4 |
| `apply(changes, *, deleted_users=...)` instead of a field on `InMemoryStorage` (review N5) | No field that is meaningful on staging only | Two arguments to keep in step; `__aexit__` has to carry a second object | The field, with a comment and a test that it stays empty when committed |
| Make `apply()` refuse an update of a deleted user (version check) | Catches a stale write in storage | Needs per-user versions or a committed "deleted" set kept forever; the in-memory store isn't a database | Lock invariant 1 instead (§4, §5) |
| Take `_users_lock` around the delete (CR 11 note) | Follows the note literally | Protects no invariant; adds an ordering (client → users) to the lock graph | §5, Q5 |
| Take every account lock too, like `close_client` | Obviously safe | Not needed (§5, invariant 2, with a race test); more locks for no invariant | §5 |
| Anonymising twice is a no-op `200` | Idempotent for retries | Inconsistent with closing twice (409); would log a second entry or need a special case | Q8 |
| `match self._status:` with `assert_never` in `anonymise()` | Exhaustiveness checked by mypy | An unreachable `assert_never` branch; the `is not CLOSED` form already refuses new statuses | Simpler code |
| Delete the deleted user's idempotency records | Fewer orphans | A second tombstone mechanism; the records hold no personal data | Q7 |

## Risks

- **The ledger is no longer strictly append-only** (Q1). Guarded by: the narrow method (no
  money field can be passed), the field-by-field equality test, the ledger-invariant test, and
  the Protocol docstrings and `architecture.md` stating the one exception (and the audit log's
  strictness). If the owner rejects Q1, the change is local (one call, one method, its tests).
- **A stale user or client write could undo the erasure.** `apply()` is an upsert, so a
  `users.update` (or `clients.update`) staged before the hard close and committed after it
  would restore the login (or the name). Not reachable today: every such write holds the
  client's lock (lock invariant 1). Written into Q11, `UserRepository.delete`'s docstring,
  `apply()`'s docstring and `architecture.md` Concurrency, so a later CR that adds a user
  write (password change, re-activation) sees the rule.
- **Titles may contain personal data** and are kept (Q2). Documented as a known limit in
  `architecture.md`; a later CR could add title redaction if the owner wants it.
- **The placeholder is a valid name for an active client** (review N2). An admin could create
  or rename a live client to `"Anonymised client"`, and a report would show two such rows, only
  one really anonymised. `status` is the truth, and the redaction's skip condition
  (`client_name != placeholder`) stays harmless. Reserving the name is a one-line check in
  `_validated_name` the owner may want later; not done here (not in the CR).
- **A redacted entry replaces a frozen object other code may still hold.** `Transaction` is
  not copied by the repository (CR 04), so a `Statement` built before the hard close keeps the
  old object. It is a snapshot taken earlier, in memory only; nothing persists it.
- **Read-committed in-memory reads.** A statement read racing the hard close sees either all
  old or all new names, because a commit is a few `dict.update` / `pop` calls with no `await`
  (the same argument as CR 08; the review's prototype race confirmed no mix).
- **Tombstones are easy to forget in a new read method.** Every read in
  `InMemoryUserRepository` goes through `_exists` / `_live_users` (class docstring);
  mutations J, K and S prove the tests notice if one doesn't.
- **The actor snapshot (CR 14 Reasoning §11).** Deleting a login is a new way for a user to
  disappear while a request holding it is in flight. It adds no risk: only a `CLOSED` client's
  login is deleted, it was already inactive, and all its accounts are closed, so any operation
  that passed the pre-lock check meets `AccountClosedError` inside the lock.
- **Freed usernames** could let a new customer register a former customer's username. Accepted
  (Q4): tokens carry user IDs, and the old login no longer exists; the S3 API test proves the
  old token and password fail and the new password works.
- **The release guard** fails a 1.0.0 request until row 015 is `Done`; this CR asks for no
  1.0.0, so CI's guard passes throughout (step 11).

### Notes for later CRs (not acted on here)

- **Any new write to a client or a customer login** (password change, re-activation, "unlock
  user") must hold the client's lock (lock invariant 1); any change that lets entries be
  appended to closed accounts breaks lock invariant 2 and the race test.
- **Automatic hard close after a retention period** (later list): call
  `Bank.anonymise_client` from a scheduled task, with a system actor for `performed_by`
  (there is none today: CR 11 removed `SYSTEM_USER_ID`).
- **A database adapter** (dropped from 1.0.0) would implement `redact_client_name` as one
  `UPDATE` and `delete` as one `DELETE`; backups would need their own erasure policy.
- **Title redaction** (Q2) and **reserving the placeholder name** (Risks), if the owner wants
  them.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying the CR 15 notes of CR 04 (ledger snapshots, `ChainMap` delete limit), CR 08 (statements and `repr`s show snapshots), CR 11 (login delete, username reuse, `_users_lock`), CR 12 (records hold no personal data; replay reads the ledger), CR 13 (audit log IDs only; dangling `user_id` intended) and CR 14 (client lock only, `anonymise()` requires `CLOSED`, status before login lookup). Q1 (ledger redaction: changes the agreed design), Q2 (titles kept), Q5 (departs from the CR 11 note) and Q6 (a delete in storage) are flagged; Q8 goes beyond the CR's wording. Adds the `V1_CR_COUNT` verification without changing it. CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes, no Must fix) | **S1:** two lock invariants written down (every client/login write holds the client lock, because `apply()` is an upsert; no entry is appended for a closed account) in Q5, Q6, Q11, Reasoning §4/§5, Risks, the `UserRepository.delete` and `apply()` docstrings, the `Bank` docstring, `architecture.md` Concurrency and a later-CR note; new race test `test_anonymise_client_racing_money_operations_on_its_closed_accounts` (N6). **S2:** the privacy sweep `repr()`s every value of every committed store plus `str()` of audit entries (snippet in Notes). **S3:** new `test_old_token_and_password_fail_after_the_username_is_registered_again`; the old 401 test renamed as a regression test; the token-only test dropped. **S4:** `AuditLogRepository` docstring ("strictly append-only, unlike the ledger"), `InMemoryUserRepository` class docstring, `get_by_client` docstring, `architecture.md` lines 279, 424 (ledger and audit log split; audit log stays strict) and 896 (`client_anonymised`) in Changes by file and step 9; `test_package.py` is a definite step-1 change. **S5:** mutations R, S, T (and U for the unstage); the unstage test asserts the repr counts, with a separate "never committed" test; `apply()` removes tombstones after the update, with a comment. **Nice to know:** N1 the `placeholder` trade-off in Reasoning §3 and Alternatives; N2 the placeholder-name risk; N3 order kept (Design, Reasoning §7, order asserted in the ledger test); N4 a replay's JSON is unchanged (Design, API); N5 comment and an empty-set assertion, Alternatives row; N6 applied; N7 row 015 says `Done` in the feature's commit (step 11, Changes by file, Release guard); N8 noted. Q1, Q2, Q5, Q6 and Q8 stay with the owner, defaults kept. Design otherwise unchanged. |
