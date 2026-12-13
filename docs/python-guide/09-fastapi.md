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

The real client routes are in
[`src/banking/api/routes/clients.py`](../../src/banking/api/routes/clients.py), and their
schemas in [`src/banking/api/schemas/clients.py`](../../src/banking/api/schemas/clients.py):

```python
# schemas/clients.py
class ClientCreate(BaseModel):                       # request body schema
    """Request body of POST /clients."""

    model_config = ConfigDict(extra="forbid")        # unknown fields are a 422
    name: str = Field(description=_NAME_DESCRIPTION, examples=["Ann Smith"])


class ClientOut(BaseModel):                          # response schema
    """A client in responses. A client holds no money, so there is no balance."""

    id: UUID
    name: str
    status: ClientStatus

    @classmethod
    def from_domain(cls, client: Client) -> Self:    # alternative constructor, not a mapper class
        return cls(id=client.id, name=client.name, status=client.status)


# routes/clients.py
router = APIRouter(prefix="/clients", tags=["clients"])

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(ErrorCode.INVALID_CLIENT_NAME, ErrorCode.VALIDATION_ERROR),
)
async def create_client(body: ClientCreate, bank: BankDep) -> ClientOut:
    """Register a new client."""
    return ClientOut.from_domain(await bank.create_client(body.name))


@router.get(
    "/{client_id}",
    responses=problem_responses(ErrorCode.CLIENT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_client(client_id: UUID, bank: BankDep) -> ClientOut:
    """Return one client."""
    return ClientOut.from_domain(await bank.get_client(client_id))
```

- `body: ClientCreate`: a Pydantic model parameter is read from the JSON body and validated.
  Invalid input returns **422** with a detailed error, before your code runs.
- `client_id: UUID`: matches `{client_id}` in the path and is converted to a `UUID`; a malformed
  ID returns 422, so `Bank` never sees a string.
- `-> ClientOut`: the return type is the response schema. FastAPI validates and serialises it,
  and **drops any field not in the schema**, so internals never leak.
- The path is `""`, not `"/"`: the router is included under `/api/v1`, so `""` gives
  `/api/v1/clients`. `"/"` would give `/api/v1/clients/`, and FastAPI would answer
  `/api/v1/clients` with a redirect.
- `responses=` documents the error codes this route can return; they show up at `/docs`
  (section 6).
