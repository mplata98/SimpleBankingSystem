# 9. Web APIs with FastAPI

[FastAPI](https://fastapi.tiangolo.com/) is the web framework this project uses to expose its
features over HTTP. This page is a guide and the **API standard for this repository**. It builds
on [page 8 (async)](08-async.md) and [page 6 (Pythonic practices)](06-pythonic-practices.md).
Patterns were checked against FastAPI 0.168 and Pydantic 2.14.

---

## 1. What FastAPI gives you

| Spring Boot | FastAPI |
| --- | --- |
| `@RestController`, `@GetMapping` | `@router.get("/path")` on a plain function |
| DTO classes + Bean Validation (`@NotNull`, `@Min`) | Pydantic models with type hints and `Field(...)` constraints |
| Jackson (JSON ↔ objects) | Pydantic, automatic from the type hints |
| `@Autowired` / constructor injection | `Depends(...)` |
| `@ControllerAdvice` | `@app.exception_handler(...)` |
| springdoc / Swagger setup | Built in: open `/docs` (Swagger UI) or `/redoc` |
| `MockMvc` / `WebTestClient` | `httpx.AsyncClient` with `ASGITransport` |
| Embedded Tomcat | Uvicorn (an ASGI server) |

The core idea: **type hints drive everything.** FastAPI reads your function signature to parse
the request, validate it, convert it to Python objects, document it in OpenAPI and serialise the
response.

---

## 2. Where the API sits in this project

```
HTTP ─▶ api/ (FastAPI routes, Pydantic schemas) ─▶ Bank (async service) ─▶ repository
                    thin layer                       all business rules live here
```

**DO** keep routes **thin**: parse input, call one service method, turn the result into a
response schema. No business rules in routes.
**DO** keep **Pydantic schemas separate from domain classes.** `ClientCreate` / `ClientOut`
describe the HTTP contract; `Client` describes the business object. They change for different
reasons (an API version vs. a business rule), so they must not be the same class.
**DON'T** import FastAPI or Pydantic in the domain or service modules. The domain must work
without the web layer (and is tested without it).

See [architecture](../project/architecture.md) for the module layout.

---

## 3. A route, step by step

The examples on this page are **illustrative until CR 09**, which adds the first routes.

```python
from uuid import UUID
from fastapi import APIRouter, status
from pydantic import BaseModel, Field

router = APIRouter(prefix="/clients", tags=["clients"])

class ClientCreate(BaseModel):                       # request body schema
    name: str = Field(min_length=1, max_length=100)

class ClientOut(BaseModel):                          # response schema
    id: UUID
    name: str

@router.post("", status_code=status.HTTP_201_CREATED)
async def create_client(body: ClientCreate, bank: BankDep) -> ClientOut:
    client = await bank.create_client(body.name)
    return ClientOut(id=client.id, name=client.name)

@router.get("/{client_id}")
async def get_client(client_id: UUID, bank: BankDep) -> ClientOut:
    client = await bank.get_client(client_id)
    return ClientOut(id=client.id, name=client.name)
```

- `body: ClientCreate`: a Pydantic model parameter is read from the JSON body and validated.
  Invalid input returns **422** with a detailed error, before your code runs.
- `client_id: UUID`: matches `{client_id}` in the path and is converted to a `UUID`; a malformed
  ID returns 422.
- `-> ClientOut`: the return type is the response schema. FastAPI validates and serialises it,
  and **drops any field not in the schema**, so internals never leak.
- A client holds no money (its accounts do), so the client schemas have no balance. Money is sent
  as a JSON **string** (`"100.50"`), never a number, so it stays exact (see
  [architecture](../project/architecture.md)); the account schemas come with CR 10.

**DO** declare the response type in the return annotation (or `response_model=`), always.
**DO** set explicit status codes for non-200 success (`201` on create, `204` on delete).
**DO** use `async def` routes here, because the service is async. (A plain `def` route runs in
a thread pool; use it only for blocking code you can't make async.)
**DO** group routes per resource with `APIRouter` and include them in the app.

---

## 4. Dependency injection with `Depends`

```python
from typing import Annotated
from fastapi import Depends, Request

def get_bank(request: Request) -> Bank:
    bank: Bank = request.app.state.bank
    return bank

BankDep = Annotated[Bank, Depends(get_bank)]   # reusable alias
```

Any route that declares `bank: BankDep` receives the shared `Bank`. In tests, the dependency can
be swapped with `app.dependency_overrides[get_bank] = ...` (section 7).

**DO** use the `Annotated[..., Depends(...)]` style; it's the current recommendation and keeps
signatures readable.
**DON'T** create global service objects at import time and import them into routes; inject them.

---

## 5. Startup and shutdown: lifespan

Shared objects (the `Bank`, later a database connection) are created once when the app starts:

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    storage = InMemoryStorage()  # startup: one storage for the app's lifetime
    app.state.bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))  # default clock
    yield
    # shutdown: close connections here

