# 8. Async programming with asyncio

This page is for developers who know the theory of asynchronous programming but haven't
written much of it. It is also the **async standard for this repository**: the banking system
uses async on purpose, as a worked example (see [architecture](../project/architecture.md)).

---

## 1. The mental model

Python's `asyncio` is **single-threaded cooperative concurrency**:

- One thread runs an **event loop**.
- The loop runs one **coroutine** at a time, until that coroutine hits an `await` on something
  that isn't ready yet (a network reply, a timer, a lock).
- At that `await`, the coroutine **pauses** and hands control back to the loop, which runs
  another coroutine that is ready.
- Nothing else can interrupt a coroutine between two `await`s. That is the big difference
  from threads.

So async helps when your program spends time **waiting** (I/O: network, databases, files,
timers). It does **not** make CPU-heavy code faster; for that you need processes
(`concurrent.futures.ProcessPoolExecutor`) or, in 3.13+, the experimental free-threaded build.

| Java | Python asyncio |
| --- | --- |
| `CompletableFuture<T>` | Coroutine / `asyncio.Task` |
| `thenApply(...)` chains | Plain sequential code with `await` |
| `ExecutorService` thread pool | Event loop (one thread) |
| `CompletableFuture.allOf(...)` | `asyncio.gather(...)` / `asyncio.TaskGroup` |
| `synchronized` / `ReentrantLock` | `asyncio.Lock` (not reentrant) |
| Virtual threads (Loom) | Closest relative, but async in Python is explicit: you must write `await` |

---

## 2. Syntax: `async def` and `await`

```python
import asyncio

async def fetch_balance(client_id: int) -> int:   # a coroutine function
    await asyncio.sleep(0.1)                       # pretend I/O; yields to the loop
    return 100

async def main() -> None:
    balance = await fetch_balance(1)               # run it and wait for the result
    print(balance)

asyncio.run(main())                                # start the loop, run main(), close the loop
```

Key facts:

- Calling `fetch_balance(1)` does **not** run it. It returns a *coroutine object*. Only
  `await` (or wrapping it in a task) runs it.
- `await` is only allowed inside `async def`.
- `asyncio.run()` is the one entry point of a program. Call it once, at the top level.
- An `async def` function "colours" its callers: whoever calls it must also be async (or call
  `asyncio.run`). This is why you decide on async at the **edges** of a design, not halfway in.

**DON'T** forget the `await`:

```python
# DON'T: creates a coroutine and throws it away. Nothing happens.
# Python warns "coroutine 'deposit' was never awaited"; mypy and ruff can catch it too.
bank.deposit(account_id, money, actor=user)

# DO
await bank.deposit(account_id, money, actor=user)
```

### `await` inside comprehensions