- `ClientOut.from_domain(...)` spells out every field. Pydantic could read the attributes itself
  (`from_attributes=True`), but an explicit classmethod is checked by mypy, while
  `from_attributes` fails only at runtime. mypy needs no Pydantic plugin for that: `BaseModel` is
  marked with [PEP 681](https://peps.python.org/pep-0681/) `dataclass_transform`, so every model
  gets a typed `__init__`, and `ClientOut(nmae="x")` is a mypy error.

**Schemas don't repeat domain rules.** A Java habit is Bean Validation on the DTO *and* rules in
the service. Here that would be two definitions of "a valid name" that drift apart, and they
already would: Pydantic's `min_length` / `max_length` count characters *before* stripping, while
`Client` counts after. So `ClientCreate.name` is a plain `str` with a description, and a blank
name comes back from `Client` as `422 invalid_client_name`. Pydantic does what only the edge can
do: wrong JSON types, malformed text, unknown fields and unknown enum values.

**Unknown fields are rejected.** Pydantic ignores extra fields by default, so
`{"currency": "USD", "initial_balanse": "500.00"}` (note the typo) would open an account at zero
and answer 201. `model_config = ConfigDict(extra="forbid")` on every request schema turns that
into a 422.

**Money is a JSON string.** A client holds no money (its accounts do), so the client schemas have
no balance. `AccountOut` and `MoneyOut` arrive in CR 09
([`schemas/money.py`](../../src/banking/api/schemas/money.py)): a balance is
`{"amount": "100.50", "currency": "USD"}`, formatted with `.2f` so it always has two decimals. A
request amount (`AmountIn`) is a string matching `^-?[0-9]+(\.[0-9]+)?$`. It is anchored because
Pydantic *searches* for a pattern, and it says `[0-9]`, not `\d`, because Pydantic's regex
engine treats `\d` as any Unicode digit (and `Decimal("١٠")` is 10). Whether the amount has too
many decimals or is negative is for `Money` to decide, which keeps one rule in one place.

### Query parameters as a model

The statement endpoint, `GET /accounts/{account_id}/statement?from=&to=`, takes its period from
the query string. Its two parameters share a rule (`from` must not be after `to`), so they are
one Pydantic model, `StatementQuery` in
[`schemas/statements.py`](../../src/banking/api/schemas/statements.py), not two loose
parameters:

```python
def _to_utc(moment: datetime) -> datetime:
    try:
        return moment.astimezone(UTC)
    except OverflowError:
        raise ValueError("must be a moment between the years 1 and 9999 in UTC") from None


type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class StatementQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")        # ?form=... is a 422, not "no bound"

    start: UtcBound | None = Field(default=None, alias="from", description="Included. ...")
    end: UtcBound | None = Field(default=None, alias="to", description="Excluded. ...")

    @model_validator(mode="after")
    def check_period_order(self) -> Self:
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("from must not be after to")
        return self


# routes/accounts.py
async def get_statement(
    account_id: UUID, period: Annotated[StatementQuery, Query()], bank: BankDep
) -> StatementOut: ...
```

- **`Annotated[StatementQuery, Query()]`** tells FastAPI to fill the model from the query string
  instead of the body. The parameters appear in `/docs` one by one, as `from` and `to`.
- **`alias="from"`:** `from` is a Python keyword, so no field can have that name. The field is
  `start`, and the alias is the parameter name. That costs nothing on a request model, because
  FastAPI builds it and our code only reads `period.start`. The *response* (`StatementOut`) says
  `start` / `end` instead: the alias would also be the `__init__` argument name, and `cls(from=...)`
  is a syntax error.
- **`AwareDatetime` plus an `AfterValidator`:** `AwareDatetime` rejects a datetime without a time
  zone (and a bare date such as `2026-01-01`, which Pydantic reads as naive midnight). The
  `AfterValidator` runs only after that check passed, and converts the bound to UTC. Some
  valid, timezone-aware values have no UTC equivalent (`0001-01-01T00:00:00+01:00` would be in
  year 0), and `astimezone` then raises `OverflowError`. **Pydantic turns only `ValueError` and
  `AssertionError` raised in a validator into a validation error**; anything else escapes as a
  bug, a 500. So `_to_utc` re-raises the overflow as `ValueError`, and the caller gets a 422.
- **`@model_validator(mode="after")`** checks a rule across two fields, once both are parsed. It
  is the counterpart of a class-level Bean Validation constraint in Java. Its `ValueError`
  becomes a `validation_error` too, so the route needs no check (and raises no `HTTPException`).
  The method name is public: Pydantic treats underscore names on a model as private attributes.
- **`extra="forbid"` works for query strings too.** Without it, a typo such as `?form=` would be
  ignored and the full history returned with `200`. It also rejects `?start=`, so the API has
  exactly one spelling per parameter.

**DO** declare the response type in the return annotation (or `response_model=`), always.
**DO** set explicit status codes for non-200 success (`201` on create, `204` on delete).
**DO** use `async def` routes here, because the service is async. (A plain `def` route runs in
a thread pool; use it only for blocking code you can't make async.)
**DO** group routes per resource with `APIRouter` and include them in the app.
**DO** forbid extra fields on request schemas.
**DON'T** copy domain validation rules into schemas.

---

## 4. Dependency injection with `Depends`

From [`src/banking/api/dependencies.py`](../../src/banking/api/dependencies.py):

```python
from typing import Annotated
from fastapi import Depends, Request

def get_bank(request: Request) -> Bank:
    """Return the Bank that the lifespan created for this app."""
    bank: Bank = request.app.state.bank  # request.app is typed Any: name the type once, here
    return bank

type BankDep = Annotated[Bank, Depends(get_bank)]   # reusable alias
```

Any route that declares `bank: BankDep` receives the shared `Bank`. In tests, the dependency can
be swapped with `app.dependency_overrides[get_bank] = ...` (section 7).

`BankDep` uses the 3.12 `type` statement, like every alias in this repo
([page 6, section 8](06-pythonic-practices.md#8-typing)). FastAPI and Pydantic unwrap the
resulting type alias and find the `Depends` inside, so it works exactly like the older
`BankDep = Annotated[...]` assignment.

**DO** use the `Annotated[..., Depends(...)]` style; it's the current recommendation and keeps
signatures readable.
**DON'T** create global service objects at import time and import them into routes; inject them.

---

## 5. Startup and shutdown: lifespan

Shared objects (the `Bank`, later perhaps a database connection) are created once when the app
starts. From [`src/banking/api/main.py`](../../src/banking/api/main.py):

```python
API_PREFIX: Final = "/api/v1"

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the app's one storage and one Bank at startup (the composition root)."""
    storage = InMemoryStorage()
    app.state.bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))  # clock: utc_now
    yield
    # Shutdown: nothing to close for in-memory storage.

def create_app() -> FastAPI:
    """Build a new, fully configured app (tests build one per test)."""
    app = FastAPI(
        title="Simple Banking System",
        version=__version__,
        lifespan=lifespan,
        responses=problem_responses(ErrorCode.INTERNAL_ERROR),  # every operation may 500
    )
    app.include_router(clients.router, prefix=API_PREFIX)
    app.include_router(accounts.router, prefix=API_PREFIX)
    register_exception_handlers(app)
    use_problem_media_type(app.openapi())  # section 6
    return app

app = create_app()  # for `fastapi dev src/banking/api/main.py`; tests never use it
```

In Spring terms, `create_app()` is the `@Configuration`, the lifespan is `@PostConstruct` /
`@PreDestroy`, and `Depends(get_bank)` is constructor injection, without a container. The
module-level `app` exists only because `fastapi dev` needs a variable to import; building it does
no I/O, and the `Bank` only exists once the server runs the lifespan.

**Newer option: lifespan dependencies.** Recent FastAPI versions can run a dependency once at
startup, `Depends(get_bank, scope="lifespan")`, with no `Request` and no `app.state`
([FastAPI: Lifespan](https://fastapi.tiangolo.com/advanced/lifespan/)). This repo doesn't use it
yet: those values exist only after the lifespan has run, and `httpx.ASGITransport` (section 7)
never runs it, so the tests would need an extra package (`asgi-lifespan`) or the synchronous
`TestClient`. A later CR may switch.

**DO** build the app in a `create_app()` factory function, so tests can create fresh apps.
**DON'T** use the deprecated `@app.on_event("startup")`; use `lifespan`.

---

## 6. Errors: map domain exceptions to HTTP in one place

The service raises domain exceptions (`ClientNotFoundError`, `InsufficientFundsError`). Routes
don't catch them; [`src/banking/api/errors.py`](../../src/banking/api/errors.py) turns every
error into an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) **problem response**
(`application/problem+json`) with `type`, `title`, `status`, `detail` and our stable `code`.
Every code is explained in [api-errors.md](../project/api-errors.md).

```python
DOMAIN_ERROR_CODES: Final[Mapping[type[BankingError], ErrorCode]] = {
    ClientNotFoundError: ErrorCode.CLIENT_NOT_FOUND,
    InsufficientFundsError: ErrorCode.INSUFFICIENT_FUNDS,
    ...
}

def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BankingError)
    async def handle_banking_error(request: Request, exc: BankingError) -> ProblemResponse:
        return _known_problem(DOMAIN_ERROR_CODES[type(exc)], str(exc))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> ProblemResponse:
        ...  # validation_error, with an `errors` list of {loc, msg, type}

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> ProblemResponse:
        ...  # route_not_found (404), method_not_allowed (405), else http_error

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> ProblemResponse:
        return _known_problem(ErrorCode.INTERNAL_ERROR, "An unexpected error occurred.")
```

- **One handler, one table.** Starlette looks a handler up along the exception's class
  hierarchy (`type(exc).__mro__`), so the `BankingError` handler catches every subclass. Java's
  `@ControllerAdvice` with one `@ExceptionHandler` per exception would be nine near-identical
  functions here; a dict is data, and a test checks that every `BankingError` subclass is in it.
- **FastAPI's own errors get the same shape.** The router raises *Starlette's*
  `HTTPException` for an unknown route or a wrong method, so the handler is registered for
  Starlette's class (FastAPI's `HTTPException` is a subclass; a handler for it would never see
  the router's 404). `RequestValidationError` is FastAPI's 422 for a bad request.
- **The `Exception` handler doesn't hide bugs.** It runs in Starlette's
  `ServerErrorMiddleware`, which sends our `500 internal_error` response and then *re-raises*
  the exception, so Uvicorn still logs the traceback. In Spring terms: a `@ControllerAdvice` for
  `Exception` that formats the response but still lets the container log the stack trace. The
  body never includes `str(exc)`, which may hold internals.
- **Handlers are registered with the decorator inside a function**, not with
  `app.add_exception_handler(...)`: Starlette types that method's handler as taking any
  `Exception`, so mypy strict rejects a handler that takes `exc: BankingError`.
- **Routes never raise `HTTPException`;** they raise a domain error. An `HTTPException(404)` from
  a route would be reported as `route_not_found`.
- **OpenAPI.** `problem_responses(...)` builds a route's `responses=` from the same table, so
  `/docs` lists each route's codes. FastAPI documents those bodies as `application/json`, so
  `use_problem_media_type` relabels every 4xx/5xx body as `application/problem+json` once, in
  `create_app()`. Every route with parameters or a body lists `validation_error`; otherwise
  FastAPI would document its own 422 schema, and a test checks that it never appears.

| Situation | Status | Code |
| --- | --- | --- |
| Request body, path or query fails validation (FastAPI does this) | 422 | `validation_error` |
| Unknown client | 404 | `client_not_found` |
| Unknown URL | 404 | `route_not_found` |
| Business rule violated by the input (invalid amount, blank name) | 422 | e.g. `invalid_amount` |
| Conflict with the current state (insufficient funds) | 409 | e.g. `insufficient_funds` |
| Unexpected bug | 500 | `internal_error` (traceback in the server log) |

**DON'T** return `{"error": ...}` with status 200.
**DON'T** leak stack traces or internal details in responses.

---

## 7. Testing the API

Use `httpx.AsyncClient` with `ASGITransport`: it calls the app in-process, with no real server
or network, and fits the async test setup from [page 7](07-testing.md#10-async-tests). The
fixtures are in [`tests/conftest.py`](../../tests/conftest.py) and build on the existing `bank`
fixture, so API tests get the same fixed clock and fresh storage as the service tests:

```python
@pytest.fixture
def app(bank: Bank) -> FastAPI:
    """A fresh app whose routes use the test's ``bank`` (fixed clock, empty storage)."""
    app = create_app()
    app.dependency_overrides[get_bank] = lambda: bank
    return app


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client that calls ``app`` in-process (no server, no network, no lifespan)."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
```

They live in the root `tests/conftest.py`, not `tests/api/conftest.py`: the test folders have no
`__init__.py`, so mypy would see two top-level modules named `conftest` and stop.

From [`tests/api/test_api_clients.py`](../../tests/api/test_api_clients.py):

```python
async def test_create_client_returns_201_with_the_client(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients", json={"name": "  Ann Smith "})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Ann Smith"  # stripped by the domain
    ...


async def test_create_client_with_blank_name_returns_422_invalid_client_name(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/clients", json={"name": "   "})

    assert_problem(response, status=422, code="invalid_client_name")
```

`assert_problem` (in [`tests/helpers.py`](../../tests/helpers.py)) checks the whole problem
contract in one line: status, `application/problem+json`, `type`, `title`, `detail` and `code`.
Arrange through `bank` when that's shorter (`client = await bank.create_client("Ann Smith")`),
then act and assert through HTTP. Spell URLs out in full (`/api/v1/...`), so every test also
checks the prefix.

Note: `ASGITransport` doesn't run the `lifespan`, which is why the test injects its own `Bank`
through `dependency_overrides`. That's also what keeps tests isolated from each other. The one
test that checks the real lifespan runs it by hand, `async with app.router.lifespan_context(app):`
([`tests/api/test_api_dependencies.py`](../../tests/api/test_api_dependencies.py)).

**Testing a 500.** By default `ASGITransport` re-raises the app's exception into the test, so a
test of the `internal_error` response builds its own client with
`httpx.ASGITransport(app=app, raise_app_exceptions=False)` and gets the response a real server
would send.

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
- [ ] Domain exceptions are mapped to HTTP status codes in `api/errors.py`, as problem
      responses with a stable `code`; routes never raise `HTTPException`.
- [ ] Every route with parameters or a body lists its codes, including `validation_error`, in
      `responses=problem_responses(...)`.
- [ ] Request schemas forbid extra fields and don't repeat domain rules.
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
