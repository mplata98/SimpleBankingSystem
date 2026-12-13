# Plan for CR-009: API foundation, errors and client endpoints

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR adds the **HTTP layer**, `src/banking/api/`, on top of the async `Bank` from CR 05 to
CR 08. Nothing below `api/` changes.

- **The app:** `create_app()` builds a `FastAPI` app. Its `lifespan` creates one
  `InMemoryStorage` and one `Bank` at startup and stores the `Bank` on `app.state`. Routes receive
  it through `Depends(get_bank)`. A module-level `app = create_app()` exists for `fastapi dev`.
- **Six endpoints, all under `/api/v1`:** create, list, get and rename (PATCH) clients; open an
  account for a client (currency plus an optional initial balance); get an account. Each route
  validates its input with a Pydantic schema, makes one `await bank.x(...)` call and returns a
  response schema.
- **One error format for everything:** every error response is an RFC 9457 problem
  (`application/problem+json`) with `type`, `title`, `status`, `detail` and our stable `code`.
  This covers our domain exceptions and FastAPI's own errors: unknown route (`route_not_found`),
  wrong method (`method_not_allowed`), request validation (`validation_error`) and unexpected
  bugs (`internal_error`). The mapping lives in one module, `api/errors.py`.
- **Documented errors:** a new page, `docs/project/api-errors.md`, explains each HTTP status in
  plain language and each of our codes under it. The problem `type` is the relative URI
  reference `/problems/<code>`, and the page documents each code under a heading with that
  code as its anchor. Every route lists its codes in OpenAPI, so `/docs` shows them.
- **Money in JSON is a string:** `{"amount": "100.50", "currency": "USD"}`, always two
  decimals, never a JSON number. Request amounts are accepted only as strings.
- **Tests:** in-process with `httpx.AsyncClient` + `ASGITransport`, with `get_bank` overridden
  to the existing `bank` fixture (fixed clock, fresh storage per test).

Earlier notes this plan picks up:

- **CR 05 note / follow-up 5:** IDs are declared as `UUID` path parameters, so a malformed ID is
  a 422 from FastAPI and `Bank` never sees a string (its `TypeError` would be a 500).
  `PATCH /clients/{id}` returns what `rename_client` returns (CR 05 Q4: the renamed `Client`).
- **CR 05 / guide 06 §4:** the `lifespan` is the composition root:
  `storage = InMemoryStorage()` and `Bank(new_uow=lambda: InMemoryUnitOfWork(storage))`.
- **CR 05 Q2:** `open_account` takes a required `Money`; the schema supplies `"0.00"` as the
  default.
- **CR 07 / CR 08 notes:** they plan the exception mappings `422 same_account_transfer`,
  `422 invalid_transfer_title`, `409 insufficient_funds` and `404 account_not_found` for CR 10.
  This plan maps **every existing** `BankingError` now (Q2), so CR 10 adds routes, not mappings.
- **CR 06 follow-up 4** (unknown account IDs grow the lock registry) belongs to CR 10, which adds
  the deposit and withdrawal routes. `GET /accounts/{id}` takes no lock, so it is unaffected.

**CR 16 is out of scope:** the owner dropped it. Nothing here is planned for a database.

Out of scope (from the request): authentication and roles (CR 11). Until then every endpoint is
open. Also not here: money operations, statements and the report over HTTP (CR 10),
idempotency (CR 12).

## Open questions