`await` works inside a **list** comprehension in an `async def`
([PEP 530](https://peps.python.org/pep-0530/)). `Bank.balances_report`
([`bank.py`](../../src/banking/bank.py), CR 08) loads each client's accounts that way:

```python
entries = [
    ClientBalances(client=client, accounts=tuple(await uow.accounts.list_by_client(client.id)))
    for client in clients
]
```

The same expression as a **generator** is a trap. A generator expression that contains `await`
becomes an *asynchronous* generator, which `tuple()` (or `list()`, `sum()`) can't iterate:

```python
# DON'T: mypy reports [arg-type]; at runtime TypeError: 'async_generator' object is not iterable
entries = tuple(ClientBalances(..., accounts=tuple(await ...)) for client in clients)
```

When the *source* itself is an async iterator, use `async for` in the comprehension:
`[x async for x in agen]`.

The awaits run **one after the other**, not with `asyncio.gather`, on purpose: the in-memory
calls never wait, so there is nothing to overlap, and a real database session (one connection)
does not allow concurrent queries on it anyway. It all runs inside **one** unit of work, so the
report is one consistent read; calling `list_clients()` and then `list_accounts()` per client
would open N+1 separate ones.

---

## 3. Running things concurrently

Sequential `await`s run one after another, so total time is the sum:

```python
a = await fetch_balance(1)   # 0.1 s
b = await fetch_balance(2)   # another 0.1 s
```

To overlap the waiting, start them together.

### `asyncio.TaskGroup` (preferred, Python 3.11+)

```python
async def main() -> None:
    async with asyncio.TaskGroup() as tg:
        task_a = tg.create_task(fetch_balance(1))
        task_b = tg.create_task(fetch_balance(2))
    # leaving the block waits for all tasks: total ≈ 0.1 s
    print(task_a.result(), task_b.result())
```

If one task fails, the group **cancels the others** and raises an `ExceptionGroup`. This is
"structured concurrency": no task can outlive the block that created it.

### `asyncio.gather`

```python
a, b = await asyncio.gather(fetch_balance(1), fetch_balance(2))
```

Shorter and returns results in order, but on failure the other tasks keep running unless you
handle it. **DO** prefer `TaskGroup` in new code; `gather` is fine for simple fan-out where
you want the results as a list.

### Handling `ExceptionGroup`

```python
try:
    async with asyncio.TaskGroup() as tg:
        ...
except* InsufficientFundsError as eg:      # note the star: except*
    for err in eg.exceptions:
        print(f"Declined: {err}")
```

### Tasks vs coroutines

- A **coroutine** is the paused function object. It does nothing until awaited.
- A **task** (`tg.create_task(...)` or `asyncio.create_task(...)`) is a coroutine scheduled on
  the loop. It starts running at the next `await`, in the background.

**DON'T** call `asyncio.create_task(...)` and forget about the result. The loop keeps only a
weak reference, so an unreferenced task can be garbage-collected mid-run, and its exceptions
are lost. Use a `TaskGroup`, or keep a reference and await it.

---

## 4. Timeouts and cancellation

```python
async with asyncio.timeout(2):            # Python 3.11+
    balance = await repository.get(client_id)
```

On timeout, the inner code is **cancelled** (a `CancelledError` is raised inside it at its
current `await`) and the `async with` raises `TimeoutError`.

**DO** let `CancelledError` propagate. If you catch it for cleanup, re-raise it.
**DON'T** swallow cancellation. `CancelledError` derives from `BaseException`, so
`except Exception:` correctly lets it through, but a bare `except:` or
`except BaseException:` that doesn't re-raise breaks timeouts and `TaskGroup` shutdown.

---

## 5. Shared state and locks

"Single-threaded" doesn't mean "no race conditions". Any `await` is a point where another
coroutine can run and change shared state:

The examples use the real storage API from CR 04: a unit of work per operation (section 7),
whose repositories hand out copies.

```python
# DON'T: read-check-write across awaits, without a lock
async def withdraw(self, account_id: UUID, money: Money, *, performed_by: UUID) -> Transaction:
    async with self._new_uow() as uow:
        account = await uow.accounts.get(account_id)       # each call loads its own copy
        client = await uow.clients.get(account.client_id)  # <- another withdrawal can run here
        transaction = account.withdraw(
            money, client=client, performed_by=performed_by, clock=self._clock
        )                                                  # checked against a stale balance
        await uow.accounts.update(account)
        await uow.transactions.append(transaction)
    # last commit wins: 120.00 paid out, balance says 40.00
    return transaction
```

With 100.00 in the account, two concurrent withdrawals of 60.00 both pass the check against
100.00 and both commit 40.00. The balance never goes negative, but one withdrawal is silently
overwritten: a **lost update**. The unit of work makes each operation all-or-nothing, but it
doesn't stop two operations from overwriting each other; that is the lock's job.

```python
# DO: guard the whole read-check-write sequence with an asyncio.Lock
async def withdraw(self, account_id: UUID, money: Money, *, performed_by: UUID) -> Transaction:
    async with (
        self._lock_for(account_id),              # outer: entered first, released last...
        self._new_uow() as uow,                  # inner: commits when the block exits
    ):
        account = await uow.accounts.get(account_id)
        client = await uow.clients.get(account.client_id)
        transaction = account.withdraw(          # domain method validates and raises
            money, client=client, performed_by=performed_by, clock=self._clock
        )
        await uow.accounts.update(account)
        await uow.transactions.append(transaction)
    # ...so the lock is released only after the commit
    return transaction
```

The real code is `Bank._change_balance` in [`bank.py`](../../src/banking/bank.py) (CR 06), which
`deposit` and `withdraw` share. One `async with` with two managers is the same as nesting them;
the first one listed is the outer one, so it is released last (Java's try-with-resources also
closes in reverse order). That order is the point: listed the other way round, the lock would be
released before the commit, and the next waiter could read the old balance.

- **DO** use `asyncio.Lock`, never `threading.Lock`, in async code (a threading lock blocks
  the entire loop).
- **DO** keep critical sections short; don't do unrelated waiting while holding a lock.
- Code *between* two awaits is atomic with respect to other coroutines. Pure synchronous
  logic (like `Account.withdraw`) is therefore safe once you hold the lock.

**One lock per account: the registry.** `Bank` keeps
`self._locks = defaultdict(asyncio.Lock)` and reads it through `_lock_for(account_id)`, which is
just `return self._locks[account_id]`. A missing key makes `defaultdict` call `asyncio.Lock()`, so
each account gets its lock the first time it is used. Java developers reach for
`ConcurrentHashMap.computeIfAbsent` here; it isn't needed, because there is no `await` between
"not there" and "inserted", so no other task can run in between.

**DON'T** let untrusted keys create entries in a registry that never shrinks. The locks are never
removed (removing one that a waiting task still holds would be a bug), so a lock for every random
ID an HTTP caller sends would grow memory without limit. `Bank` therefore checks that the account
exists, and that the caller may operate it, in its own short unit of work, *before* it takes the
lock (`_require_accessible` in [`bank.py`](../../src/banking/bank.py)). That check-then-act is
safe because accounts are never deleted and their owner never changes: neither fact can turn
false before the lock is held. One fact it checks *can* change since CR 14, the user's
`is_active`; it stays safe because the only deactivation, closing a client, closes all of that
client's accounts under their locks in the same commit, so an operation that passed the check
then fails inside the lock with `AccountClosedError`. A check before a lock is only as good as
the reasoning about what can change in between; write that reasoning down next to it.

**DON'T** re-acquire a lock you already hold. `asyncio.Lock` is **not reentrant** (unlike Java's
`ReentrantLock` or `synchronized`): a task that holds an account's lock and calls another method
that takes the same lock waits for itself forever. Inside a locked block, call the synchronous
`Account` methods directly, never `self.deposit` / `self.withdraw`.

**Two locks: always in the same order.** A transfer changes two accounts, so it must hold both
accounts' locks. Taking them in the order the caller names them looks harmless:

```python
# DON'T: take the two locks in request order
async with (
    self._lock_for(from_account_id),
    self._lock_for(to_account_id),
    self._new_uow() as uow,
):
    ...
```

Run A→B and B→A transfers concurrently and this deadlocks. Step by step: T1 (A→B) holds A and B
and pauses at its commit. T2 (B→A) queues on B; T3 (A→B) queues on A. T1 releases B, then A, and
wakes the first waiter of each. T2 takes B and asks for A, but A is already promised to T3. T3
takes A and asks for B. Now T2 holds B and waits for A, while T3 holds A and waits for B: a
**circular wait**, and neither ever moves again. It happens every time, not by bad luck: CPython's
`asyncio.Lock` is *fair*. `release` wakes the first waiter, and `acquire` refuses a free lock
while a woken waiter is still queued, so a newcomer can't jump the queue (see `acquire` in
CPython's [`asyncio/locks.py`](https://github.com/python/cpython/blob/3.12/Lib/asyncio/locks.py),
the oldest version this project supports). This project's tests reproduce it on Python 3.14.

