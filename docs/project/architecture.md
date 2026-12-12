# Architecture

> **Status:** planned. The banking logic is not implemented yet; this page describes the
> intended design derived from [requirements.md](requirements.md) and will be updated as the
> code is written.

## Package layout

The requirements say "each class should be in a separate file, following a modular structure".
We read that as **"modular, not one big file"**, applied as follows (owner's decision,
2026-12-12):

- **Domain and service classes** (`Client`, `Transaction`, `Bank`, repositories): one main class
  per module, as the requirement says.
- **Small, tightly related classes stay together** in one module, which is the normal Python
  convention:
  - all custom exceptions live in `exceptions.py`, under one `BankingError` base class;
  - a class's helper `Enum` (e.g. `TransactionType`) may sit next to the class that uses it;
  - Pydantic request/response schemas are grouped per resource (see the API layout below).

This is a deliberate interpretation, not an oversight: reviewers should not flag it.

```
src/banking/
├── __init__.py       # re-exports the public classes: from banking import Bank
├── py.typed          # marker telling type checkers this package ships type hints
├── client.py         # Client: id, name, balance (property), transaction history   [sync]
├── transaction.py    # Transaction: one deposit or withdrawal record                [sync]
├── exceptions.py     # custom exception hierarchy                                     [sync]
├── repository.py     # ClientRepository Protocol (async interface)                    [async]
├── in_memory_repository.py  # InMemoryClientRepository: dict-backed implementation    [async]
├── bank.py           # Bank: async service, coordinates repository + per-client locks [async]
└── api/              # HTTP layer (FastAPI). Only this package imports fastapi/pydantic.
    ├── __init__.py
    ├── main.py       # create_app() factory, lifespan, `app` for uvicorn
    ├── dependencies.py   # get_bank() and the BankDep alias for Depends
    ├── errors.py     # maps domain exceptions to HTTP status codes
    ├── routes/
    │   ├── clients.py       # /clients: create, get, delete, list balances
    │   └── transactions.py  # /clients/{id}/deposits, /withdrawals, /statement
    └── schemas/
        ├── client.py        # ClientCreate, ClientOut
        └── transaction.py   # TransactionCreate, TransactionOut, StatementOut
```

Following the interpretation above, Pydantic schemas are small data contracts, so the request
and response models for one resource share a module.

## Sync core, async shell

The project uses **async on purpose, as a teaching example** (owner's decision, see
[python-guide/08-async.md](../python-guide/08-async.md)). The rule is:

- **Domain classes are synchronous:** `Client`, `Transaction` and the exceptions only do
  validation and arithmetic. There is nothing to wait for, so they stay plain and easy to test.
- **The storage and service layers are async:** `ClientRepository` is an async `Protocol`.
  The first implementation is in-memory; a file- or database-backed one could replace it later
  without changing `Bank`.
- **`Bank` is the async service** that callers use. It loads clients from the repository,
  calls the synchronous domain methods, and saves the result.
- **Per-client `asyncio.Lock`:** every deposit and withdrawal holds the client's lock across its
  read-check-write sequence, so two concurrent withdrawals can never overdraw an account.
- The HTTP entry point is FastAPI, served by Uvicorn, which runs the event loop. A CLI or demo
  script, if added, would be the only place that calls `asyncio.run()`.

```
HTTP ─▶ FastAPI routes (api/) ──await──▶ Bank (async service, locks) ──await──▶ ClientRepository
                                                │                                    ▲
                                                └── calls sync methods on ──▶ Client ┘ (stored/loaded)
                                                                                └── creates ▶ Transaction
```

Honest note: with an in-memory repository nothing really waits, so async brings no speed-up
here. Its value in this project is learning the patterns in a codebase small enough to read.

Tests mirror this: `tests/test_bank.py`, `tests/test_client.py`, and so on.

## Classes

### `Bank` (async)

- Async service over a `ClientRepository`; the repository is passed into `__init__`
  (dependency injection), so tests can use the in-memory one.
- `await add_client(...)`, `await get_client(client_id)`, `await remove_client(client_id)`.
- `await deposit(...)` / `await withdraw(...)`, each under the client's `asyncio.Lock`.
- Displays the balances of all clients.

### `ClientRepository` (async Protocol) and `InMemoryClientRepository`

- `add`, `get`, `remove`, `list_all`, `save`, all `async`.
- The in-memory version stores clients in a `dict[int, Client]` and raises
  `ClientNotFoundError` for unknown IDs.

### HTTP API (FastAPI)

The owner decided to expose the system through a REST API built with FastAPI. Design rules
(full guide: [python-guide/09-fastapi.md](../python-guide/09-fastapi.md)):

- **Thin routes:** each route validates input via a Pydantic schema, makes one `await` call on
  `Bank`, and returns a response schema. No business rules in `api/`.
- **Schemas separate from domain classes:** `ClientOut` is the HTTP contract, `Client` is the
  business object. Domain and service modules never import FastAPI or Pydantic.
- **Dependency injection:** routes get the `Bank` through `Depends(get_bank)`; the instance is
  created in the app's `lifespan` and stored on `app.state`.
- **Central error mapping:** `ClientNotFoundError` → 404, `InsufficientFundsError` and
  `InvalidAmountError` → 409; request validation errors → 422 (automatic).

Planned endpoints (subject to change when implemented):

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/clients` | Add a client |
| `GET` | `/clients` | List all clients and their balances |
| `GET` | `/clients/{id}` | Get one client |
| `DELETE` | `/clients/{id}` | Remove a client |
| `POST` | `/clients/{id}/deposits` | Deposit money |
| `POST` | `/clients/{id}/withdrawals` | Withdraw money |
| `GET` | `/clients/{id}/statement` | Transaction statement |

### `Client`

- Unique ID (assigned automatically), name, and balance.
- `balance` is a read-only `@property`; it only changes through `deposit()` and `withdraw()`.
- Keeps its own list of `Transaction` objects and can produce a statement from them.

### `Transaction`

- Immutable record: client name, type (deposit / withdrawal), amount, date and time.
- The type is an `Enum` rather than a free-form string, so typos are impossible.

### Exceptions

All errors derive from one base class so callers can catch "any banking error" at once:

```
BankingError
├── InvalidAmountError      # zero or negative deposit / withdrawal
├── InsufficientFundsError  # withdrawal larger than balance
└── ClientNotFoundError     # unknown client ID
```

## Key design decisions

| Decision | Reason |
| --- | --- |
| `decimal.Decimal` for money | `float` cannot represent values like 0.1 exactly, so sums drift (`0.1 + 0.2 != 0.3`). |
| Balance as a read-only property | Enforces that every balance change goes through validated methods and creates a transaction. |
| Custom exceptions | Callers can react to specific errors; messages stay clear and testable. |
| All exceptions in one `exceptions.py` | The hierarchy reads as one unit, callers import from one place, and splitting five-line classes into files adds noise. Python's standard library and most libraries do the same. |
| "One class per file" read as "modular" | One main class per module; small related classes (exceptions, enums, schemas) grouped. |
| Sync domain, async repository + service | Teaches async where it belongs (I/O boundaries) without making pure logic noisy. |
| FastAPI as a thin layer over the service | The API can change without touching business rules, and the rules are tested without HTTP. |
| Pydantic schemas separate from domain classes | Decouples the public JSON contract from internal models. |
| `asyncio.Lock` per client | Prevents race conditions between concurrent operations on the same account. |
| Every class has `__repr__` and `__str__` | `__repr__` helps debugging, `__str__` gives user-friendly output (required by the spec). |

---

<sub>[Project docs index](README.md) · [Back to README](../../README.md)</sub>