The owner pre-approved plans on autopilot. Each default below is the one the plan uses.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | What URI is the problem `type`? | **A relative URI reference, `/problems/<code>`** (for example `/problems/account_not_found`), built from one constant, `PROBLEM_TYPE_PREFIX = "/problems/"` in `errors.py`. RFC 9457 §3.1.1 allows a relative reference, and a type URI doesn't have to be dereferenceable. `docs/project/api-errors.md` explains the scheme at the top and documents each code under a ``### `<code>` `` heading, whose anchor is the code. **No repository URL (owner or repo name) appears in code or docs** (orchestrator decision on plan review 1, M1), so the private-data rule doesn't come up. The owner can switch to an absolute URL later (for example a docs site, or the GitHub page of `api-errors.md`) by changing the one constant; tests build expected values from it. **Deviation from the CR's wording (plan review 2, S1):** the CR says the `type` "links to" `api-errors.md`. A relative `/problems/<code>` *names* the code's heading in that page but is not a clickable link; a client that follows it gets a 404 `route_not_found`. Switching the constant to an absolute URL restores a real link. |
| Q2 | Map only the errors CR 09's routes can raise, or all of them? | **All existing `BankingError` subclasses**, following the architecture table: not found → 404, `InsufficientFundsError` / `AccountClosedError` → 409, the rest → 422. One complete table is easier to review than one that grows per CR. A test fails if a new subclass (for example CR 14's) has no mapping. The doc page marks the codes that only CR 10's routes can produce. |
| Q3 | Codes for FastAPI's own errors? | `404 route_not_found` (from the request), **`405 method_not_allowed`** (new; the request names "wrong method" but no code), `422 validation_error`, **`500 internal_error`**, and **`http_error`** for any other framework `HTTPException` (it keeps the framework's status). `architecture.md`'s table gets the new codes. |
| Q4 | What does a validation problem contain? | **The standard members plus an `errors` list** of `{loc, msg, type}` per problem, from Pydantic. `input` and `ctx` are left out on purpose: `input` echoes what the user sent (names are personal data, and in CR 11 the login form carries a password), and `ctx` can hold values that are not JSON. RFC 9457 §3.2 allows extension members like this. `msg` is **not** promised to be input-free: some Pydantic messages quote a character of the input (a bad UUID gives "invalid character: found `n` at 0"), so `api-errors.md` doesn't claim otherwise. |
| Q5 | How does money look in a response? | **A nested object, `{"amount": "100.50", "currency": "USD"}`** (`MoneyOut`), always with two decimals: `Money` keeps the exponent it was given, so `Decimal("100")` must still print `"100.00"`. On an account the currency appears twice (`currency` and `balance.currency`). That is accepted, because CR 10's transactions reuse `MoneyOut` for `amount` and `balance_after`, and CR 10's request shape is the same pair. |
| Q6 | How is a request amount validated? | **The schema checks the shape and the domain checks the rules.** `AmountIn` is a `str` matching `^-?[0-9]+(\.[0-9]+)?$` (at most 32 characters). So a JSON number, `"abc"`, `"1e5"`, `" 10"`, `"10\n"` or non-ASCII digits are a 422 `validation_error`. More than two decimals, a negative opening balance or an amount above `MAX_AMOUNT` reach `Money.parse` / `Account.open` and come back as 422 `invalid_amount`, with the domain's own message. The digit rule is written as `[0-9]`, not `\d`: Pydantic's Rust regex engine treats `\d` as any Unicode digit (confirmed in plan review 1: with `\d`, `"١٠٠"` opens an account at `"100.00"`), and `Decimal("١٠")` is 10. |
| Q7 | Should the name be validated in the schema too (`min_length` / `max_length`)? | **No, only in the domain.** Pydantic counts the length *before* stripping, so `"   "` would pass the schema and `" " * 5 + "A" * 100` would fail it, although `Client` accepts the second. Two rules that disagree are worse than one. A blank or too-long name is a 422 `invalid_client_name` from `Client`. The field has a `description` and an example for `/docs`. |
| Q8 | Unknown fields in a request body? | **Rejected** (`model_config = ConfigDict(extra="forbid")` on every request schema), giving a 422 `validation_error`. Pydantic ignores extra fields by default, so a misspelled `"initial_balanse": "500.00"` would open an account at zero and answer 201. |
| Q9 | Shape of `GET /clients`? | **A bare JSON array** of clients in creation order, without pagination (the request asks for none; CR 13's audit log is the only paginated endpoint). Wrapping it later (`{"items": [...]}`) would be a breaking change; this is noted under Risks. |
| Q10 | Extras: a `Location` header on 201, and `GET /clients/{id}/accounts`? | **Neither.** The request doesn't ask for them, and CR 11's `GET /me/accounts` covers customers. Both are cheap to add later without breaking anything. |
| Q11 | A malformed UUID in the path: 404 or 422? | **422 `validation_error`**, which is what FastAPI does for a `UUID` parameter and what guide 09 §3 documents. `loc` is `["path", "client_id"]`. |
| Q12 | OpenAPI: FastAPI puts a `model=` response under `application/json`. | **Relabel it.** FastAPI places an additional response's schema under the route's response media type ([`fastapi/openapi/utils.py`](https://github.com/fastapi/fastapi/blob/master/fastapi/openapi/utils.py): `media_type = route_response_media_type or "application/json"`). `create_app()` generates the schema once and moves every 4xx/5xx body to `application/problem+json` (`use_problem_media_type`). FastAPI skips its default 422 (`HTTPValidationError`) when a route declares its own 422. A whole-document test checks that `HTTPValidationError` never appears, so a route that forgets `validation_error` can't get FastAPI's schema relabelled as a problem (plan review 1, S3). |
| Q13 | Are `/docs` and `/openapi.json` under `/api/v1` too? | **No, they stay at the root**, where FastAPI puts them and where `CLAUDE.md` and guide 09 §8 point. "All routes" in the request means the API's own routes, and a test pins that every API route starts with `/api/v1`. |
| Q14 | `pydantic`: a direct dependency, and the mypy plugin? | **A direct dependency, no plugin.** `api/` imports `pydantic` directly, so `pyproject.toml` declares `pydantic>=2.14` instead of relying on FastAPI's transitive requirement. **No `pydantic.mypy` plugin:** Pydantic v2's `BaseModel` uses `@dataclass_transform` ([PEP 681](https://peps.python.org/pep-0681/)), so mypy already builds a typed `__init__` for each model. `ClientOut(nmae="x")` is a `call-arg` error and `ClientOut(name=1)` an `arg-type` error without any plugin (checked in plan review 1 with mypy 2.4.1 and Pydantic 2.14.4). The plugin with its default settings would be *looser* (`init_typed = false` accepts `name=1`, because Pydantic coerces at runtime), and its strict settings mostly give back what `dataclass_transform` already gives. `starlette` is not declared: FastAPI pins a compatible range, and FastAPI's docs import `HTTPException` from it. |

## Design

**Layer:** API only (new `src/banking/api/` package). No domain, repository, unit-of-work or
`Bank` change. **No change to the architecture:** this CR implements the "HTTP API (FastAPI)"
section as written. It adds three codes to the errors table (Q3) and fills in details.
`banking/__init__.py` does **not** import `banking.api`, so `import banking` keeps working
without FastAPI loaded, and the domain stays free of web imports.

The snippets below are compacted for reading; `ruff format` wraps anything over 100 characters.

```
src/banking/api/
├── __init__.py          # docstring only: "HTTP layer (FastAPI). Only this package imports fastapi/pydantic."
├── main.py              # API_PREFIX, lifespan(), create_app(), app
├── dependencies.py      # get_bank(), BankDep
├── errors.py            # PROBLEM_TYPES, DOMAIN_ERROR_CODES, ProblemResponse, handlers, OpenAPI helpers
├── routes/
│   ├── __init__.py      # docstring only
│   ├── clients.py       # router: POST/GET /clients, GET/PATCH /clients/{id}, POST /clients/{id}/accounts
│   └── accounts.py      # router: GET /accounts/{id}
└── schemas/
    ├── __init__.py      # docstring only
    ├── problems.py      # ErrorCode (StrEnum), FieldError, Problem
    ├── money.py         # AmountIn (type alias of an annotated str), MoneyOut
    ├── clients.py       # ClientCreate, ClientRename, ClientOut
    └── accounts.py      # AccountOpen, AccountOut
```

`open_account` sits in the **clients** router because its URL is under `/clients/{id}`, and it
returns an `AccountOut`. Routers own URL prefixes; schemas are grouped by resource.

### `main.py`: composition root and app factory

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
        # App-wide: every operation documents a possible 500 internal_error.
        responses=problem_responses(ErrorCode.INTERNAL_ERROR),
    )
    app.include_router(clients.router, prefix=API_PREFIX)
    app.include_router(accounts.router, prefix=API_PREFIX)
    register_exception_handlers(app)
    # FastAPI caches the generated document in app.openapi_schema, so relabelling it once here
    # changes what /openapi.json and /docs serve (Q12).
    use_problem_media_type(app.openapi())
    return app


app = create_app()  # for `fastapi dev src/banking/api/main.py`; tests never use it
```

Creating the app object at import time is fine: it does no I/O, and the `Bank` itself is only
created when the server runs the lifespan. `__version__` comes from `banking`. FastAPI merges
the app-level `responses=` into every route's own (plan review 1, N5).

### `dependencies.py`

```python
def get_bank(request: Request) -> Bank:
    """Return the Bank that the lifespan created for this app."""
    bank: Bank = request.app.state.bank  # request.app is typed Any: name the type once, here
    return bank


type BankDep = Annotated[Bank, Depends(get_bank)]
```

`BankDep` uses the 3.12 `type` statement, as guide 06 §8 asks for every alias. FastAPI 0.168
and Pydantic 2.14 unwrap the resulting `TypeAliasType` and find the `Depends` inside. Plan
review 1 confirmed this at runtime, with `dependency_overrides[get_bank]`, and under mypy strict
and ruff (S2).

### `schemas/problems.py`: the error contract

```python
class ErrorCode(StrEnum):
    """Stable, machine-readable reasons for an error response (documented in api-errors.md)."""

    ROUTE_NOT_FOUND = "route_not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    HTTP_ERROR = "http_error"
    VALIDATION_ERROR = "validation_error"
    INTERNAL_ERROR = "internal_error"
    CLIENT_NOT_FOUND = "client_not_found"
    ACCOUNT_NOT_FOUND = "account_not_found"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    ACCOUNT_CLOSED = "account_closed"
    INVALID_AMOUNT = "invalid_amount"
    CURRENCY_MISMATCH = "currency_mismatch"
    INVALID_CLIENT_NAME = "invalid_client_name"
    INVALID_TRANSFER_TITLE = "invalid_transfer_title"
    SAME_ACCOUNT_TRANSFER = "same_account_transfer"


class FieldError(BaseModel):
    """One request validation problem: where (loc), what (msg) and Pydantic's error type."""

    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """An RFC 9457 problem details body, plus our stable ``code``."""

    type: str  # relative URI reference "/problems/<code>"; each code is documented in api-errors.md
    title: str
    status: int
    detail: str
    code: ErrorCode
    errors: list[FieldError] | None = None  # validation_error only; omitted otherwise
```

`ErrorCode` lives with the schema, not in `errors.py`, because it is part of the HTTP contract,
and `errors.py` imports `Problem` (the other way round would be a circular import). As a field
type it shows up in OpenAPI as an `enum`, so `/docs` lists every code, including the framework
codes that no single route declares. A field named `type` is fine inside a class body; it only
shadows the builtin there.

### `errors.py`: one place for every error

```python
PROBLEM_JSON: Final = "application/problem+json"
PROBLEM_TYPE_PREFIX: Final = "/problems/"  # problem type = PROBLEM_TYPE_PREFIX + code (Q1)


@dataclass(frozen=True, slots=True)
class ProblemType:
    """The fixed parts of a problem type that we choose: HTTP status and short title."""

    status: HTTPStatus
    title: str


# Codes whose status we choose.
PROBLEM_TYPES: Final[Mapping[ErrorCode, ProblemType]] = {
    ErrorCode.VALIDATION_ERROR: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Request validation failed"),
    ErrorCode.INTERNAL_ERROR: ProblemType(HTTPStatus.INTERNAL_SERVER_ERROR, "Internal server error"),
    ErrorCode.CLIENT_NOT_FOUND: ProblemType(HTTPStatus.NOT_FOUND, "Client not found"),
    ErrorCode.ACCOUNT_NOT_FOUND: ProblemType(HTTPStatus.NOT_FOUND, "Account not found"),
    ErrorCode.INSUFFICIENT_FUNDS: ProblemType(HTTPStatus.CONFLICT, "Insufficient funds"),
    ErrorCode.ACCOUNT_CLOSED: ProblemType(HTTPStatus.CONFLICT, "Account closed"),
    ErrorCode.INVALID_AMOUNT: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid amount"),
    ...  # currency_mismatch, invalid_client_name, invalid_transfer_title, same_account_transfer: 422
}

# Codes that keep the framework's status, so they are not in PROBLEM_TYPES. Every ErrorCode is
# in exactly one of the two (test_every_error_code_has_exactly_one_status_source).
FRAMEWORK_ERROR_CODES: Final = frozenset(
    {ErrorCode.ROUTE_NOT_FOUND, ErrorCode.METHOD_NOT_ALLOWED, ErrorCode.HTTP_ERROR}
)

_HTTP_ERROR_CODES: Final[Mapping[int, ErrorCode]] = {
    HTTPStatus.NOT_FOUND: ErrorCode.ROUTE_NOT_FOUND,
    HTTPStatus.METHOD_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
}

DOMAIN_ERROR_CODES: Final[Mapping[type[BankingError], ErrorCode]] = {
    ClientNotFoundError: ErrorCode.CLIENT_NOT_FOUND,
    AccountNotFoundError: ErrorCode.ACCOUNT_NOT_FOUND,
    InsufficientFundsError: ErrorCode.INSUFFICIENT_FUNDS,
    AccountClosedError: ErrorCode.ACCOUNT_CLOSED,
    InvalidAmountError: ErrorCode.INVALID_AMOUNT,
    CurrencyMismatchError: ErrorCode.CURRENCY_MISMATCH,
    InvalidClientNameError: ErrorCode.INVALID_CLIENT_NAME,
    InvalidTransferTitleError: ErrorCode.INVALID_TRANSFER_TITLE,
    SameAccountTransferError: ErrorCode.SAME_ACCOUNT_TRANSFER,
}


class ProblemResponse(JSONResponse):
    """A JSON response labelled application/problem+json (RFC 9457)."""

    media_type = PROBLEM_JSON


def register_exception_handlers(app: FastAPI) -> None:
    """Turn every error into a problem response: domain errors, FastAPI's own, and bugs."""

    @app.exception_handler(BankingError)
    async def handle_banking_error(request: Request, exc: BankingError) -> ProblemResponse:
        return _known_problem(DOMAIN_ERROR_CODES[type(exc)], str(exc))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> ProblemResponse:
        errors = [FieldError(loc=list(e["loc"]), msg=e["msg"], type=e["type"]) for e in exc.errors()]
        return _known_problem(
            ErrorCode.VALIDATION_ERROR, "The request is not valid; see errors.", errors=errors
        )

    # Starlette's HTTPException, not FastAPI's subclass: the router raises Starlette's for an
    # unknown route (404) and a wrong method (405), and a handler only matches its class or a
    # subclass of it.
    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> ProblemResponse:
        ...  # code from _HTTP_ERROR_CODES (else HTTP_ERROR); status = exc.status_code;
        # title = HTTPStatus(code).phrase if code in HTTPStatus else "Error" (unusual codes
        # such as 499 aren't HTTPStatus members); detail: "No route matches /path" (404),
        # "Method DELETE is not allowed for /path" (405), else exc.detail;
        # headers=exc.headers (keeps the 405's Allow header and CR 11's WWW-Authenticate)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> ProblemResponse:
        # Never str(exc): it may hold internals. Starlette re-raises the exception after
        # sending this response, so the server still logs the traceback.
        return _known_problem(ErrorCode.INTERNAL_ERROR, "An unexpected error occurred.")


def _known_problem(
    code: ErrorCode, detail: str, *, errors: list[FieldError] | None = None
) -> ProblemResponse:
    """Build the problem response for a code in PROBLEM_TYPES."""


def _problem_response(
    *,
    status: int,
    code: ErrorCode,
    title: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
    errors: list[FieldError] | None = None,
) -> ProblemResponse:
    """The one place a problem body is built (type = PROBLEM_TYPE_PREFIX + code).

    Uses Problem(...).model_dump(mode="json", exclude_none=True).
    """


def problem_responses(*codes: ErrorCode) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses=`` for a route: one entry per status, model Problem, codes in the description.

    The return type is FastAPI's own type for ``responses=`` (its values are free-form OpenAPI).
    """


def use_problem_media_type(openapi_schema: dict[str, Any]) -> None:
    """Move every 4xx/5xx response body in the OpenAPI document to application/problem+json."""
```

Notes for the developer:

- **The handlers are registered with `@app.exception_handler(...)` inside
  `register_exception_handlers`**, as in guide 09 §6. This form is also what makes mypy strict
  happy. Starlette's `add_exception_handler` expects `Callable[[Request, Exception], ...]`
  ([Starlette `types.py`](https://github.com/encode/starlette/blob/master/starlette/types.py)),
  and a handler that takes `exc: BankingError` is not assignable to that (parameters are
  contravariant). FastAPI's decorator is typed with a `TypeVar`
  (`Callable[[DecoratedCallable], DecoratedCallable]`), so it accepts any signature. Plan
  review 1 confirmed both halves.
- **Lookup is by class hierarchy.** Starlette walks `type(exc).__mro__`, so one handler for
  `BankingError` catches every subclass. A handler for `Exception` goes to Starlette's
  `ServerErrorMiddleware`, not to the normal exception middleware. That is why it can't swallow
  domain errors, and why the exception is still raised to the server afterwards
  ([Starlette `middleware/errors.py`](https://github.com/encode/starlette/blob/master/starlette/middleware/errors.py):
  "We always continue to raise the exception").
- **`DOMAIN_ERROR_CODES[type(exc)]`** raises `KeyError` for an unmapped subclass. Inside a
  handler that becomes a 500 `internal_error` (confirmed in the review), and the completeness
  test catches it first. It is an exact-type lookup, which is right while the hierarchy is flat
  (see Risks).
- **Rule for routes: never raise `HTTPException`.** Raise a domain error instead. A route that
  raised `HTTPException(404)` would be reported as `route_not_found`.
- **422 is `HTTPStatus.UNPROCESSABLE_ENTITY`.** Python 3.13 added the RFC 9110 name
  `UNPROCESSABLE_CONTENT` (the same member), but Python 3.12, which this project supports and CI
  tests, doesn't have it. The old name exists on 3.12, 3.13 and 3.14 without a deprecation
  warning. Phrases differ between versions (422's is "Unprocessable Content" on 3.13+), which is
  one more reason titles come from `PROBLEM_TYPES`, and why no test pins the title of an
  `http_error`.
- **The handlers are `async def` without an `await`.** FastAPI's types expect a coroutine, and
  an async handler runs on the event loop instead of in a thread.
- `ProblemType` and `ProblemResponse` are small helper classes next to the module's purpose,
  like the exceptions in `exceptions.py` (architecture.md, package layout).

### `schemas/money.py`, `schemas/clients.py`, `schemas/accounts.py`

```python
type AmountIn = Annotated[
    str,
    StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?$", max_length=32),
    Field(description='Decimal amount as a string, e.g. "100.50" (at most 2 decimals).', examples=["100.50"]),
]


class MoneyOut(BaseModel):
    """An amount of money in JSON: the amount as a string with 2 decimals, and its currency."""

    amount: str = Field(examples=["100.50"])
    currency: Currency

    @classmethod
    def from_domain(cls, money: Money) -> Self:
        # .2f only pads (Money never has more than 2 decimals), so it never rounds.
        return cls(amount=f"{money.amount:.2f}", currency=money.currency)


class ClientCreate(BaseModel):
    """Request body of POST /clients."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="1 to 100 characters after stripping surrounding whitespace.", examples=["Ann Smith"])


class ClientRename(BaseModel):  # PATCH /clients/{id}; same field today, but changes for other reasons
    model_config = ConfigDict(extra="forbid")
    name: str = Field(...)  # same description and example


class ClientOut(BaseModel):
    """A client in responses. A client holds no money, so there is no balance."""

    id: UUID
    name: str
    status: ClientStatus

    @classmethod
    def from_domain(cls, client: Client) -> Self: ...


class AccountOpen(BaseModel):
    """Request body of POST /clients/{client_id}/accounts."""

    model_config = ConfigDict(extra="forbid")
    currency: Currency
    initial_balance: AmountIn = "0.00"


class AccountOut(BaseModel):
    """An account in responses; the balance is MoneyOut (amount as a string)."""

    id: UUID
    client_id: UUID
    currency: Currency
    status: AccountStatus
    balance: MoneyOut

    @classmethod
    def from_domain(cls, account: Account) -> Self: ...
```

- **Anchored with `^...$`** because Pydantic *searches* for the pattern (an unanchored
  `[0-9]+` would accept `"abc1"`). In Pydantic's Rust engine `$` matches only at the very end,
  so `"10\n"` is rejected (Python's `re` would let `$` match before a trailing newline, and
  `Decimal("10\n")` quietly strips it). A test case pins this in case the engine ever changes.
- **`AmountIn` as a `type` alias** keeps guide 06 §8's one alias style. Pydantic keeps the
  pattern and the `"0.00"` default, and the alias shows up in OpenAPI as one named schema that
  CR 10's request bodies can reuse (plan review 1, S2).
- The domain's `StrEnum`s (`Currency`, `ClientStatus`, `AccountStatus`) are reused as field
  types: their values *are* the contract (`"USD"`, `"ACTIVE"`), and Pydantic rejects anything
  else with a 422.

### `routes/clients.py` and `routes/accounts.py`

```python
router = APIRouter(prefix="/clients", tags=["clients"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(ErrorCode.INVALID_CLIENT_NAME, ErrorCode.VALIDATION_ERROR),
)
async def create_client(body: ClientCreate, bank: BankDep) -> ClientOut:
    """Register a new client."""
    return ClientOut.from_domain(await bank.create_client(body.name))


@router.get("")
async def list_clients(bank: BankDep) -> list[ClientOut]: ...


@router.get("/{client_id}", responses=problem_responses(ErrorCode.CLIENT_NOT_FOUND, ErrorCode.VALIDATION_ERROR))
async def get_client(client_id: UUID, bank: BankDep) -> ClientOut: ...


@router.patch(
    "/{client_id}",
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.INVALID_CLIENT_NAME, ErrorCode.VALIDATION_ERROR
    ),
)
async def rename_client(client_id: UUID, body: ClientRename, bank: BankDep) -> ClientOut: ...


@router.post(
    "/{client_id}/accounts",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.CLIENT_NOT_FOUND, ErrorCode.INVALID_AMOUNT, ErrorCode.VALIDATION_ERROR
    ),
)
async def open_account(client_id: UUID, body: AccountOpen, bank: BankDep) -> AccountOut:
    """Open an account for the client, with an optional initial balance (default 0.00)."""
    initial_balance = Money.parse(body.initial_balance, body.currency)  # InvalidAmountError → 422
    account = await bank.open_account(client_id, body.currency, initial_balance)
    return AccountOut.from_domain(account)
```

`routes/accounts.py`: `router = APIRouter(prefix="/accounts", tags=["accounts"])` with
`GET /{account_id}` → `AccountOut` (`account_not_found`, `validation_error`).

- **The path is `""`, not `"/"`:** with the prefix, `""` gives `/api/v1/clients`. `"/"` would
  give `/api/v1/clients/`, and FastAPI would answer `/api/v1/clients` with a 307 redirect.
- **`list_clients` declares no `responses=`:** it has no parameters and no body, so FastAPI adds
  no 422 for it. Every route that *has* parameters or a body must list `validation_error`; the
  whole-document OpenAPI test enforces that.
- **`currency_mismatch` can't happen in `open_account`:** the route builds the initial balance
  in `body.currency`, so it is not listed for that route.
- **Check order through HTTP:** FastAPI validates the request (422) before the route runs, and
  `Money.parse` runs before `bank.open_account`. So an unknown client with a malformed or
  three-decimal amount gives 422, not 404. `Bank`'s "lookup first" order still holds for
  everything `Bank` checks itself. Validating the request before touching resources is the
  normal HTTP order.

### Tests: fixtures

In **`tests/conftest.py`** (not `tests/api/conftest.py`). The tests have no `__init__.py`
files, so mypy sees each test file and conftest as a top-level module named after its file, and
two `conftest.py` files clash ("Duplicate module named 'conftest'"; guide 07 §1, confirmed in
plan review 1):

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

Tests arrange through `bank` where that is shorter (for example
`client = await bank.create_client("Ann Smith")`) and act and assert through HTTP. Test URLs
spell out `/api/v1/...` in full, so every test also checks the prefix.

In **`tests/helpers.py`**, one assertion helper, so every error test checks the full problem
contract without repeating eight lines:

```python
def assert_problem(response: httpx.Response, *, status: int, code: str) -> None:
    """Assert that ``response`` is an RFC 9457 problem with this status and code."""
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"{PROBLEM_TYPE_PREFIX}{code}"
    assert body["title"]
    assert body["detail"]
```

`PROBLEM_JSON` and `PROBLEM_TYPE_PREFIX` are imported from `banking.api.errors`, so a later
switch to an absolute URL (Q1) changes no test. Starlette adds `; charset=utf-8` only to
`text/*` types, so the content type matches exactly (confirmed).

## Changes by file

| File | Change |
| --- | --- |
| `pyproject.toml` | **Modified.** `pydantic>=2.14` in `dependencies` (Q14). No mypy plugin. |
| `src/banking/api/__init__.py`, `routes/__init__.py`, `schemas/__init__.py` | **New.** Docstrings only; nothing re-exported. |
| `src/banking/api/main.py` | **New.** `API_PREFIX`, `lifespan`, `create_app` (with the app-wide 500 response), `app`. |
| `src/banking/api/dependencies.py` | **New.** `get_bank`, `type BankDep`. |
| `src/banking/api/errors.py` | **New.** `PROBLEM_JSON`, `PROBLEM_TYPE_PREFIX`, `ProblemType`, `PROBLEM_TYPES`, `FRAMEWORK_ERROR_CODES`, `DOMAIN_ERROR_CODES`, `ProblemResponse`, `register_exception_handlers`, `problem_responses`, `use_problem_media_type`. |
| `src/banking/api/schemas/problems.py` | **New.** `ErrorCode`, `FieldError`, `Problem`. |
| `src/banking/api/schemas/money.py` | **New.** `type AmountIn`, `MoneyOut`. |
| `src/banking/api/schemas/clients.py` | **New.** `ClientCreate`, `ClientRename`, `ClientOut`. |
| `src/banking/api/schemas/accounts.py` | **New.** `AccountOpen`, `AccountOut`. |
| `src/banking/api/routes/clients.py` | **New.** Five routes. |
| `src/banking/api/routes/accounts.py` | **New.** One route. |
| `tests/conftest.py` | **Modified.** `app` and `api` fixtures. |
| `tests/helpers.py` | **Modified.** `assert_problem`. |
| `tests/api/test_api_main.py` | **New.** Lifespan, route table, OpenAPI tests. |
| `tests/api/test_api_dependencies.py` | **New.** `get_bank` end to end without an override. |
| `tests/api/test_api_errors.py` | **New.** Mapping, framework errors, 500, table completeness and documentation tests. |
| `tests/api/test_api_clients.py` | **New.** Client endpoints and `POST /clients/{id}/accounts`. |
| `tests/api/test_api_accounts.py` | **New.** `GET /accounts/{id}`. |
| `docs/project/api-errors.md` | **New.** What a problem response looks like (fields, one full JSON example). The `type` scheme: `/problems/<code>` is an identifier, not a link to fetch, and each code's section below has that code as its anchor. `errors` holds `loc` / `msg` / `type`, never the input; `msg` may quote a character of it. Then one `##` section per HTTP status (404, 405, 409, 422, 500, plus "other statuses" for `http_error`): its standard meaning in plain language, then one ``### `code` `` per code: what it means here, which endpoints return it (codes reachable only from CR 10 say "from CR 10"), and an example `detail`. No repository URL. Footer: `[Project docs index](README.md) · [Back to README](../../README.md)`. |
| `docs/project/README.md` | **Modified.** List entry for API errors. |
| `README.md` | **Modified.** Documentation section: API errors entry. |
| `docs/project/architecture.md` | **Modified.** Status line (CR 09 implemented). Layout: the real `api/` tree (`routes/clients.py`, `routes/accounts.py`, `schemas/problems.py`, `money.py`, `clients.py`, `accounts.py`). "HTTP API" gets "Details (implemented in `api/`, CR 09)": lifespan and `app.state`, request schemas forbid extra fields, amount shape vs domain rules (Q6), `MoneyOut` (Q5), docs at the root (Q13). Errors: `type` is the relative reference `/problems/<code>` (Q1), the `errors` member (Q4), the `405 method_not_allowed`, `422 validation_error`, `500 internal_error` and `http_error` rows (Q3), `invalid_client_name` in the 422 row, the "routes never raise `HTTPException`" rule. |
| `docs/python-guide/09-fastapi.md` | **Modified.** Replace "illustrative until CR 09" with the real code. **§3:** the real `create_client` (`from_domain`, `""` path, `responses=`), plus `extra="forbid"` and why schemas don't repeat domain rules (Q7, Q8). Replace "the account schemas come with CR 10" with "`AccountOut` and `MoneyOut` arrive in CR 09" and a pointer to `schemas/money.py`. **§4:** `get_bank` and `type BankDep = Annotated[...]`; FastAPI and Pydantic unwrap a `type` alias. **§5:** the real lifespan and `create_app`; a short paragraph on FastAPI's newer **lifespan dependencies** (`Depends(..., scope="lifespan")`) and why this repo doesn't use them yet (see Alternatives). **§6** rewritten for problem details: the `register_exception_handlers` shape, Starlette's `HTTPException`, the `Exception` handler and why it doesn't hide bugs (`ServerErrorMiddleware` re-raises, so Uvicorn logs the traceback; in Spring terms, a `@ControllerAdvice` for `Exception` that still lets the container log the stack trace), and a link to `api-errors.md`. **§7:** the real fixtures, example URLs under `/api/v1`, the blank-name example asserting `code == "invalid_client_name"` (through `assert_problem`), `raise_app_exceptions=False` for 500 tests, and why the fixtures live in `tests/conftest.py`. One sentence that Pydantic models are type-checked by mypy through PEP 681 `dataclass_transform`, so no plugin is needed. Update the "checked against" versions line if they differ. |
| `docs/python-guide/07-testing.md` | **Modified.** §10 "API tests" tree: the real `tests/api/test_api_*.py` names, and that API fixtures live in `tests/conftest.py`. |
| `docs/project/development.md` | **Modified.** `fastapi dev` row: drop "(once it exists)". |

## Implementation steps

Each step starts with a failing test, then the smallest code that passes, then `pytest`,
`ruff check .`, `ruff format --check .` and `mypy`.

1. **Tooling.** Add `pydantic>=2.14` to `pyproject.toml`; `pip install -e ".[dev]"`;
   `pip-audit --skip-editable` (a dependency changed).
2. **App and lifespan.** Test `test_lifespan_creates_a_bank` (red: no module). Create
   `api/__init__.py`, `main.py` with `lifespan` and a `create_app()` that has no routers yet,
   `dependencies.py`, and the `app` fixture in `tests/conftest.py`.
3. **First route.** Tests `test_create_client_returns_201_with_the_client` and
   `test_get_client_returns_the_client`. Add the `api` fixture, `schemas/clients.py`
   (`ClientCreate`, `ClientOut`), `routes/clients.py` with `POST ""` and `GET /{client_id}`, and
   include the router under `API_PREFIX`.
4. **Problem contract and domain errors.** Add `assert_problem` to `tests/helpers.py`. Tests
   `test_get_unknown_client_returns_404_client_not_found`,
   `test_create_client_with_blank_name_returns_422_invalid_client_name`, the parametrized
   `test_domain_error_maps_to_problem_response` (a test-only route added with
   `app.add_api_route` that raises the given error), `test_every_banking_error_has_an_error_code`
   and `test_every_error_code_has_exactly_one_status_source`. Create `schemas/problems.py`, and
   `errors.py` with `PROBLEM_TYPE_PREFIX`, `PROBLEM_TYPES`, `FRAMEWORK_ERROR_CODES`,
   `DOMAIN_ERROR_CODES`, `ProblemResponse`, `_problem_response`, `_known_problem` and the
   `BankingError` handler.
5. **Framework errors.** Tests `test_unknown_route_returns_404_route_not_found`,
   `test_wrong_method_returns_405_method_not_allowed_with_allow_header` and
   `test_other_http_exception_returns_http_error_with_its_status` (a test-only route raising
   `HTTPException(400)`; the title is not pinned). Add the `StarletteHTTPException` handler,
   including the title fallback for codes that aren't `HTTPStatus` members.
6. **Validation errors.** Tests `test_missing_field_returns_422_validation_error_with_errors`,
   `test_validation_error_does_not_echo_the_input`,
   `test_get_client_with_malformed_id_returns_422_validation_error` and
   `test_create_client_with_unknown_field_returns_422_validation_error`. Add the
   `RequestValidationError` handler and `FieldError`, then `extra="forbid"`.
7. **Unexpected errors.** Test `test_unexpected_error_returns_500_internal_error_without_details`.
   It needs its own client with `httpx.ASGITransport(app=app, raise_app_exceptions=False)`,
   because by default the transport re-raises the app's exception into the test
   ([httpx `ASGITransport`](https://github.com/encode/httpx/blob/master/httpx/_transports/asgi.py)).
   Add the `Exception` handler.
8. **List and rename.** Tests for `GET /clients` (empty, creation order) and
   `PATCH /clients/{id}` (renamed, unknown, blank name keeps the old one). Add `ClientRename` and
   the two routes.
9. **Accounts.** Tests for `POST /clients/{id}/accounts` (201, default `"0.00"`, padding
   `"100"` → `"100.00"`, unknown client, `invalid_amount` cases, malformed amounts, unknown
   currency, misspelled field) and `GET /accounts/{id}` (found, unknown, malformed ID). Add
   `schemas/money.py`, `schemas/accounts.py`, the `open_account` route, `routes/accounts.py`,
   and include the accounts router.
10. **OpenAPI.** Tests `test_openapi_error_responses_are_problem_json`,
    `test_openapi_lists_error_codes_per_route` and
    `test_openapi_has_no_fastapi_default_error_schemas`. They fetch `GET /openapi.json` through
    `api`, so they test the document that is actually served, not just `app.openapi()`. Add
    `problem_responses` to every route with parameters or a body, the app-wide 500 in
    `create_app()`, and `use_problem_media_type`. Open `/docs` once by hand (`fastapi dev`) and
    check that a 404 shows the `Problem` schema under `application/problem+json`, and that the
    `code` enum lists every code.
11. **Route table and `get_bank`.** Tests `test_api_routes_are_exactly_the_cr_09_endpoints` and
    `test_get_bank_serves_the_bank_created_by_the_lifespan` (no override: run
    `async with app.router.lifespan_context(app):`, then `POST` a client and `GET` it back through
    a fresh `AsyncClient`).
12. **Doc page.** Test `test_every_error_code_is_documented` (red until the page exists). Write
    `docs/project/api-errors.md` and update the indexes.
13. **Other docs.** `architecture.md`, guides 07 and 09, and `development.md`, as listed above.
14. **Mutation checks** (each reverted; run with `PYTHONDONTWRITEBYTECODE=1`, as in CR 08):
    - A: register the handler for `fastapi.HTTPException` instead of Starlette's. The
      route-not-found and method-not-allowed tests must fail (the review confirmed this), because
      FastAPI's default handler for Starlette's class answers with `application/json`.
    - B: remove `extra="forbid"` from `AccountOpen`. The misspelled-field test must fail with a
      201.
    - C: replace `[0-9]` with `\d` in `AmountIn`. The Arabic-Indic digits case must fail with a
      201 (confirmed in the review).
    - D: format the amount with `str(money.amount)` instead of `.2f`. The padding test must fail.
    - E: remove `use_problem_media_type(...)` from `create_app()`. The OpenAPI media-type test
      must fail.
    - F: drop one entry from `DOMAIN_ERROR_CODES`. The completeness test and that error's mapping
      case must fail.
    - G: remove `ErrorCode.VALIDATION_ERROR` from the `responses=` of `GET /accounts/{account_id}`.
      `test_openapi_has_no_fastapi_default_error_schemas` must fail.
    - H: move `ErrorCode.HTTP_ERROR` into `PROBLEM_TYPES` (or drop a code from both groups).
      `test_every_error_code_has_exactly_one_status_source` must fail.
15. **Final checks:** `pytest --cov=banking` (at least 90%; aim for 100% of `api/`),
    `ruff check .`, `ruff format --check .`, `mypy`, `pip-audit --skip-editable`,
    `python scripts/release_guard.py`. Grep the changed files for `github.com/` to confirm that
    no repository URL slipped in (Q1). Links to other projects' sources (FastAPI, Starlette,
    Pydantic, httpx) in the guides are fine; only this repository's owner/repo must not appear.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `create_app()` builds the app; `Bank` created in `lifespan`, injected with `Depends(get_bank)` | `test_lifespan_creates_a_bank` (`async with app.router.lifespan_context(app)`: `isinstance(app.state.bank, Bank)`) in `tests/api/test_api_main.py`; `test_get_bank_serves_the_bank_created_by_the_lifespan` in `tests/api/test_api_dependencies.py` |
| All routes under `/api/v1` | `test_api_routes_are_exactly_the_cr_09_endpoints` (the set of `(method, path)` of every `APIRoute` equals the six expected pairs) in `test_api_main.py`; every route test uses `/api/v1/...` URLs |
| Every error is `application/problem+json` with `type`, `title`, `status`, `detail`, `code`, including FastAPI's own | `test_unknown_route_returns_404_route_not_found`, `test_wrong_method_returns_405_method_not_allowed_with_allow_header`, `test_other_http_exception_returns_http_error_with_its_status`, `test_missing_field_returns_422_validation_error_with_errors`, `test_validation_error_does_not_echo_the_input`, `test_unexpected_error_returns_500_internal_error_without_details` in `tests/api/test_api_errors.py`; every error test in the route files uses `assert_problem` |
| Domain errors map centrally: not found → 404, conflicts → 409, invalid input → 422 | `test_domain_error_maps_to_problem_response` (parametrized over all nine subclasses: status, code, `detail == str(exc)`, `type == PROBLEM_TYPE_PREFIX + code`), `test_every_banking_error_has_an_error_code` (parametrized over `BankingError.__subclasses__()`), `test_every_error_code_has_exactly_one_status_source` (`set(PROBLEM_TYPES) \| FRAMEWORK_ERROR_CODES == set(ErrorCode)` and the two are disjoint) in `test_api_errors.py`; real-route cases: `test_get_unknown_client_returns_404_client_not_found`, `test_create_client_with_blank_name_returns_422_invalid_client_name`, `test_open_account_with_invalid_amount_returns_422_invalid_amount` in `test_api_clients.py`, `test_get_unknown_account_returns_404_account_not_found` in `test_api_accounts.py` |
| `api-errors.md` explains each status and code; `type` links to it (names it: see the Q1 deviation); codes in OpenAPI | `test_every_error_code_is_documented` (parametrized over `ErrorCode`: the page contains ``### `<code>` ``, the anchor that `/problems/<code>` names) in `test_api_errors.py`; `test_openapi_error_responses_are_problem_json`, `test_openapi_lists_error_codes_per_route` (the 404 of `GET /api/v1/clients/{client_id}` mentions `client_not_found`, and the operation has the app-wide 500), `test_openapi_has_no_fastapi_default_error_schemas` in `test_api_main.py`; the `type` assertion in `assert_problem` and in the mapping test |
| Money amounts serialised as JSON strings | `test_open_account_returns_201_with_balance_as_string` (`balance == {"amount": "100.50", "currency": "USD"}`), `test_open_account_without_initial_balance_opens_at_zero` (`"0.00"`), `test_open_account_pads_balance_to_two_decimals` (`"100"` → `"100.00"`), `test_open_account_with_malformed_amount_returns_422_validation_error` (parametrized: JSON number `100.5`, `"abc"`, `"1e5"`, `" 10"`, `"10\n"`, `""`, Arabic-Indic `"١٠٠"`) in `test_api_clients.py`; `test_get_account_returns_account_with_balance_as_string` in `test_api_accounts.py` |
| The six endpoints | `test_api_clients.py`: `test_create_client_returns_201_with_the_client`, `test_create_client_with_unknown_field_returns_422_validation_error`, `test_list_clients_without_clients_returns_empty_list`, `test_list_clients_returns_clients_in_creation_order`, `test_get_client_returns_the_client`, `test_get_client_with_malformed_id_returns_422_validation_error`, `test_rename_client_returns_the_renamed_client`, `test_rename_unknown_client_returns_404_client_not_found`, `test_rename_client_with_blank_name_returns_422_and_keeps_the_name`, `test_open_account_for_unknown_client_returns_404_client_not_found`, `test_open_account_with_unknown_currency_returns_422_validation_error` (parametrized `"GBP"`, `"usd"`), `test_open_account_with_misspelled_field_returns_422_validation_error`, plus the money tests above. `test_api_accounts.py`: `test_get_account_returns_account_with_balance_as_string`, `test_get_unknown_account_returns_404_account_not_found`, `test_get_account_with_malformed_id_returns_422_validation_error` |
| Endpoint tests with `httpx.AsyncClient` + `ASGITransport` | The `api` fixture in `tests/conftest.py`, used by every test in `tests/api/` |

Details the tests pin:

- **`test_open_account_with_invalid_amount_...` parametrization:** `"10.001"` (three decimals),
  `"-1.00"` (negative opening balance), `"1000000000000000.00"` (above `MAX_AMOUNT`). Each
  asserts `invalid_amount` and the domain message as `detail`.
- **`test_missing_field_...`:** `POST /api/v1/clients` with `{}` gives
  `errors == [{"loc": ["body", "name"], "msg": "Field required", "type": "missing"}]`.
  **`test_validation_error_does_not_echo_the_input`:** sending `{"name": 42}`, no `"input"` key
  appears in any entry.
- **`test_wrong_method_...`:** `DELETE /api/v1/clients` gives 405 and an `Allow` header is
  present. The test does **not** pin its value: `GET` and `POST` on that path are two routes,
  and Starlette's `Allow` lists the methods of the first route that matched the path only (the
  review saw `Allow: POST`).
- **`test_other_http_exception_...`:** asserts status 400 and `code == "http_error"` through
  `assert_problem`, but not the title, because `HTTPStatus` phrases change between Python
  versions.
- **`test_unexpected_error_...`:** a test-only route raises `RuntimeError("internal detail")`;
  the body's `detail` doesn't contain `"internal detail"`.
- **`test_openapi_has_no_fastapi_default_error_schemas`:** reads `components.schemas` of the
  served `/openapi.json` and asserts `"HTTPValidationError" not in schemas`. FastAPI only adds
  that schema when some route uses its default 422, so one assertion covers every current and
  future route (plan review 1, S3).
- **`test_openapi_error_responses_are_problem_json`:** collects the `content` of every 4xx/5xx
  response in the served document (one comprehension, no loop logic) and asserts the list is
  non-empty and every entry equals
  `{"application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}}`.
- **`test_rename_client_with_blank_name_...`:** after the 422, `GET` still returns the old name.
- **No test asserts a generated UUID or the current time;** IDs come from the arranged objects
  or from the 201 response.

## Standards that apply

- [09 §2 thin routes, schemas separate from domain](../../../python-guide/09-fastapi.md#2-where-the-api-sits-in-this-project):
  one `Bank` call per route; the conversion to `Money` is input parsing, not a business rule.
- [09 §4 `Annotated` + `Depends`](../../../python-guide/09-fastapi.md#4-dependency-injection-with-depends),
  [§5 lifespan and `create_app()`](../../../python-guide/09-fastapi.md#5-startup-and-shutdown-lifespan),
  [§6 central error mapping](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place),
  [§7 `ASGITransport` + overrides](../../../python-guide/09-fastapi.md#7-testing-the-api).
- [06 §4 no factory classes, DI without a framework](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  `create_app()` is a function, and `from_domain` is a `@classmethod` alternative constructor.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): the domain's
  messages are reused as `detail`; they were written to hold no personal data (CR 02, CR 07).
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Final` constants,
  `StrEnum` for codes, `type` statements for `BankDep` and `AmountIn`, no `Any` except
  FastAPI's own `responses=` and OpenAPI types.
- [07 §1 unique test basenames](../../../python-guide/07-testing.md#1-layout-and-naming) (the
  `test_api_` prefix and the single `conftest.py`),
  [§6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste),
  [§10 async and API tests](../../../python-guide/07-testing.md#10-async-tests).
- [08](../../../python-guide/08-async.md): `async def` routes because `Bank` is async; no
  `asyncio.run()` (Uvicorn runs the loop).
- `CLAUDE.md` Git hard rule on private information: no repository owner or URL in code or docs
  (Q1).

## Reasoning: why this approach

**The app is built by a function, and the state lives in the app.** `create_app()` returns a new
app with its own `lifespan`. Tests build one per test, so no state leaks between tests, which is
the same reason `Bank` takes its storage from outside. The `Bank` is created in the `lifespan`,
not at import time. Importing a module should never build service objects ("DON'T run code at
import time", 06 §12), and the lifespan is the one place that runs once per server start. In
Spring terms, `create_app()` is the `@Configuration`, the lifespan is the bean's
`@PostConstruct` / `@PreDestroy`, and `Depends(get_bank)` is constructor injection, without a
container. The module-level `app` exists only because `fastapi dev` needs a variable to import.

**Why `app.state` and not FastAPI's new lifespan dependencies.** Recent FastAPI versions
recommend `Depends(get_bank, scope="lifespan")`: the dependency itself is called once at startup
([FastAPI: Lifespan](https://fastapi.tiangolo.com/advanced/lifespan/)). It is elegant (no
`Request`, no `app.state`), but its values are created when the lifespan runs, and
`ASGITransport` never runs the lifespan. The tests would need `asgi-lifespan` (a new dependency)
or the synchronous `TestClient` ([FastAPI: Testing lifespan](https://fastapi.tiangolo.com/advanced/testing-lifespan/)).
Those tests would also have to set overrides *before* startup. The request, `CLAUDE.md` and
guide 09 all describe the `lifespan` + `Depends(get_bank)` + `ASGITransport` pattern, which works
in every FastAPI version this project supports. Guide 09 gets a paragraph on the newer option, so
the owner can choose it in a later CR.

**One mapping module, driven by tables.** Java's `@ControllerAdvice` with one
`@ExceptionHandler` per exception would become nine nearly identical handlers here. Because
Starlette looks handlers up along the exception's class hierarchy, one handler for
`BankingError` plus a dict from exception class to `ErrorCode` does the same job. The tables are
data, so tests check them as data: every `BankingError` has a code, and every `ErrorCode` has
exactly one status source (`PROBLEM_TYPES` or `FRAMEWORK_ERROR_CODES`). That second test is what
stops CR 11 or CR 12 from adding a code that crashes with a `KeyError` at request time or when a
router is imported (plan review 1, S4). The OpenAPI helper reads the same tables, and the doc
page is checked against `ErrorCode`. The `code` is a `StrEnum` so a typo is a mypy error and
OpenAPI shows the full list.

**The problem `type` is a relative reference (Q1).** RFC 9457 asks for a URI reference that
identifies the problem type. It doesn't have to be absolute or dereferenceable, and when it is
relative it is resolved against the request URL. `/problems/account_not_found` identifies the
type just as well as a full URL, it doesn't depend on where the repository is hosted, and it
puts no owner or repository name in the code, which keeps clear of `CLAUDE.md`'s private-data
rule (plan review 1, M1, decided by the orchestrator). The human-readable explanation lives in
`api-errors.md`, under a heading per code. Because the prefix is one constant that the tests
also import, an absolute URL later (a docs site, or the repository page if the owner wants it)
is a one-line change.

**Every error, including the framework's.** FastAPI answers an unknown route with
`{"detail": "Not Found"}` as `application/json`, and validation with its own 422 shape. The AC
wants one format, so the plan overrides FastAPI's three defaults. Two version-specific facts
drive the details, both confirmed in the sources and in plan review 1's prototype:

- Starlette's router *raises* `starlette.exceptions.HTTPException(404)` and `(405, headers={"Allow": ...})`
  inside an app ([Starlette `routing.py`](https://github.com/encode/starlette/blob/master/starlette/routing.py)).
  FastAPI's docs say to register for Starlette's class for exactly this reason
  ([FastAPI: Handling errors](https://fastapi.tiangolo.com/tutorial/handling-errors/)). Mutation A
  proves the choice matters.
- A handler for `Exception` runs in `ServerErrorMiddleware`, which sends our response and then
  re-raises, so a bug is a clean `500 internal_error` for the caller *and* a traceback in the
  server log. That answers guide 09 §6's "don't catch it; let it surface in logs". This handler
  doesn't hide the bug; it only formats the response.

**The domain's messages become `detail`.** They were written for this: no client names or
transfer titles (CR 02, CR 07), only IDs and amounts. The not-found messages hold only the ID
(CR 05), so CR 11's "not yours is 404" needs no new message. `TypeError` / `ValueError` from
`Bank` are programming errors (our bug, not the caller's), so they deliberately stay 500s.

**The schema checks types and shape, the domain checks rules (Q6, Q7).** A Java habit is to put
Bean Validation on the DTO *and* rules in the service. Here that would mean two definitions of
"a valid name" or "a valid amount" that can drift, and they already disagree on stripping.
Pydantic does what only the edge can do: it rejects wrong JSON types (`100.5` as a number, which
would already be a float), malformed text, unknown fields and unknown currencies. Everything
with a business meaning (decimal places, sign, maximum, name length) is decided by
`Money` / `Client` / `Account` and comes back with a specific code. A side effect for the
learner: `invalid_amount` from HTTP and from a Python caller is the same error with the same
message.

**Response schemas are built explicitly with `from_domain`.** Pydantic can read attributes
directly (`ConfigDict(from_attributes=True)` + `model_validate(client)`), and that would work for
`ClientOut`. But `AccountOut.balance` needs a conversion (`Money` → two-decimal string), and a
classmethod that spells out every field is checked by mypy, where `from_attributes` only fails
at runtime. mypy needs no plugin for that: Pydantic's `BaseModel` is a PEP 681
`dataclass_transform`, so every model gets a typed `__init__` (Q14). It is the Python form of a
small mapper, without a mapper class (06 §4).

**Money as `{"amount": "100.50", "currency": "USD"}`.** A string keeps the value exact for
JavaScript clients, which parse JSON numbers as doubles. Formatting with `.2f` gives a stable
shape (`"100.00"`, never `"1E+2"`), and it never rounds, because `Money` never holds more than
two decimals. Pydantic v2 would also serialise a `Decimal` field as a string, but as
`str(Decimal)`, which keeps the exponent (`"100"`, `"1E+2"`). The explicit `str` field also
documents `type: string` in OpenAPI without any serializer configuration.

**OpenAPI is relabelled, not hand-written (Q12).** FastAPI generates each error response from
`model=Problem` but labels it `application/json`. Writing the OpenAPI entries by hand
(`content: {"application/problem+json": {"schema": {"$ref": ...}}}`) would leave `Problem` out
of `components` unless something else references it. Overriding `app.openapi` is the
documented FastAPI trick, but assigning to a method fails mypy (`method-assign`). Generating the
document once in `create_app()` and fixing it in place is about ten typed lines. It relies on
FastAPI's `openapi_schema` cache, and the OpenAPI tests read the served `/openapi.json`, so they
would notice if that cache ever changed (mutation E). The relabel is blind (it moves *any* error
body), so the whole-document `HTTPValidationError` test (mutation G) guarantees that it only
ever relabels our own `Problem`.

**Fixtures in the root `conftest.py`.** The `api` fixture builds on the existing `bank` fixture,
so API tests get the same fixed clock and fresh storage as the service tests. A second
`conftest.py` in `tests/api/` would clash in mypy, because test directories have no
`__init__.py`. The `test_api_` file prefix follows guide 07 §1's tie-breaker
(`tests/api/test_api_clients.py` ↔ `src/banking/api/routes/clients.py`).

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Lifespan dependency `Depends(get_bank, scope="lifespan")` | No `Request` / `app.state`; FastAPI's current recommendation | Needs the lifespan to run: `ASGITransport` doesn't, so tests need `asgi-lifespan` or the sync `TestClient`; overrides must be set before startup; differs from the request, `CLAUDE.md` and guide 09 | `lifespan` + `app.state` + `get_bank(request)`; documented in guide 09 as a future option |
| Lifespan *state* (`yield {"bank": bank}`, read as `request.state.bank`) | Starlette's typed-state mechanism; no mutation of `app.state` | Also only exists once the lifespan runs (same testing issue); less familiar | `app.state`, as guide 09 shows |
| One `@app.exception_handler` per domain exception | Mirrors `@ControllerAdvice` one-to-one | Nine near-identical functions; the table can't be tested for completeness | One `BankingError` handler + `DOMAIN_ERROR_CODES` |
| Module-level handlers passed as `FastAPI(exception_handlers={...})` | Handlers importable and nameable; FastAPI types the parameter with `Any` | Splits registration from the module that owns it; guide 09 shows `register_exception_handlers(app)` | Decorators inside `register_exception_handlers` |
| `app.add_exception_handler(BankingError, handler)` | No nested functions | mypy strict rejects a handler typed `exc: BankingError` (Starlette expects `Exception`); fixing it needs `isinstance` narrowing in every handler | Decorator form |
| Leave 500s to Starlette (plain-text "Internal Server Error") | Less code | Breaks "every error response is problem+json" | `Exception` handler; Starlette still re-raises for logging |
| Absolute GitHub URL of `api-errors.md` as `type` (revision 1) | Dereferenceable: a click opens the explanation | Puts the repository owner's username into code and docs (private-data hard rule); dead until merged; breaks on a repository move | Relative `/problems/<code>` (Q1); the owner can switch later through one constant |
| `type: "about:blank"` | RFC default; nothing to host | Says "no extra semantics", so the type can't name our codes | Relative `/problems/<code>` |
| Serve the error docs from the app (`GET /api/v1/problems/{code}`) | `type` resolves on the same host | A new endpoint and content to maintain twice (Markdown and route) | Not dereferenceable, explained in the Markdown page |
| `pydantic.mypy` plugin (revision 1) | Typed `model_construct`, alias checks | Not needed for typed constructors (PEP 681 `dataclass_transform` already gives them); its defaults are looser than no plugin; couples mypy and Pydantic versions | No plugin (Q14) |
| Plain assignment `BankDep = Annotated[...]` (revision 1) | Works in every FastAPI version | Breaks guide 06 §8's one alias style; the reason given in revision 1 (FastAPI can't unwrap `type`) is false for FastAPI 0.168 | `type BankDep` / `type AmountIn` |
| `Decimal` request field (`strict=True`) | Native type, Pydantic parses | In JSON mode, even strict `Decimal` accepts JSON numbers ([Pydantic conversion table](https://pydantic.dev/docs/validation/latest/concepts/conversion_table/)), so `100.5` would slip through as a float; also accepts `"1e3"` | `str` with an anchored ASCII pattern, parsed by `Money.parse` |
| Pattern that also enforces two decimals and no sign (`^[0-9]+(\.[0-9]{1,2})?$`) | Rejects more at the edge | Duplicates `Money`'s rule; negative and over-precise amounts would lose their specific `invalid_amount` code and domain message | Shape only; rules in the domain (Q6) |
| Pydantic `min_length` / `max_length` on `name` | Constraints visible in OpenAPI | Counts before stripping, so it disagrees with `Client` | Domain-only validation, constraints described in `description` (Q7) |
| Flat money (`"balance": "100.50"` next to `currency`) | Smaller JSON, no repeated currency | Every money field in CR 10 would need its own currency rule; less self-describing | Nested `MoneyOut` (Q5) |
| `from_attributes=True` + `model_validate(domain_object)` | Less code, idiomatic Pydantic | Fails only at runtime; can't format `Money` without a custom serializer | Explicit `from_domain` classmethods |
| Hand-written OpenAPI `content` per error response | No post-processing | `Problem` missing from `components` unless referenced elsewhere | `model=Problem` + `use_problem_media_type` (Q12) |
| Override `app.openapi = custom_openapi` (FastAPI docs' pattern) | Lazy; documented | mypy strict: "Cannot assign to a method" | Generate once in `create_app()` and fix in place |
| Lookup along `type(exc).__mro__` instead of `DOMAIN_ERROR_CODES[type(exc)]` (review N4) | Subclasses inherit their parent's code, like Starlette's handler lookup | Indexing a `Mapping[type[BankingError], ...]` with the plain `type` objects from `__mro__` needs a cast or a looser key type; the hierarchy is flat today | Exact lookup now; noted for CR 14 |
| `tests/api/conftest.py` | Fixtures next to their tests | mypy "Duplicate module named 'conftest'" without `__init__.py` files | Root `tests/conftest.py` |
| Malformed UUID → 404 | "There is no such resource" | Fights FastAPI's validation; a malformed ID is invalid input | 422 `validation_error` (Q11) |

## Risks

- **The relative `type` is not a link.** A client that tries to fetch `/problems/<code>` from
  the API host gets a `404 route_not_found` problem. This is accepted and documented in
  `api-errors.md` (RFC 9457 doesn't require dereferenceable types). The doc test keeps the
  headings in step with `ErrorCode`.
- **Starlette's `Allow` header lists one route's methods** when two routes share a path (here
  `GET` and `POST /api/v1/clients`). Clients that rely on `Allow` get an incomplete list. This is
  accepted; the test doesn't pin the value.
- **OpenAPI post-processing relies on FastAPI's cache** (`app.openapi()` stores and returns the
  same dict). If a FastAPI release stopped caching, `/openapi.json` would show
  `application/json` again. The OpenAPI tests fetch the served `/openapi.json`, so they would
  fail, and step 10's manual look at `/docs` is a second check.
- **Python 3.12 and `HTTPStatus`.** `UNPROCESSABLE_CONTENT` doesn't exist on 3.12, so the plan
  uses `UNPROCESSABLE_ENTITY`. CI's 3.12 job would catch a slip. Unusual status codes in a
  framework `HTTPException` get the title `"Error"` instead of crashing the handler.
- **The handler for `Exception` and `raise_app_exceptions`.** With the default transport, the
  500 test sees the exception instead of the response. Step 7 explains why that is right and not
  a bug.
- **Mapping drift.** A new `BankingError` without a mapping would be a 500. The parametrized
  completeness test uses `__subclasses__()`, which only sees direct subclasses; all current ones
  are direct. If CR 14 adds a deeper hierarchy, it should switch to a recursive walk, or change
  the lookup to walk `type(exc).__mro__` (Alternatives).
- **A bare-array `GET /clients`** can't grow pagination metadata without a breaking change
  (Q9). This is acceptable before 1.0.0 and noted for the owner.
- **Open endpoints.** Until CR 11, anyone who can reach the server can create clients and read
  any account. The app is only run locally (`fastapi dev`), and CR 11 comes right after CR 10.

### Notes for later CRs (not acted on here)

- **CR 10:** add routes only. Every mapping already exists (`insufficient_funds`,
  `account_closed`, `currency_mismatch`, `same_account_transfer`, `invalid_transfer_title`).
  Reuse `AmountIn` (with a `currency` field, like `AccountOpen`) and `MoneyOut` for `amount` and
  `balance_after`. Every route with parameters or a body lists `validation_error` in
  `problem_responses(...)`; the whole-document OpenAPI test fails otherwise. Update
  `api-errors.md`'s "from CR 10" markers. Decide CR 06 follow-up 4 (look the account up before
  taking its lock). Statement bounds: `AwareDatetime` and a `from > to` check in the schema
  (CR 08 note), so `Bank`'s `TypeError` / `ValueError` never become 500s.
- **CR 11:** add `401 not_authenticated` and `403 forbidden` to `ErrorCode`, and put each in
  `PROBLEM_TYPES` or `FRAMEWORK_ERROR_CODES` (the status-source test fails until it is in exactly
  one). Either map a new auth exception in `DOMAIN_ERROR_CODES`, or add `HTTPException(401)` to
  `_HTTP_ERROR_CODES`; `OAuth2PasswordBearer`'s `WWW-Authenticate` header survives through
  `headers=exc.headers`. Keep "routes never raise `HTTPException(404)`" so that
  `route_not_found` stays truthful. The login form carries a password, which is why `errors`
  never includes `input`. `ClientCreate` grows the login fields; `ClientRename` doesn't, which
  is why they are separate classes.
- **CR 12:** an `idempotency_key_reused` code (422) goes into `ErrorCode`, `PROBLEM_TYPES` and
  the doc page. A missing `Idempotency-Key` header is already a `validation_error`.
- **CR 14:** new closing exceptions need `DOMAIN_ERROR_CODES` entries (the completeness test
  fails until they exist), plus doc sections. With deeper exception classes, switch to the
  `__mro__` lookup (see Risks).
- **For the owner (not a CR):** the problem `type` can become an absolute URL by changing
  `PROBLEM_TYPE_PREFIX` (Q1), if the owner decides the repository URL may appear in code.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying CR 05's notes for CR 09 (UUID path parameters, `PATCH` returns `rename_client`'s client, the lifespan as composition root, `"0.00"` default for the initial balance), the CR 07 / CR 08 error-mapping notes (all existing exceptions mapped now), and leaving CR 06 follow-up 4 to CR 10. FastAPI, Starlette, httpx and Pydantic behaviour confirmed against current docs and sources (cited inline). CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | **M1** (orchestrator decision): the problem `type` is the relative reference `/problems/<code>` from one constant, `PROBLEM_TYPE_PREFIX`; no repository owner or URL anywhere in code or docs; Q1, `errors.py`, `assert_problem` (imports the constant), `api-errors.md` row, `architecture.md` row, Reasoning, Alternatives, Risks; the owner may switch to an absolute URL later; step 15 greps for `github.com/`. **S1:** the `pydantic.mypy` plugin dropped; Q14 corrected (PEP 681 `dataclass_transform` already gives typed constructors, the plugin's defaults are looser); `pydantic>=2.14` stays a direct dependency; the plugin risk is removed, and guide 09 says no plugin is needed. **S2:** `type BankDep` and `type AmountIn`; the guide 06 §8 row and the `UP040` paragraph are removed. **S3:** `test_openapi_has_no_fastapi_default_error_schemas` (whole document), replacing the one-route test; the media-type test covers every 4xx/5xx response; mutation G. **S4:** `FRAMEWORK_ERROR_CODES` constant and `test_every_error_code_has_exactly_one_status_source`; mutation H. **S5:** guide 09 row covers §3's "account schemas come with CR 10" sentence and §7's URLs and 422 example. **Nice to know:** N1 title fallback for non-`HTTPStatus` codes, no test pins an `http_error` title; N2 `"10\n"` malformed-amount case and the `$` note; N3 `msg` not promised input-free (Q4, `api-errors.md`); N4 `__mro__` lookup recorded as an alternative and a CR 14 note; N5 app-wide `500 internal_error` response in `create_app()`; N6 the Spring analogy in the guide 09 §6 row. Mutation C and the `\d` behaviour are now stated as confirmed. Design otherwise unchanged. |
| 3 | [Plan review 2](reviews/plan-review-2.md) (approved with changes) | Orchestrator edit, wording only: **S1** states the relative `type` as a deviation from the CR's "links to" wording (Q1 and the test-plan row); **N1** step 15 allows other projects' `github.com/` source links. No design change; no third review round (the reviewer said none is needed). |