The fix is to give every lock a place in one global order and have every caller take its locks in
that order. Then a task waiting for the "larger" lock already holds the "smaller" one, so no
task can hold the larger one while waiting for the smaller: no cycle can form. Any total order
works, as long as everyone uses the same one. A `UUID` is orderable (it compares by its 128-bit
integer), so `sorted()` is the whole implementation, from `Bank.transfer` in
[`bank.py`](../../src/banking/bank.py) (CR 07):

```python
if from_account_id == to_account_id:
    # Before the locks: asyncio.Lock is not reentrant, so taking this account's lock
    # twice would wait forever.
    raise SameAccountTransferError(from_account_id)
# Every transfer takes the two locks in the same global order (the smaller UUID first),
# so A->B and B->A can never each hold one lock and wait for the other: no deadlock.
first, second = sorted((from_account_id, to_account_id))
# Both locks enclose the whole unit of work, including its commit (listed first, so
# released last), exactly as in _change_balance.
async with (
    self._lock_for(first),
    self._lock_for(second),
    self._new_uow() as uow,
):
    ...
```

- **DO** check "same account" *before* locking. With one account named twice, both versions
  above take the same lock twice, and a non-reentrant lock waits for itself forever.
- Java Concurrency in Practice teaches the same trick, ordering by `System.identityHashCode`;
  here the ID is already orderable. Java's locks are reentrant, so the same-account case would
  not hang there, but moving money from an account to itself would still be a logic bug.

