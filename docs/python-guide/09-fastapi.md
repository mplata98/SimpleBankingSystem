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
    """Request body of POST /clients: the client and its customer login."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)  # unknown fields: 422
    name: str = Field(description=_NAME_DESCRIPTION, examples=["Ann Smith"])
    username: str = Field(description=..., examples=["ann.smith"])        # rules live in User
    password: Password = Field(description="The initial password: 15 to 128 characters.")


class ClientOut(BaseModel):                          # response schema
    """A client in responses. A client holds no money, so there is no balance."""

    id: UUID
    name: str
    status: ClientStatus

    @classmethod
    def from_domain(cls, client: Client) -> Self:    # alternative constructor, not a mapper class
        return cls(id=client.id, name=client.name, status=client.status)


# routes/clients.py
router = APIRouter(
    prefix="/clients",
    tags=["clients"],
    dependencies=[Depends(require_admin)],           # admins only: section 8
    responses=problem_responses(ErrorCode.NOT_AUTHENTICATED, ErrorCode.FORBIDDEN),
)

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.INVALID_CLIENT_NAME,
        ErrorCode.INVALID_USERNAME,
        ErrorCode.USERNAME_TAKEN,
        ErrorCode.VALIDATION_ERROR,
    ),
)
async def create_client(body: ClientCreate, bank: BankDep, admin: AdminDep) -> ClientOut:
    """Register a new client together with its customer login (username and password)."""
    password_hash = await asyncio.to_thread(hash_password, body.password.get_secret_value())
    client = await bank.create_client(
        body.name, username=body.username, password_hash=password_hash, performed_by=admin.id
    )
    return ClientOut.from_domain(client)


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
- `admin: AdminDep`: the logged-in admin (section 8). The route passes `admin.id` as
  `performed_by`, so `Bank` records who registered the client in the audit log (CR 13).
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

**Pagination: a query model with bounds, and an envelope.** The audit log (CR 13),
`GET /admin/audit-log?limit=&offset=`, uses the same pattern with numeric limits,
`AuditLogQuery` in [`schemas/audit.py`](../../src/banking/api/schemas/audit.py):

```python
class AuditLogQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")  # ?limt=5 is a 422, not a silent default

    limit: int = Field(default=AUDIT_LOG_DEFAULT_LIMIT, ge=1, le=AUDIT_LOG_MAX_LIMIT)
    offset: int = Field(default=0, ge=0)


class AuditLogPageOut(BaseModel):
    items: list[AuditEntryOut]
    total: int
    limit: int
    offset: int


# routes/admin.py
@router.get("/audit-log", responses=problem_responses(ErrorCode.VALIDATION_ERROR))
async def audit_log(page: Annotated[AuditLogQuery, Query()], bank: BankDep) -> AuditLogPageOut:
    return AuditLogPageOut.from_domain(await bank.audit_log(limit=page.limit, offset=page.offset))
```

- **`ge` / `le`** are Pydantic's "greater or equal" / "less or equal" constraints, like Bean
  Validation's `@Min` / `@Max`. `?limit=0` or `?limit=101` is a 422 with `loc`
  `["query", "limit"]`. The bounds are constants in `banking/audit.py`, and `Bank.audit_log`
  checks them too, because Python callers never pass through this model.
- **Lax mode:** Pydantic converts query text to `int`, so `?limit=1.0` is accepted as 1, and
  `?limit=abc` is a 422. A repeated parameter takes the last value. Both are normal FastAPI
  behaviour.
- **The response is an envelope, not a bare array.** `GET /clients` returns `[...]`, which
  can't grow: adding `total` later would break every client. `{"items": [...], "total": 3,
  "limit": 50, "offset": 0}` says when to stop paging, and new fields can be added safely.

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

Shared objects (the settings, the `Bank`, later perhaps a database connection) are created once
when the app starts. From [`src/banking/api/main.py`](../../src/banking/api/main.py)
(`API_PREFIX` comes from [`api/paths.py`](../../src/banking/api/paths.py)):

```python
from banking.api.paths import API_PREFIX   # "/api/v1"

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build everything the app needs at startup (the composition root)."""
    settings = Settings()  # type: ignore[call-arg]  # fields come from the environment (section 8)
    storage = InMemoryStorage()
    bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))  # clock: utc_now
    admin_hash = await asyncio.to_thread(hash_password, settings.admin_password.get_secret_value())
    await bank.create_admin(settings.admin_username, admin_hash)
    await asyncio.to_thread(warm_up)  # the dummy hash, so unknown-user logins aren't faster
    app.state.settings = settings
    app.state.bank = bank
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
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(me.router, prefix=API_PREFIX)
    app.include_router(clients.router, prefix=API_PREFIX)
    ...                                          # accounts, transfers, admin
    register_exception_handlers(app)
    use_problem_media_type(app.openapi())  # section 6
    return app