def create_app() -> FastAPI:
    app = FastAPI(title="Simple Banking System", lifespan=lifespan)
    app.include_router(clients.router)
    register_exception_handlers(app)
    return app
```

**DO** build the app in a `create_app()` factory function, so tests can create fresh apps.
**DON'T** use the deprecated `@app.on_event("startup")`; use `lifespan`.

---

## 6. Errors: map domain exceptions to HTTP in one place

The service raises domain exceptions (`ClientNotFoundError`, `InsufficientFundsError`). Routes
don't catch them one by one; a handler translates them centrally:

```python
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ClientNotFoundError)
    async def not_found(request: Request, exc: ClientNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @app.exception_handler(InsufficientFundsError)
    async def insufficient(request: Request, exc: InsufficientFundsError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})
```

| Situation | Status |
| --- | --- |
| Request body fails validation (FastAPI does this) | 422 |
| Unknown client | 404 |
| Business rule violated (insufficient funds, invalid amount) | 409 or 422, consistently |
| Unexpected bug | 500 (don't catch it; let it surface in logs) |

**DON'T** return `{"error": ...}` with status 200.
**DON'T** leak stack traces or internal details in responses.

---

## 7. Testing the API

Use `httpx.AsyncClient` with `ASGITransport`: it calls the app in-process, with no real server
or network, and fits the async test setup from [page 7](07-testing.md#10-async-tests).

```python
from collections.abc import AsyncIterator
import httpx
import pytest

@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    storage = InMemoryStorage()
    bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))
    app.dependency_overrides[get_bank] = lambda: bank    # fresh, isolated state per test
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

async def test_create_client_returns_201_and_body(api: httpx.AsyncClient) -> None:
    response = await api.post("/clients", json={"name": "Ann"})

    assert response.status_code == 201
    assert response.json()["name"] == "Ann"   # the ID is a random UUID, so check only the name

async def test_create_client_with_empty_name_returns_422(api: httpx.AsyncClient) -> None:
    response = await api.post("/clients", json={"name": ""})

    assert response.status_code == 422
```

Note: `ASGITransport` doesn't run the `lifespan`, which is why the test injects its own `Bank`
through `dependency_overrides`. That's also what keeps tests isolated from each other.

**DO** test the HTTP contract: status codes, response bodies, validation errors, error mapping.
**DON'T** re-test every business rule through HTTP; those are covered by the service and domain
tests. One API test per rule's error mapping is enough.

---

## 8. Running the app

```bash
fastapi dev src/banking/api/main.py     # development: auto-reload
fastapi run src/banking/api/main.py     # production-style
```

Then open <http://127.0.0.1:8000/docs> for interactive Swagger documentation generated from
your type hints. (`fastapi` is the CLI from the `fastapi[standard]` extra; it runs Uvicorn.)

---

## Checklist

- [ ] Routes are thin: one service call, no business rules.
- [ ] Request and response bodies are Pydantic schemas, separate from domain classes.
- [ ] Every route declares its response type and success status code.
- [ ] Domain exceptions are mapped to HTTP status codes in the exception handlers.
- [ ] Services come from `Depends`, never from import-time globals.
- [ ] API tests use `httpx.AsyncClient` + `ASGITransport` with overridden dependencies.

## Further reading

- [FastAPI tutorial](https://fastapi.tiangolo.com/tutorial/)
- [FastAPI: Bigger applications (APIRouter)](https://fastapi.tiangolo.com/tutorial/bigger-applications/)
- [FastAPI: Lifespan events](https://fastapi.tiangolo.com/advanced/events/)
- [FastAPI: Async tests](https://fastapi.tiangolo.com/advanced/async-tests/)
- [FastAPI: Testing dependencies with overrides](https://fastapi.tiangolo.com/advanced/testing-dependencies/)
- [Pydantic documentation](https://docs.pydantic.dev/latest/)

---

<sub>← [8. Async with asyncio](08-async.md) · [Guide index](README.md)</sub>