**One lock per invariant, held by every writer.** A lock protects a *rule*, not a method.
Usernames must be unique (CR 11): checking "is this name free?" and storing the new user is a
read-check-write across the whole user store. Two methods write users, `create_client` (a client
with its customer login) and `create_admin`, so **both** take the same `self._users_lock`, again
around the whole unit of work including its commit:

```python
async def create_admin(self, username: str, password_hash: PasswordHash) -> User:
    user = User(username=username, password_hash=password_hash, role=Role.ADMIN)
    async with self._users_lock, self._new_uow() as uow:  # the same lock: the same invariant
        await uow.users.add(user)                          # UsernameTakenError if taken
    return user
```

If only `create_client` took it, an admin and a customer created at the same moment with the
same name could both pass the check. The race test runs every pair (client + client, admin +
client, admin + admin) through `racing_bank` and expects exactly one `UsernameTakenError`; with
the lock removed from either method, it fails. User creation is rare, so one lock for all of
them costs nothing. (A database would add a unique index instead.)

**A try-lock without a lock: the idempotency claim (CR 12).** Two retries of one request, sent
with the same `Idempotency-Key`, must not both move money. The second one shouldn't *wait* for
the first, either: the standard answer is `409 Conflict`, "still in progress, retry later". So
`Bank` needs a *try-lock* ("take it if free, otherwise fail at once"), and in asyncio a plain
`set` is one:

```python
# Bank.__init__: (user ID, key) of every keyed operation in progress
self._keys_in_flight: Final[set[tuple[UUID, str]]] = set()

@contextmanager                       # contextlib: sync, because claiming never waits
def _claim(self, request: _KeyedRequest | None) -> Iterator[None]:
    if request is None:               # no key: nothing to claim
        yield
        return
    claim = (request.user_id, request.key)
    if claim in self._keys_in_flight:  # no await between this check...
        raise IdempotencyKeyInUseError()
    self._keys_in_flight.add(claim)    # ...and this add, so no other task runs in between
    try:
        yield
    finally:                           # on success, on an error, and on a cancellation
        self._keys_in_flight.remove(claim)
```

- **Why it is atomic.** A task switch happens only at an `await`, and there is none between
  `in` and `add`. Java needs `ConcurrentHashMap.newKeySet().add()` returning `false` for this;
  here the event loop's single thread gives the same guarantee for free (the same fact that
  makes `_lock_for`'s `defaultdict` safe).
- **Why the `finally` runs on cancellation.** When the block inside `with self._claim(...)`
  raises, including `asyncio.CancelledError`, `contextlib` throws the exception into the
  generator at its `yield`, so the `finally` releases the claim. Without the `finally`, a
  failed or cancelled request would keep its key claimed for good, and every retry would get a
  409.
- **Why it can't deadlock.** A claim never waits, so it is never an edge in a wait-for graph,
  and the account locks keep their sorted order. That is also why it is a plain
  `@contextmanager` and not an `@asynccontextmanager`: an async one would suggest it might
  wait.
- **Why it is released after the commit.** `_change_balance` wraps the whole locked block,
  `with self._claim(request): async with (lock, uow): ...`, so the claim is released last. The
  account lock alone isn't enough: two requests with one key but *different accounts* take
  different locks, and released before the commit, the second could miss the first's record
  and move money too.