app = create_app()  # for `fastapi dev src/banking/api/main.py`; tests never use it
```

In Spring terms, `create_app()` is the `@Configuration`, the lifespan is `@PostConstruct` /
`@PreDestroy`, and `Depends(get_bank)` is constructor injection, without a container. The
module-level `app` exists only because `fastapi dev` needs a variable to import; building it does
no I/O and reads no environment variable: the settings and the `Bank` only exist once the server
runs the lifespan.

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
def app(bank: Bank, settings: Settings) -> FastAPI:
    """A fresh app whose routes use the test's ``bank`` (fixed clock, empty storage)."""
    app = create_app()
    app.dependency_overrides[get_bank] = lambda: bank
    app.dependency_overrides[get_settings] = lambda: settings
    return app


def http_client(app: FastAPI, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    """An HTTP client that calls ``app`` in-process (no server, no network, no lifespan)."""
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers)


@pytest.fixture
async def api(app: FastAPI, admin: User, settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client logged in as the **admin**, who may call every endpoint."""
    async with http_client(app, bearer(admin, settings)) as client:
        yield client
```

Since CR 11 every endpoint except the login needs a token, so there are three clients that
differ only in who they are: **`api`** (the admin, used by most tests: they test what an
endpoint does, not who may call it), **`customer_api`** (Ann Smith, the owner of
`opened_account`) and **`anonymous_api`** (no token). `bearer(user, settings)` in
`tests/helpers.py` *mints* a token with `create_access_token` instead of logging in, so no test
pays for an Argon2 verify unless it tests the login itself. See
[page 7, section 10](07-testing.md#api-tests).

They live in the root `tests/conftest.py`, not `tests/api/conftest.py`: the test folders have no
`__init__.py`, so mypy would see two top-level modules named `conftest` and stop.

From [`tests/api/test_api_clients.py`](../../tests/api/test_api_clients.py), where
`client_body()` is a valid body with a name, a username and a password:

```python
async def test_create_client_returns_201_with_the_client(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/v1/clients", json=client_body(name="  Ann Smith "))

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Ann Smith"  # stripped by the domain
    ...


async def test_create_client_with_blank_name_returns_422_invalid_client_name(
    api: httpx.AsyncClient,
) -> None:
    response = await api.post("/api/v1/clients", json=client_body(name="   "))

    assert_problem(response, status=422, code="invalid_client_name")
```

`assert_problem` (in [`tests/helpers.py`](../../tests/helpers.py)) checks the whole problem
contract in one line: status, `application/problem+json`, `type`, `title`, `detail` and `code`.
Arrange through `bank` when that's shorter (`client = await add_client(bank, "Ann Smith")`),
then act and assert through HTTP. Spell URLs out in full (`/api/v1/...`), so every test also
checks the prefix.

Note: `ASGITransport` doesn't run the `lifespan`, which is why the test injects its own `Bank`
through `dependency_overrides`. That's also what keeps tests isolated from each other. The
tests that check the real lifespan run it by hand, `async with app.router.lifespan_context(app):`,
after setting the `BANKING_*` variables with `monkeypatch.setenv`
([`tests/api/test_api_dependencies.py`](../../tests/api/test_api_dependencies.py)).

**Testing a 500.** By default `ASGITransport` re-raises the app's exception into the test, so a
test of the `internal_error` response builds its own client with
`httpx.ASGITransport(app=app, raise_app_exceptions=False)` and gets the response a real server
would send.

**DO** test the HTTP contract: status codes, response bodies, validation errors, error mapping.
**DON'T** re-test every business rule through HTTP; those are covered by the service and domain
tests. One API test per rule's error mapping is enough.

---

## 8. Authentication and authorization

CR 11 adds logins and roles. Two words that are easy to mix up:

- **Authentication** answers "who are you?". Only the HTTP layer sees a token, so it lives at
  the edge: a dependency turns the `Authorization` header into a `User`, or answers **401**.
- **Authorization** answers "may you do this?". Here it comes in two kinds. A **role** check
  depends only on the endpoint ("`/clients` is for admins", **403** otherwise). An **ownership**
  check depends on the data ("is this account yours?"), so it lives where the account is loaded:
  in `Bank`.

### The OAuth2 password flow

The client sends a **form** (not JSON, because OAuth2 says so) with `username` and `password`
to `POST /api/v1/auth/token`, and gets back a token:

```python
# routes/auth.py
@router.post("/token", responses=problem_responses(ErrorCode.NOT_AUTHENTICATED, ErrorCode.VALIDATION_ERROR))
async def log_in(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],   # Depends(): FastAPI builds the form
    bank: BankDep,
    settings: SettingsDep,
    response: Response,
) -> TokenOut:
    user = await authenticate(bank, form.username, form.password)
    token = create_access_token(user.id, secret_key=..., lifetime=..., now=utc_now())
    response.headers["Cache-Control"] = "no-store"           # RFC 6749 §5.1
    return TokenOut(access_token=token, expires_in=...)
```

Every later request sends `Authorization: Bearer <token>`. In
[`api/security.py`](../../src/banking/api/security.py), `authenticate` verifies the password
with Argon2id (pwdlib) in a worker thread ([page 8, section 6](08-async.md#6-never-block-the-event-loop)).
An unknown username, a wrong password and an inactive user all give the same 401, and an
unknown username is still verified against a dummy hash, so not even the response time tells
an attacker which usernames exist.

### JWT: what is in the token, and the pinned algorithm

A JWT is three base64url parts, `header.claims.signature`. Ours is signed with HS256 (an HMAC
with the server's secret key) and holds only `sub` (the user ID, as a string), `iat` and `exp`:

```python
jwt.decode(token, secret_key, algorithms=[ALGORITHM], options={"require": ["exp", "iat", "sub"]})
```

- **`algorithms=` is pinned, never read from the token.** The header says which algorithm
  signed it, and an attacker writes the header. A token with `"alg": "none"` (no signature) or
  signed with a different algorithm is rejected because the list says `["HS256"]`. The tests
  try both.
- **No role in the token.** The user is loaded on every request, so a deactivated or demoted
  user loses access at once, not 30 minutes later.
- The claims are **signed, not encrypted**: anyone can read them, so nothing secret goes in.

### Dependencies for the current user and the role

From [`api/dependencies.py`](../../src/banking/api/dependencies.py):

```python
oauth2_scheme: Final = OAuth2PasswordBearer(tokenUrl=TOKEN_URL, auto_error=False)

async def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme)], bank: BankDep, settings: SettingsDep
) -> User:
    if not token:
        raise AuthenticationError(NOT_AUTHENTICATED)          # -> 401 not_authenticated
    user_id = decode_access_token(token, secret_key=settings.jwt_secret_key.get_secret_value())
    ...                                                        # load the user; inactive -> 401

type CurrentUserDep = Annotated[User, Depends(get_current_user)]

async def require_admin(user: CurrentUserDep) -> User:
    if user.role is not Role.ADMIN:
        raise PermissionDeniedError()                          # -> 403 forbidden
    return user

type AdminDep = Annotated[User, Depends(require_admin)]
```

- **`auto_error=False`.** By default `OAuth2PasswordBearer` raises its own `HTTPException(401)`
  for a missing header, which our handler would report as `http_error`. With `False` it
  returns `None`, and we raise `AuthenticationError`, so every 401 is `not_authenticated` from
  one table (with a `WWW-Authenticate: Bearer` header). The scheme still shows in OpenAPI, which
  gives `/docs` its **Authorize** button.
- **Dependencies of dependencies.** `require_admin` depends on `get_current_user`, which
  depends on the token, the `Bank` and the settings. FastAPI resolves the chain and **caches
  each dependency per request**, so a route that has both the router's `require_admin` and an
  `admin: AdminDep` parameter runs it once.
- **`async def` for a dependency that awaits nothing** (`require_admin`): FastAPI runs a plain
  `def` dependency in a worker thread, a thread hop for one comparison.

A route asks for the user like for any other dependency:

```python
@router.post("/{account_id}/deposits", ...)
async def deposit(account_id: UUID, body: MoneyIn, bank: BankDep, user: CurrentUserDep) -> TransactionOut:
    money = Money.parse(body.amount, body.currency)
    return TransactionOut.from_domain(await bank.deposit(account_id, money, actor=user))
```

### Role checks on the router

```python
router = APIRouter(prefix="/clients", tags=["clients"], dependencies=[Depends(require_admin)])
```

`dependencies=` on the router runs `require_admin` for **every** route of the router, including
routes a later CR adds, so a new admin route can't forget the check. In Spring Security terms,
it is `requestMatchers("/clients/**").hasRole("ADMIN")`.

**One admin route on a router open to customers.** The `/accounts` router is for every
logged-in user, but closing an account (CR 14) is for admins only. Putting `require_admin` on
the router would lock customers out of their own accounts, so the one route asks for the admin
itself, in [`routes/accounts.py`](../../src/banking/api/routes/accounts.py):

```python
@router.post("/{account_id}/close", responses=problem_responses(ErrorCode.FORBIDDEN, ...))
async def close_account(account_id: UUID, bank: BankDep, admin: AdminDep) -> AccountOut:
    account = await bank.close_account(account_id, performed_by=admin.id)
    return AccountOut.from_domain(account)
```

`AdminDep` both checks the role and hands the route the admin, whose ID is recorded as
`performed_by`. Because dependencies run before the path is validated (below), a customer who
sends `/accounts/not-a-uuid/close` still gets a 403, not a 422; a test pins that too. List
`ErrorCode.FORBIDDEN` in the route's `responses=`, since the router's own responses don't
mention it.

### Ownership: "not yours" is "not found"

A customer may use only their own accounts. Another customer's account gives **404
`account_not_found`, exactly like an unknown ID**, so account IDs can't be probed. That check is
in `Bank`, in one function that every account lookup uses:

```python
def _require_access(actor: User, account: Account) -> None:
    if not actor.can_operate(account):
        raise AccountNotFoundError(account.id)   # the same exception and message as "unknown"
```

`Bank` already loads the account, so the check costs nothing extra, it is tested without HTTP,
and "not yours" and "not found" can't drift apart. An API dependency that loaded the account
first would duplicate the lookup and leave `Bank` callable without any check.

### Dependencies run before the body is validated

FastAPI resolves dependencies **before** it validates the path, query and body. So an anonymous
`POST /clients` with an invalid body is a 401, and a customer's is a 403, never a 422: the
schema of an admin endpoint is not reported to someone who may not call it. Spring's security
filter chain runs before `@Valid` for the same effect. (Only a body that isn't JSON at all is
rejected first.) This is current FastAPI behaviour rather than a documented promise, so a test
pins it.

### Required headers: the Idempotency-Key (CR 12)

A header is a route parameter like a query parameter, declared with `Header(...)`. The three
money routes require an `Idempotency-Key`, declared once as a type in
[`api/idempotency.py`](../../src/banking/api/idempotency.py) and used like `BankDep`:

```python
type IdempotencyKeyHeader = Annotated[
    str,
    Header(
        alias="Idempotency-Key",                 # the name clients write; lookup ignores case
        pattern=f"^{IDEMPOTENCY_KEY_PATTERN.pattern}$",  # anchored: Pydantic's pattern searches
        max_length=MAX_IDEMPOTENCY_KEY_LENGTH,
        description="Required. A unique value per operation (a UUID is recommended)...",
    ),
]

async def deposit(account_id: UUID, body: MoneyIn, bank: BankDep, user: CurrentUserDep,
                  idempotency_key: IdempotencyKeyHeader) -> TransactionOut:
    money = Money.parse(body.amount, body.currency)
    transaction = await bank.deposit(account_id, money, actor=user, idempotency_key=idempotency_key)
    return TransactionOut.from_domain(transaction)
```

- **No default makes it required.** A missing header is a `422 validation_error` whose entry has
  `loc` `["header", "Idempotency-Key"]` and `type` `missing`, reported together with any body
  errors. Without the `alias`, FastAPI would derive the name from the parameter
  (`idempotency-key`) and `/docs` and the error `loc` would show that.
- **Anchor the pattern.** Pydantic's `pattern` is a *search* (its Rust regex engine has no
  full match), so `[!-~]{1,255}` alone would accept `"a b"` (it contains a match). `^...$` makes
  it a full match.
- **Why the route doesn't check the key itself.** The work, "have I seen this key, and if not,
  move the money *and* remember the key", must be atomic, so it belongs where the unit of work
  and the locks are: in `Bank`. A middleware would also run before authentication, so it
  wouldn't know whose key it is. The edge only says "present and well-formed".
- **Testing it.** Headers are a dict argument: `await api.post(path, json=body,
  headers={"Idempotency-Key": key})`; `tests/helpers.py` has `idempotency_header()` with a fresh
  UUID. A non-ASCII value must be sent as `bytes`, because httpx encodes `str` header values as
  ASCII and would fail in the client before the request is sent.

### Settings from the environment

The JWT key and the first admin's password are secrets: they come from environment variables,
never from the code. [`api/settings.py`](../../src/banking/api/settings.py) uses
**pydantic-settings** (Spring's `@ConfigurationProperties`):

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BANKING_", env_file=".env", extra="ignore", frozen=True,
        hide_input_in_errors=True,
    )

    jwt_secret_key: SecretStr                  # BANKING_JWT_SECRET_KEY, required
    admin_username: str = "admin"              # BANKING_ADMIN_USERNAME, checked below
    admin_password: Password                   # BANKING_ADMIN_PASSWORD, required
    access_token_minutes: int = Field(default=30, ge=1, le=1440)

    @field_validator("admin_username")
    @classmethod
    def check_admin_username(cls, value: str) -> str:
        try:
            return normalize_username(value)     # the domain's rule, from banking.user
        except InvalidUsernameError as error:
            raise ValueError(error.reason) from None   # pydantic: a field error
```

- **One rule, checked at the edge.** `check_admin_username` reuses the domain's
  `normalize_username` rather than repeating the pattern, and turns its error into a
  `ValueError`, which pydantic reports as an error on `admin_username`. Without it a bad name
  would still stop the server, but later and as an `InvalidUsernameError` from `create_admin`
  that names no variable.
- **Read in the lifespan, never at import**, so importing the app needs no secrets, and a
  missing one stops the server at startup (fail fast).
- **`SecretStr`** shows `'**********'` in `repr` and `str`, so a logged `Settings` (or a logged
  `ClientCreate` with its `password`) leaks nothing. `.get_secret_value()` is the one explicit
  way to read it.
- **`hide_input_in_errors` vs the `FieldError` allow-list.** `hide_input_in_errors=True` only
  changes the *text* of a `ValidationError` (what a traceback prints); `exc.errors()` still
  holds the input. What keeps a rejected password out of an HTTP response is `errors.py`,
  which copies only `loc`, `msg` and `type` into each `FieldError` (section 6).
- **One `# type: ignore[call-arg]`.** mypy sees `Settings()` without its required fields; it
  can't know pydantic-settings fills them from the environment. The pydantic mypy plugin would
  know, but it also loosens the constructor checks of every schema (`init_typed = false` by
  default), so one justified ignore is the smaller change.
- **Tests pass every field** to `Settings(...)`: init arguments win over the environment and
  `.env`, so the test settings can't be changed by the developer's machine. The tests that do
  read the environment start from a `clean_environment` fixture
  ([page 7, section 10](07-testing.md#api-tests)).

How to set the variables locally: [development.md](../project/development.md#configuration).

**DO** check roles with router-level dependencies and ownership where the data is loaded.
**DO** pin the JWT algorithms when decoding, and keep secrets in `SecretStr` settings.
**DON'T** put the role (or anything secret) in the token, or raise `HTTPException(401)` in routes.

---

## 9. Running the app

```bash
fastapi dev src/banking/api/main.py     # development: auto-reload
fastapi run src/banking/api/main.py     # production-style
```

Both need the `BANKING_*` variables ([development.md](../project/development.md#configuration)).
Then open <http://127.0.0.1:8000/docs> for interactive Swagger documentation generated from
your type hints, and log in with **Authorize**. (`fastapi` is the CLI from the
`fastapi[standard]` extra; it runs Uvicorn.)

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
- [ ] Every route except the login needs a token (`CurrentUserDep`, or the router's
      `require_admin`); ownership is checked in `Bank`, never only in a route.
- [ ] Secrets come from `Settings` (`SecretStr`), never from code or committed files.

## Further reading

- [FastAPI tutorial](https://fastapi.tiangolo.com/tutorial/)
- [FastAPI: Bigger applications (APIRouter)](https://fastapi.tiangolo.com/tutorial/bigger-applications/)
- [FastAPI: Lifespan events](https://fastapi.tiangolo.com/advanced/events/)
- [FastAPI: Async tests](https://fastapi.tiangolo.com/advanced/async-tests/)
- [FastAPI: Testing dependencies with overrides](https://fastapi.tiangolo.com/advanced/testing-dependencies/)
- [FastAPI: OAuth2 with password (and hashing), Bearer with JWT tokens](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)
- [FastAPI: Settings and environment variables](https://fastapi.tiangolo.com/advanced/settings/)
- [PyJWT documentation](https://pyjwt.readthedocs.io/en/stable/)
- [Pydantic documentation](https://docs.pydantic.dev/latest/)

---

<sub>← [8. Async with asyncio](08-async.md) · [Guide index](README.md) · [10. Databases with SQLAlchemy](10-sqlalchemy.md) →</sub>