- **Why a set, not a per-key `asyncio.Lock` registry.** Every request brings a new key, so a
  lock registry would grow forever (the locks can't be removed safely, see above). The set
  holds only the requests running right now.

**A second kind of lock: one per client (CR 14).** Closing a client pays out and closes all of
its accounts. Three writers now race on one *client*: `rename_client` (it writes back the whole
client it read, so a rename racing a close would write `status=ACTIVE` back), `open_account` (an
account opened during the close would stay open under a closed client) and `close_client`
itself (its list of accounts must not grow between reading it and locking every account in
it). The account locks can't help: they protect a balance, and a new account has no lock to
wait on yet. So `Bank` keeps a second registry, `self._client_locks`, and all three writers
take the client's lock, each after an existence check, enclosing the commit.

Two kinds of lock need one rule between them, or they can deadlock. **The global order: a
client's lock first, then account locks in sorted ID order; never a client lock while holding
an account lock.** Money operations take only account locks, so a task waiting for a client
lock never holds an account lock, and no cycle can form. Write the rule where the next
developer will look: here, in `Bank.__init__`'s comment and in `architecture.md`.

**A variable number of locks: `AsyncExitStack`.** `Bank.transfer` lists its two locks in one
`async with (...)`. A client has 0 to n accounts, so `close_client` can't list them in the
source. `contextlib.AsyncExitStack` is the standard tool:

```python
async with AsyncExitStack() as stack:
    # A bare await: Lock.__aenter__ returns None, and assigning it fails mypy --strict.
    await stack.enter_async_context(self._client_lock_for(client_id))
    account_ids = await self._account_ids_of(client_id)  # under the client lock: final
    for account_id in sorted(account_ids):               # the global order
        await stack.enter_async_context(self._lock_for(account_id))
    uow = await stack.enter_async_context(self._new_uow())  # last: commits before any unlock
    ...
# leaving the block exits everything entered, in reverse: commit, account locks, client lock
```

`enter_async_context()` enters one manager and registers its exit the moment the enter
succeeds. Leaving the `async with stack` block exits them all in reverse order, exactly like
nested `async with` blocks, also when an exception or a cancellation interrupts it halfway: a
half-entered stack unwinds exactly what was entered. In Java you would keep a
`Deque<AutoCloseable>` and close it by hand in a `finally` loop; `ExitStack` (and its async
twin) is that pattern built in. Entering the unit of work *last* keeps the rule that every lock
encloses the commit.

**Adding a lock can quietly turn a race test sequential.** Before CR 14, a test renamed *one*
client ten times at once through `racing_bank`, to catch a lost audit append. With the client
lock, those ten renames run one after another, so the test could no longer fail, whatever the
code does. It now renames ten *different* clients. Whenever you add a lock, re-read every test
that used the now-locked method to create concurrency, and check (with a mutation) that it can
still fail.

**Why the race tests are deterministic.** `asyncio` runs ready tasks in FIFO order, and
`asyncio.Lock` is fair (FIFO, as described above), so with `racing_bank`'s one yield before
each commit the interleaving is the same on every run. That is why a race test may assert an
exact outcome (`[Client, ClientClosedError]`) with no branches.

**Locks and database transactions (CR 16).** With SQLite, every unit of work is a `BEGIN
IMMEDIATE` transaction: SQLite's one write lock for the whole file, taken at the start, so the
database itself now prevents the lost update above. The `asyncio` locks stay, because they queue
same-account work cheaply in the event loop and because the unique indexes and versions are
backstops, not the design (the table in
[architecture: Concurrency](../project/architecture.md#concurrency)). Two locks now exist, one
in Python and one in the file, so their **order** matters: always take the `asyncio` lock
*first* and open the unit of work *last* (it is the innermost `async with`). That gives
**lock invariant 3: while a unit of work is open, never await an `asyncio` lock and never open
a second unit of work in the same task.** A nested unit of work waits for the write lock its own
outer one holds; SQLite reports `database is locked` after the busy timeout, which is a
deadlock with a timer on it. `test_nested_unit_of_work_in_one_task_fails_with_database_locked` in
[`tests/sqlite/test_sqlite_concurrency.py`](../../tests/sqlite/test_sqlite_concurrency.py)
shows it.

---

## 6. Never block the event loop

The loop runs one thing at a time, so a blocking call freezes **everything**.

```python
# DON'T inside async def
time.sleep(1)                  # blocks the loop for a second
requests.get(url)              # blocking HTTP
open("big.csv").read()         # blocking file I/O (small files are usually fine)
heavy_cpu_calculation()        # long CPU work

# DO
await asyncio.sleep(1)
async with httpx.AsyncClient() as http:      # an async library
    await http.get(url)
await asyncio.to_thread(heavy_or_blocking_call, arg)   # run blocking code in a worker thread
```

`asyncio.to_thread` (3.9+) is the escape hatch for blocking libraries you can't replace.

**A real example: password hashing.** Argon2 is slow **on purpose**: hashing or verifying one
password takes about 33 ms of CPU and 64 MiB of memory, so that guessing passwords is slow too.
Called directly in a route, that would stall every other request for those 33 ms. So the API
always calls it through a worker thread ([`routes/clients.py`](../../src/banking/api/routes/clients.py),
[`api/security.py`](../../src/banking/api/security.py)):

```python
password_hash = await asyncio.to_thread(hash_password, body.password.get_secret_value())
```

While the thread hashes, the event loop keeps serving other requests. That really helps here,
because `argon2-cffi` releases the GIL during the computation, so the thread and the loop run in
parallel.

**Arguments are evaluated before the call, on the loop.** `asyncio.to_thread(f, g())` runs
`g()` on the event loop first, and only `f` in the thread. `authenticate` needs a cached dummy
hash, which is expensive the first time, so it passes a small function that computes it inside
the thread:

```python
def _verify_against_dummy(password: str) -> None:
    verify_password(password, _dummy_hash())   # both run in the worker thread

await asyncio.to_thread(_verify_against_dummy, password)
```

Debugging tip: `asyncio.run(main(), debug=True)` (or `PYTHONASYNCIODEBUG=1`) logs callbacks
that block the loop for more than 100 ms and coroutines that were never awaited. Python 3.14
also adds `python -m asyncio ps <PID>` and `python -m asyncio pstree <PID>` to inspect the tasks
of a running program (see [What's new in 3.14](https://docs.python.org/3/whatsnew/3.14.html)).

---

## 7. Async context managers and iterators

`async with` and `async for` are the async versions of `with` and `for`: their setup,
teardown or "next item" steps can `await`.

### A real async context manager: the Unit of Work

A class becomes an async context manager by defining `__aenter__` and `__aexit__`. This repo's
[`InMemoryUnitOfWork`](../../src/banking/in_memory/unit_of_work.py) (CR 04) is one, shortened here:

```python
class InMemoryUnitOfWork:
    async def __aenter__(self) -> Self:
        if self._staging is not None:
            raise RuntimeError("InMemoryUnitOfWork is already active; create one per operation")
        staging = InMemoryStorage()              # a private, empty area for this block's writes
        self._staging = staging
        self._clients = InMemoryClientRepository(
            committed=self._storage.clients, staged=staging.clients
        )
        ...                                      # accounts and transactions the same way
        return self                              # what `as uow` binds

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,    # None if the block finished normally
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:                                   # None: never swallow the exception
        try:
            if exc_type is None and self._staging is not None:
                self._storage.apply(self._staging)   # commit: plain dict updates, no await
        finally:
            self._staging = None                 # discard: just forget the staging area
            ...

async with InMemoryUnitOfWork(storage) as uow:
    account = await uow.accounts.get(account_id)
    ...                                          # stage changes
# committed here if the block didn't raise; discarded if it did
```

Coming from Java, this is try-with-resources, with one difference: `close()` can't tell whether
the block failed, but `__aexit__` can (through `exc_type`), so it can commit or discard.
`__aexit__` returns `None` on purpose: a **true** return value tells Python to swallow the
exception (that is how `contextlib.suppress` works), which would hide every failed transfer.
Any exception discards the changes, including `asyncio.CancelledError` from a timeout (section 4).

**`ChainMap`, the overlay behind read-your-writes.** Each repository reads through
`collections.ChainMap(staged, committed)`: a lookup tries `staged` first, then `committed`, and
**writes always go to the first map** (`view.maps[0]`). So a block sees its own staged changes,
while the committed dicts stay untouched until `__aexit__` applies them. Java has no standard
equivalent (you would write an "overlay map" by hand). Python's own name lookup works the same
way: locals, then globals, then builtins. One limit: `del view[key]` deletes only from the first
map, and raises `KeyError` if the key exists only in a later one, so a `ChainMap` can't express
"delete a committed entry".

Two CR 15 changes (the hard close) show how far the overlay goes:

- **Replacing a committed entry needs nothing extra.** The ledger's one sanctioned change,
  `redact_client_name`, writes a redacted copy under the *same* key into the staged map, where it
  shadows the committed entry; on commit, `dict.update` replaces the value and keeps the key's
  position (dicts keep insertion order, like Java's `LinkedHashMap`), so the ledger's order is
  unchanged. Otherwise the ledger stays append-only.
- **A delete needs tombstones.** Deleting a login is expressed as a set of deleted IDs in the
  staging area ([`InMemoryStorage.deleted_users`](../../src/banking/in_memory/unit_of_work.py)).
  Every read of [`InMemoryUserRepository`](../../src/banking/in_memory/user_repository.py)
  skips those IDs (read-your-writes: the username is free again inside the same block), and
  `apply()` removes them from the committed users on commit, *after* the users' update, with
  `pop(user_id, None)` so it can't fail halfway. A failed block simply forgets the set. It is
  the "deleted" flag of a hand-written unit of work, with that pattern's weakness: `apply()` is an
  upsert, so a stale update of the same user staged by another block and committed later would
  bring the user back. **A tombstone is only as good as the rule that serialises every writer of
  that record:** here, every write to a client or its login holds the client's lock. A database
  does better: its `UPDATE` of a deleted row matches nothing.

**The same protocol over a real session (CR 16).**
[`SqliteUnitOfWork`](../../src/banking/sqlite/unit_of_work.py) keeps the shape (one instance
per operation, repositories only inside the block, "already active" refused) but has nothing
to stage: SQLAlchemy's `AsyncSession` *is* the unit of work. `__aenter__` opens a session (no
SQL yet: the transaction begins at the first statement) and builds the repositories on it;
`__aexit__` commits or rolls back, and in a `finally` always closes the session, which hands
the connection back to the pool. Two differences matter to callers: the commit is a real
`await` that can **fail** (a lock timeout, a unique index, a stale version), and reads truly
suspend, so other tasks run in between. See [SQLAlchemy](10-sqlalchemy.md).

### `@asynccontextmanager`: the shorter alternative

For a simple setup / teardown pair, a generator function decorated with
`contextlib.asynccontextmanager` saves writing a class. Code before `yield` is `__aenter__`,
code after it is `__aexit__`:

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

@asynccontextmanager
async def transaction_scope(session: Session) -> AsyncIterator[None]:
    await session.begin()
    try:
        yield
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
```

The Unit of Work is a class instead, because it also exposes the repositories as properties
and teaching `__aenter__` / `__aexit__` is part of the point.

### Async iterators

```python
async def stream_transactions(
    ledger: TransactionRepository, account_id: UUID
) -> AsyncIterator[Transaction]:
    for tx in await ledger.list_by_account(account_id):
        yield tx                                # async generator

async def print_statement(ledger: TransactionRepository, account_id: UUID) -> None:
    async for tx in stream_transactions(ledger, account_id):
        print(tx)
```

---

## 8. Designing with async: where it goes

The **"functional core, async shell"** rule keeps async code simple and testable:

- **Domain objects stay synchronous.** `Account.deposit()` only does arithmetic and validation;
  there is nothing to wait for, so making it async adds noise and gains nothing.
- **I/O-facing layers are async.** Repositories (storage), services that coordinate them,
  and the FastAPI routes (see [page 9](09-fastapi.md)). FastAPI runs the event loop for you
  through Uvicorn, so the web app never calls `asyncio.run()` itself.
- **Define async interfaces with `Protocol`**, so an in-memory implementation and a future
  database or HTTP one are interchangeable.

The real one is in [`repositories.py`](../../src/banking/repositories.py) (CR 04; docstrings
left out here). There is no `remove`: clients are soft-closed (CR 14), never deleted.

```python
from typing import Protocol

class ClientRepository(Protocol):
    async def add(self, client: Client) -> None: ...
    async def get(self, client_id: UUID) -> Client: ...
    async def update(self, client: Client) -> None: ...
    async def list_all(self) -> list[Client]: ...
```

**DON'T** mark a function `async` if it never awaits anything, unless it implements an async
interface (like the in-memory repository, which must match the `Protocol`).
**DON'T** call `asyncio.run()` inside library code or from inside a running loop; it's for the
program's entry point only.
**DON'T** use `asyncio.get_event_loop()` / `loop.run_until_complete()` in new code;
`asyncio.run()` replaced them.

---

## 9. Testing async code

pytest can't run coroutines on its own; the
[pytest-asyncio](https://pytest-asyncio.readthedocs.io/) plugin adds that. This repo enables
**auto mode** in `pyproject.toml`, so any `async def test_...` just works:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
```

The real `bank` fixture in [`tests/conftest.py`](../../tests/conftest.py) is a plain sync
function, even though the tests that use it are async:

```python
@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:  # sync: building a Bank awaits nothing
    return Bank(new_uow=new_uow, clock=fixed_clock)
```

A fixture may be `async def` (auto mode runs it) when its setup awaits. The `opened_account`
fixture in [`tests/test_bank.py`](../../tests/test_bank.py) is one: it creates a client and opens
an account with 100.00 USD through `bank`, and is annotated with what it returns (`-> Account`).

The test that proves the per-account lock works, from `tests/test_bank.py` (shortened):

```python
async def test_concurrent_withdrawals_on_one_account_cannot_overdraw(
    bank: Bank,
    racing_bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    admin: User,  # the actor: may operate any account
) -> None:
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            *(
                racing_bank.withdraw(opened_account.id, usd("20.00"), actor=admin)
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 5,
        InsufficientFundsError: 5,
    }
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("0.00")
```

`usd("100.00")` is a small test helper for `Money(Decimal("100.00"), Currency.USD)`.

**A race test needs a place to race.** The in-memory repositories are `async def`, but none of
their `await`s ever suspends, and taking a free `asyncio.Lock` doesn't suspend either. So ten
"concurrent" withdrawals through the plain `bank` fixture run strictly one after the other, and
this test **passes without any lock**: it proves nothing. `racing_bank` injects a unit of work
that yields to the event loop just before committing, where a database round trip would pause:

```python
class YieldingUnitOfWork(InMemoryUnitOfWork):
    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # No try/finally on purpose: in a `finally`, exc_type would still be None, so a
        # cancelled operation would commit. Cancelled here, the staged changes are dropped.
        await asyncio.sleep(0)  # a yield point, not a delay: lets every other ready task run
        await super().__aexit__(exc_type, exc, traceback)
```

`await asyncio.sleep(0)` is a yield point, not a delay: it hands control to every other ready
task once and comes straight back, so it doesn't break the "no real delays" rule below. With it,
remove the lock and the test fails: all ten 20.00 withdrawals from 100.00 succeed, the balance
ends at 80.00 and the ledger has 11 entries, so the ledger no longer adds up to the balance.
**DO** check that a concurrency test fails when the lock is removed.

Two more tools in that test:

- **`gather(..., return_exceptions=True)`, not a `TaskGroup`.** Five withdrawals are *expected*
  to fail. A `TaskGroup` would cancel the remaining tasks at the first `InsufficientFundsError`
  and raise an `ExceptionGroup`; `gather` with `return_exceptions=True` returns every result or
  exception, in call order. When nothing should fail, prefer the `TaskGroup`.
- **`asyncio.timeout(1)` as a hang guard.** A broken lock (never released, or one lock shared by
  every account) would otherwise hang the test suite instead of failing it. It is an upper bound,
  not a wait: the test passes in milliseconds.

**A deadlock test needs a yield point too.** The transfer test from `tests/test_bank.py`
(shortened) runs 50 transfers each way at once:

```python
async def test_concurrent_opposite_transfers_do_not_deadlock(
    bank: Bank,
    racing_bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    pairs = (
        (opened_account.id, opened_other_account.id),
        (opened_other_account.id, opened_account.id),
    )

    # A hang guard: a deadlock fails the test instead of freezing the suite.
    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.transfer(source, target, usd("1.00"), actor=admin)
                for _ in range(50)
                for source, target in pairs
            )
        )

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("100.00")
```

`asyncio.timeout(1)` turns a deadlock into a failing test (`TimeoutError`) instead of a frozen
suite. With the locks in request order this test fails every time; with sorted locks it passes
in milliseconds. It must use `racing_bank`: through the plain `bank` a free `asyncio.Lock` is
taken without suspending and nothing else suspends either, so every transfer runs start to finish
in one go and even request-order locks pass. The balance assertions also catch a transfer that
holds only one of the two locks.

**DO** test synchronous domain classes with ordinary sync tests; only the async layers need
async tests.
**DON'T** use `asyncio.sleep()` with real delays to "wait for" something in tests; await the
thing directly.
**DON'T** create or manage event loops yourself in tests; the plugin gives each test a fresh one.

---

## Checklist

- [ ] Every coroutine call is awaited (or owned by a `TaskGroup`).
- [ ] No blocking calls inside `async def`; blocking work goes through `asyncio.to_thread`.
- [ ] Read-check-write sequences on shared state hold an `asyncio.Lock`.
- [ ] Domain logic is synchronous; async lives in repositories, services and the entry point.
- [ ] `asyncio.run()` appears only at the program entry point.
- [ ] Concurrency behaviour (e.g. simultaneous withdrawals) has a test.

## Further reading

- [asyncio documentation](https://docs.python.org/3/library/asyncio.html), especially
  [Coroutines and Tasks](https://docs.python.org/3/library/asyncio-task.html)
- [Developing with asyncio](https://docs.python.org/3/library/asyncio-dev.html): debug mode and
  common mistakes
- [PEP 492: async and await syntax](https://peps.python.org/pep-0492/)
- [PEP 654: Exception groups and `except*`](https://peps.python.org/pep-0654/)
- [pytest-asyncio documentation](https://pytest-asyncio.readthedocs.io/)

---

<sub>← [7. Testing with pytest](07-testing.md) · [Guide index](README.md) · [9. Web APIs with FastAPI](09-fastapi.md) →</sub>
