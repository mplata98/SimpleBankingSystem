# Plan for CR-010: API for money operations, statements and reports

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

This CR puts the rest of `Bank` on the HTTP API that CR 09 built. **It adds routes and schemas.**
The only change outside `api/` is a small one in `Bank`, explained under Q2.

- **Five endpoints, all under `/api/v1`:**
  - `POST /accounts/{account_id}/deposits` and `POST /accounts/{account_id}/withdrawals`. The
    body is `{"amount": "10.00", "currency": "USD"}` and the response is `201` with the created
    transaction.
  - `POST /transfers`. The body has `from_account_id`, `to_account_id`, `amount`, `currency` and
    an optional `title`. The response is `201` with the sender's `TRANSFER_OUT` transaction,
    which carries the `transfer_id` (Q1).
  - `GET /accounts/{account_id}/statement?from=&to=`. The response is the statement: the
    account, the period, the opening balance, the transactions, the totals in and out, and the
    closing balance.
  - `GET /admin/balances`. The response lists every client with their accounts and balances,
    plus the total per currency.
- **Errors:** CR 09 already maps every existing `BankingError`, so no mapping changes here.
  Each error that CR 06 to CR 08 can raise gets its own API test, one test per route and
  error: `account_not_found`, `account_closed`, `insufficient_funds`, `invalid_amount`,
  `currency_mismatch`, `same_account_transfer` and `invalid_transfer_title`. Bad statement
  bounds, including valid-looking bounds that have no UTC equivalent, return
  `422 validation_error` before `Bank` is called.
- **Money:** request amounts reuse CR 09's `AmountIn`, so a JSON number or malformed text is
  `validation_error`. More than two decimals, zero, a negative amount or one above the maximum
  goes through `Money` and `Account` and comes back as `invalid_amount`. Response amounts reuse
  `MoneyOut` (`{"amount": "10.00", "currency": "USD"}`).
- **Docs:** `api-errors.md` replaces its "from CR 10" markers with the real endpoints. No new
  error code is needed, so the AC's "update `api-errors.md` if new codes appear" only means
  updating the endpoint lists.

Earlier notes this plan acts on:

- **CR 07 Q3 / follow-up 3 (the transfer's return value):** decided in Q1. The response is the
  `TRANSFER_OUT`, not both transactions.
- **CR 06 Q4 / follow-up 4, CR 07 follow-up 4 (lock registry growth):** decided in Q2.
  `Bank` checks that the accounts exist before it takes their locks.
- **CR 08 note / follow-up (statement bounds):** a query schema with `AwareDatetime`, a
  conversion to UTC, and a `from > to` model validator, so `Bank`'s `TypeError` / `ValueError`
  (programming errors at its level) and the `OverflowError` from converting an extreme bound
  never become 500s (Q3).
- **CR 08 note (`GET /admin/balances`):** totals form a JSON object keyed by currency (Q6).
- **CR 09 notes for CR 10:** routes only, reuse `AmountIn` and `MoneyOut`, list
  `validation_error` on every route with parameters or a body, update `api-errors.md`.
- **CR 06 Q1 / CR 07 Q1:** `performed_by` is keyword-only and required. Routes pass
  `SYSTEM_USER_ID` until CR 11 (Q10).

**CR 16 is out of scope:** the owner dropped it, and nothing here is planned for a database.

Out of scope (from the request): authentication and roles (CR 11), so every endpoint, including
`/admin/balances`, stays open until then. Idempotency keys (CR 12) are also out of scope.

## Open questions

The owner pre-approved plans on autopilot. Each default below is the one the plan uses.

> **For the owner: `POST /transfers` returns only the sender's `TRANSFER_OUT` (Q1).** The CR
> says "returns both transactions / the transfer ID (201)". This plan picks the transfer-ID
> reading: the response is the `TRANSFER_OUT`, which carries `transfer_id`. Returning the
> `TRANSFER_IN` would show the sender the receiver's balance after the transfer. Once CR 11
> lets customers transfer to other customers, that would leak data. If you want both, it is a
> new `TransferOut` schema and a `Bank.transfer` return-type change (see Alternatives).

> **For the owner: one small change below the API (Q2).** `Bank.deposit`, `withdraw` and
> `transfer` now check that the account exists *before* they take its lock. Callers see the
> same errors in the same order. This settles CR 06 follow-up 4.

| # | Question | Default used |
| --- | --- | --- |
| Q1 | What does `POST /transfers` return? | **`201` with a `TransactionOut` of the sender's `TRANSFER_OUT`**, which is exactly what `Bank.transfer` returns (CR 07 Q3). Its `transfer_id` is "the transfer ID" of the AC. A test proves it is the same ID as on the receiver's `TRANSFER_IN` in the ledger. It is the same schema as a deposit or withdrawal, so every money `POST` answers with "the entry this request wrote on the account you acted on". |
| Q2 | Unknown IDs grow the lock registry (CR 06 Q4). Fix it here? | **Yes, in `Bank`:** a private `_require_accounts_exist(*account_ids)` runs one read-only unit of work *before* the locks are taken, in `_change_balance` and in `transfer` (after the same-account check). Accounts are never deleted (CR 14 closes, CR 15 anonymises, both keep the ID), so an account found there still exists once the lock is held. The registry is then bounded by the number of accounts. The error order is unchanged: ID guards, then same account (transfers), then sender not found, then receiver not found, then the domain checks. The cost is one extra read per operation. |
| Q3 | Statement bounds: dates or datetimes? Which checks? | **Optional, timezone-aware ISO 8601 datetimes, half-open `[from, to)`**, which is exactly `Bank.statement`'s contract (CR 08 Q1). They are declared as a query model `StatementQuery`. Each bound is a `UtcBound`: Pydantic's `AwareDatetime`, then converted to UTC by an `AfterValidator` (plan review 1, M1). The schema rejects with `422 validation_error`: a naive datetime, a date without a time (`2026-01-01`, which Pydantic reads as naive midnight), text that is not a datetime, an empty `?from=`, a bound with no UTC equivalent (`0001-01-01T00:00:00+01:00`, `9999-12-31T23:59:59-01:00`), `from` after `to`, and unknown query parameters (Q11). `from == to` is allowed (an empty period, as in `Bank`). Dates are not converted: "which day, in whose time zone" depends on the customer, and a client can send `2026-01-01T00:00:00+01:00`. |
| Q4 | Field names for the period in the statement *response*? | **`start` and `end`**, like `Statement` and `Bank.statement`. Only the query parameters are `from` / `to`, as the CR spells them. `from` is a Python keyword, so a response field named `from` would need an alias (see Reasoning). |
| Q5 | Which `Transaction` fields does `TransactionOut` show? | **`id`, `account_id`, `type`, `amount`, `balance_after`, `timestamp`, `transfer_id`, `title`.** `transfer_id` and `title` are always present, `null` when unset, so every transaction has the same shape. **Left out:** `client_name`, a snapshot of the owner's name (personal data, which CR 15 must decide about for old entries); `client_id` (the account's owner, available from `GET /accounts/{id}`); and `performed_by` (always the nil UUID until CR 11, and after that it would show customers admin user IDs). Adding a field later doesn't break clients; removing one does. |
| Q6 | Shape of the report totals? | **A JSON object keyed by currency, each value a `MoneyOut`**: `{"USD": {"amount": "250.00", "currency": "USD"}}`. It is keyed by currency, as CR 08's note asks, and every money value stays a `MoneyOut`, as CR 09 Q5 chose (the same accepted repetition as `currency` plus `balance.currency` on an account). Currencies appear in `Currency` order, and an empty bank gives `{}`. |
| Q7 | Shape of the report's clients? | **`clients: [{"client": ClientOut, "accounts": [AccountOut, ...]}]`**, mirroring `ClientBalances`, in creation order. A client without accounts has `"accounts": []`. |
| Q8 | A transfer title of `""` or only spaces? | **`422 invalid_transfer_title`**, from the domain (CR 07 Q6). It is not quietly mapped to `null`. Leaving `title` out or sending `null` means no title. The schema sets no `max_length`: Pydantic would count before stripping, like the client name (CR 09 Q7). |
| Q9 | Which router holds which route? | **Routers own URL prefixes** (CR 09). Deposits, withdrawals and the statement go in `routes/accounts.py`; `POST /transfers` goes in a new `routes/transfers.py`; `GET /admin/balances` goes in a new `routes/admin.py` (CR 11 adds the admin role there). |
| Q10 | `performed_by` before CR 11? | **`SYSTEM_USER_ID`**, passed by each route by keyword. CR 11 replaces it with the logged-in user. |
| Q11 | Unknown query parameters on the statement? | **Rejected** (`extra="forbid"` on `StatementQuery`) with `422 validation_error`. Without it, a typo such as `?form=...` would silently return the full history with `200`. This is the same reasoning as CR 09 Q8 for bodies. The Python field names count as unknown too: `?start=` is rejected, so the API has exactly one spelling per parameter. |
| Q12 | `Location` header on the `201`s? | **No**, as in CR 09 Q10. There is no `GET /transactions/{id}` to point to. |

## Design

**Layers:** API (new routes and schemas) and one private helper in the service (`Bank`, Q2).
No domain, repository or unit-of-work change. **No change to the architecture:**
`architecture.md` already lists these five endpoints and leaves the lock-registry question to
CR 10. This plan fills in the details.

The snippets below are compacted for reading; `ruff format` wraps anything over 100 characters.

```
src/banking/api/
├── main.py              # + include transfers.router and admin.router
├── routes/
│   ├── accounts.py      # + POST /{account_id}/deposits, /withdrawals, GET /{account_id}/statement
│   ├── transfers.py     # new: POST /transfers
│   └── admin.py         # new: GET /admin/balances
└── schemas/
    ├── money.py         # + MoneyIn
    ├── transactions.py  # new: TransactionOut
    ├── transfers.py     # new: TransferCreate
    ├── statements.py    # new: UtcBound, StatementQuery, StatementOut
    └── reports.py       # new: ClientBalancesOut, BalancesReportOut
```

### `bank.py`: check that accounts exist before locking (Q2)

```python
async def _require_accounts_exist(self, *account_ids: UUID) -> None:
    """Raise AccountNotFoundError for the first unknown ID. Call before taking any lock.

    Locks are created on first use and never removed, so locking an ID that doesn't exist
    would leave an entry behind for good, and HTTP callers can send any UUID. Accounts are
    never deleted, so an account found here still exists once its lock is held.
    """
    async with self._new_uow() as uow:  # read-only: nothing staged, the commit is a no-op
        for account_id in account_ids:
            await uow.accounts.get(account_id)
```

- In `_change_balance`, insert `await self._require_accounts_exist(account_id)` after the two
  `_require_uuid` guards and before the `async with (lock, uow)`.
- In `transfer`, insert `await self._require_accounts_exist(from_account_id, to_account_id)`
  after the same-account check and before `sorted(...)`. The sender is checked first, so an
  unknown sender is still reported before an unknown receiver.
- The lookups inside the locked block stay: they load the copies that get changed.
- **Two units of work, not one wrapped around the lock** (plan review 1, N1). Opening one unit
  of work, checking, then taking the lock and reading on in that unit would work with the
  in-memory storage. With a database at snapshot isolation (`REPEATABLE READ`, which
  `architecture.md` names), the snapshot starts at the first read, *before* the lock wait, so
  the locked section would read a stale balance: a lost update. So the shape is a short
  read-only unit, then the lock, then a fresh unit inside it. This check-then-act is only safe
  because the fact it checks can never become false: accounts are never deleted. In Java terms,
  it is a double-checked lookup that is safe only because the value is never removed.
- Update the docstrings: the class docstring says the account is looked up before its lock is
  taken. The `Raises` sections don't change.

### `schemas/money.py`: `MoneyIn`

```python
class MoneyIn(BaseModel):
    """Request body of a deposit or withdrawal: an amount as text, and its currency."""

    model_config = ConfigDict(extra="forbid")

    amount: AmountIn  # required here; AccountOpen's initial_balance has a default
    currency: Currency
```

### `schemas/transactions.py`: `TransactionOut`

```python
class TransactionOut(BaseModel):
    """One ledger entry in responses: amounts as MoneyOut, the time in UTC (ISO 8601, "Z")."""

    id: UUID
    account_id: UUID
    type: TransactionType
    amount: MoneyOut
    balance_after: MoneyOut
    timestamp: datetime
    transfer_id: UUID | None  # set on both entries of a transfer
    title: str | None  # a transfer's title

    @classmethod
    def from_domain(cls, transaction: Transaction) -> Self:
        """Build the response schema from a domain Transaction (no names, no performed_by: Q5)."""
        return cls(
            id=transaction.id,
            account_id=transaction.account_id,
            type=transaction.type,
            amount=MoneyOut.from_domain(transaction.amount),
            balance_after=MoneyOut.from_domain(transaction.balance_after),
            timestamp=transaction.timestamp,
            transfer_id=transaction.transfer_id,
            title=transaction.title,
        )
```

`transfer_id` and `title` have no default, so mypy makes `from_domain` pass them. They are
still `null` in JSON when unset. Pydantic writes a `datetime` whose `tzinfo` is UTC with a
trailing `Z` (`"2026-01-15T09:30:00Z"`; confirmed in plan review 1), and every
`Transaction.timestamp` is UTC (CR 03).

### `schemas/transfers.py`: `TransferCreate`

```python
class TransferCreate(BaseModel):
    """Request body of POST /transfers. Named fields, so sender and receiver can't be swapped."""

    model_config = ConfigDict(extra="forbid")

    from_account_id: UUID
    to_account_id: UUID
    amount: AmountIn
    currency: Currency
    # The title rules (1 to 140 characters after stripping) live in the domain only (Q8).
    title: str | None = Field(
        default=None,
        description="Optional; 1 to 140 characters after stripping surrounding whitespace.",
        examples=["Rent for January"],
    )
```

### `schemas/statements.py`: `UtcBound`, `StatementQuery`, `StatementOut`

```python
def _to_utc(moment: datetime) -> datetime:
    """Convert a bound to UTC here: out of range is then a 422, not an OverflowError (a 500)."""
    try:
        return moment.astimezone(UTC)
    except OverflowError:
        # Pydantic turns only ValueError / AssertionError raised in a validator into a
        # validation error; an OverflowError would escape as a bug.
        raise ValueError("must be a moment between the years 1 and 9999 in UTC") from None


type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""A statement bound: timezone-aware ISO 8601, converted to UTC (a field error if impossible)."""


class StatementQuery(BaseModel):
    """Query parameters of GET /accounts/{account_id}/statement: the period [from, to)."""

    # Unknown parameters are an error: a typo such as ?form= would otherwise return everything.
    model_config = ConfigDict(extra="forbid")

    # `from` is a Python keyword, so the fields have other names and the aliases are the
    # parameter names. FastAPI builds this model itself; our code never calls its __init__.
    start: UtcBound | None = Field(
        default=None, alias="from", description="Included. ISO 8601 with a time zone."
    )
    end: UtcBound | None = Field(
        default=None, alias="to", description="Excluded. ISO 8601 with a time zone."
    )

    @model_validator(mode="after")
    def check_period_order(self) -> Self:
        """Reject from > to here, so Bank never raises its ValueError (a 500) for it."""
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("from must not be after to")
        return self


class StatementOut(BaseModel):
    """One account's statement for [start, end): its entries, totals and balances."""

    account: AccountOut  # the account now; closing_balance is the balance at the period's end
    start: datetime | None  # UTC; null: from the first transaction
    end: datetime | None  # UTC, excluded; null: up to the latest transaction
    opening_balance: MoneyOut
    transactions: list[TransactionOut]  # oldest first
    total_in: MoneyOut
    total_out: MoneyOut
    closing_balance: MoneyOut

    @classmethod
    def from_domain(cls, statement: Statement) -> Self: ...  # every field, explicitly
```

- **Why convert to UTC in the schema (plan review 1, M1).** `AwareDatetime` accepts
  `9999-12-31T23:59:59-01:00` and `0001-01-01T00:00:00+01:00`. Both are valid and
  timezone-aware, but neither has a UTC equivalent inside `datetime`'s range (years 1 to 9999).
  `Bank.statement` converts its bounds with `astimezone(UTC)`, which raised `OverflowError`, so
  one unauthenticated `GET` returned `500 internal_error`. Converting at the edge, with the
  overflow re-raised as `ValueError`, gives `422 validation_error` at `loc ["query", "from"]`,
  `type value_error`. The review confirmed this, and confirmed that an in-range edge such as
  `9999-12-31T23:59:59Z` still returns `200`. As a bonus, `Bank` now always receives UTC bounds
  from HTTP (its `_as_utc` is a no-op on that path), and `check_period_order` compares two UTC
  values.
- **`type UtcBound = Annotated[...]`** follows guide 06 §8's one alias style, like `AmountIn`.
  Pydantic keeps the `AwareDatetime` check and the `AfterValidator`, and in OpenAPI the bounds
  become `$ref: UtcBound`, just as `AmountIn` is a component (review N5).
- **Comparing datetimes is correct across zones in Python:** `>` compares the instants. After
  `_to_utc` both values are UTC anyway.
- **Facts verified in plan review 1** (FastAPI 0.168.0, Pydantic 2.14.4): the aliases work
  (`?from=` / `?to=` fill `start` / `end`), and OpenAPI lists `from` and `to`. `?form=` and
  `?start=` are both rejected as `extra_forbidden`. A naive or date-only bound is
  `timezone_aware` at `["query", "<name>"]`; `yesterday` and an empty `?from=` are
  `datetime_from_date_parsing`. The `from > to` error is `value_error` at `["query"]`, with msg
  `Value error, from must not be after to` (Pydantic adds the prefix, so tests assert "contains").
  No fallback is planned: if a FastAPI upgrade breaks this, the statement tests fail.
- **The method is public (`check_period_order`), not `_check...`:** Pydantic treats
  underscore names on a model specially (private attributes), so this follows its docs'
  style.

### `schemas/reports.py`: `ClientBalancesOut`, `BalancesReportOut`

```python
class ClientBalancesOut(BaseModel):
    """One client and their accounts, in opening order."""

    client: ClientOut
    accounts: list[AccountOut]

    @classmethod
    def from_domain(cls, entry: ClientBalances) -> Self: ...


class BalancesReportOut(BaseModel):
    """Every client with their accounts, and the bank's total per currency held."""

    clients: list[ClientBalancesOut]  # creation order
    totals: dict[Currency, MoneyOut]  # Currency order; no grand total (no exchange rates)

    @classmethod
    def from_domain(cls, report: BalancesReport) -> Self:
        return cls(
            clients=[ClientBalancesOut.from_domain(entry) for entry in report.clients],
            totals={currency: MoneyOut.from_domain(total) for currency, total in report.totals.items()},
        )
```

A `StrEnum` key is written as its value (`"USD"`), and a dict keeps its insertion order in JSON,
so `report.totals`' `Currency` order carries through (confirmed in review, even when the EUR
account was opened first). In OpenAPI, `dict[Currency, MoneyOut]` becomes
`additionalProperties: MoneyOut` with `propertyNames: {$ref: Currency}`. That keyword is valid
in JSON Schema 2020-12 / OpenAPI 3.1, but Swagger UI shows it as a plain object. It is the Python
counterpart of a Java `Map<Currency, MoneyDto>` (review N4).

### Routes

```python
# routes/accounts.py (added to the existing router, prefix "/accounts")
@router.post(
    "/{account_id}/deposits",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.ACCOUNT_CLOSED, ErrorCode.INVALID_AMOUNT,
        ErrorCode.CURRENCY_MISMATCH, ErrorCode.VALIDATION_ERROR,
    ),
)
async def deposit(account_id: UUID, body: MoneyIn, bank: BankDep) -> TransactionOut:
    """Add money to the account; returns the DEPOSIT transaction."""
    money = Money.parse(body.amount, body.currency)  # input conversion, as in open_account
    transaction = await bank.deposit(account_id, money, performed_by=SYSTEM_USER_ID)  # CR 11
    return TransactionOut.from_domain(transaction)


@router.post("/{account_id}/withdrawals", ...)  # same codes plus ErrorCode.INSUFFICIENT_FUNDS
async def withdraw(account_id: UUID, body: MoneyIn, bank: BankDep) -> TransactionOut: ...


@router.get(
    "/{account_id}/statement",
    responses=problem_responses(ErrorCode.ACCOUNT_NOT_FOUND, ErrorCode.VALIDATION_ERROR),
)
async def get_statement(
    account_id: UUID, period: Annotated[StatementQuery, Query()], bank: BankDep
) -> StatementOut:
    """Return the account's statement for [from, to); the full history without bounds."""
    statement = await bank.statement(account_id, start=period.start, end=period.end)
    return StatementOut.from_domain(statement)


# routes/transfers.py
router = APIRouter(prefix="/transfers", tags=["transfers"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(
        ErrorCode.SAME_ACCOUNT_TRANSFER, ErrorCode.ACCOUNT_NOT_FOUND,
        ErrorCode.INVALID_TRANSFER_TITLE, ErrorCode.ACCOUNT_CLOSED, ErrorCode.CURRENCY_MISMATCH,
        ErrorCode.INVALID_AMOUNT, ErrorCode.INSUFFICIENT_FUNDS, ErrorCode.VALIDATION_ERROR,
    ),
)
async def create_transfer(body: TransferCreate, bank: BankDep) -> TransactionOut:
    """Move money between two accounts in one currency; returns the sender's TRANSFER_OUT (Q1)."""
    money = Money.parse(body.amount, body.currency)
    outgoing = await bank.transfer(
        body.from_account_id, body.to_account_id, money,
        performed_by=SYSTEM_USER_ID, title=body.title,
    )
    return TransactionOut.from_domain(outgoing)


# routes/admin.py
router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/balances")  # no parameters, so no responses= (like GET /clients)
async def balances_report(bank: BankDep) -> BalancesReportOut:
    """Every client's accounts and balances, with totals per currency (admin only from CR 11)."""
    return BalancesReportOut.from_domain(await bank.balances_report())
```

`main.py` adds `app.include_router(transfers.router, prefix=API_PREFIX)` and the same for
`admin.router`.

**Check order through HTTP** (CR 09's rule, now for money): FastAPI validates first, then the
route's `Money.parse`, then `Bank`'s own order. So `"10.001"` sent to an unknown account is
`422 invalid_amount`, while `"-5.00"` (which parses) sent to an unknown account is
`404 account_not_found`, because `Bank` looks the account up before the domain checks the sign.
A transfer to the same unknown account twice is `422 same_account_transfer`.

### Test fixtures and helpers (plan review 1, S1)

- **`tests/conftest.py`:** `opened_account` (Ann Smith, USD, `100.00`, opened through `bank`)
  and `other_account` (Ben Jones, USD, `100.00`) **move here from `test_bank.py` unchanged**,
  because the API tests use them too: `opened_account` as the account acted on, and
  `other_account` as a transfer's receiver
  ([guide 07 §4](../../../python-guide/07-testing.md), "DO put fixtures used by several files in
  `tests/conftest.py`"). pytest finds fixtures by name, not by import, so no test that uses them
  changes. One name for one setup avoids twin fixtures that only differ in name.
- **`tests/helpers.py`:** `async def close_in_storage(new_uow: UnitOfWorkFactory, account_id: UUID) -> None`
  closes an account through storage (status is a plain attribute until CR 14 adds `close()`).
  The API tests use it, and so do `test_bank.py`'s two closed-account tests, in place of their
  inline copies. That leaves one way to do it.

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/bank.py` | **Modified.** `_require_accounts_exist`, called from `_change_balance` and `transfer` before the locks (Q2); class docstring. |
| `src/banking/api/schemas/money.py` | **Modified.** `MoneyIn`. |
| `src/banking/api/schemas/transactions.py` | **New.** `TransactionOut`. |
| `src/banking/api/schemas/transfers.py` | **New.** `TransferCreate`. |
| `src/banking/api/schemas/statements.py` | **New.** `_to_utc`, `type UtcBound`, `StatementQuery`, `StatementOut`. |
| `src/banking/api/schemas/reports.py` | **New.** `ClientBalancesOut`, `BalancesReportOut`. |
| `src/banking/api/routes/accounts.py` | **Modified.** `deposit`, `withdraw`, `get_statement`; module docstring. |
| `src/banking/api/routes/transfers.py` | **New.** `create_transfer`. |
| `src/banking/api/routes/admin.py` | **New.** `balances_report`. |
| `src/banking/api/main.py` | **Modified.** Include the two new routers. |
| `tests/test_bank.py` | **Modified.** New `test_operation_on_unknown_account_leaves_no_lock_behind`. `test_operation_on_another_account_does_not_wait_for_a_locked_account` gets four units in its iterator (each balance operation now opens a read-only check first, then the locked unit; the gate is the withdrawal's *second*) and an updated comment. `opened_account` and `other_account` move out to `conftest.py`. The two inline closes (the closed-account deposit/withdraw test and the closed-account transfer test) use `close_in_storage`. |
| `tests/conftest.py` | **Modified.** `opened_account` and `other_account`, moved from `test_bank.py` unchanged. |
| `tests/helpers.py` | **Modified.** `close_in_storage`. |
| `tests/api/test_api_accounts.py` | **Modified.** Deposit, withdrawal and statement tests (see Test plan). |
| `tests/api/test_api_transfers.py` | **New.** Transfer tests. |
| `tests/api/test_api_admin.py` | **New.** Balances report tests. |
| `tests/api/test_api_main.py` | **Modified.** The route-table test is renamed `test_api_routes_are_exactly_the_documented_endpoints` and gets the five new pairs. |
| `docs/project/api-errors.md` | **Modified.** Every "from CR 10" marker becomes the real endpoint list (`account_not_found`, `insufficient_funds`, `account_closed`, `invalid_amount`, `currency_mismatch`, `invalid_transfer_title`, `same_account_transfer`). `validation_error`'s examples gain the statement query: a bound without a time zone, a bound outside years 1 to 9999 once converted to UTC, `from` after `to`, an unknown query parameter (including `start` / `end`, which are not parameter names). Short notes: a `+` in an offset must be sent as `%2B` in a URL (a raw `+` reads as a space, so the value is no longer a valid datetime), or use `Z`; an empty `?from=` is an error, not "no bound"; a repeated parameter (`?from=a&from=b`) uses the last value. |
| `docs/project/architecture.md` | **Modified.** Status line (CR 10 implemented). Layout: `routes/transfers.py`, `routes/admin.py`, `schemas/transactions.py`, `transfers.py`, `statements.py`, `reports.py`, `MoneyIn` in `money.py`. Transfer section: the API returns the `TRANSFER_OUT` (Q1), replacing the "CR 10 decides" sentence. Statement section: "CR 10 rejects them with 422 first" becomes what it does (Q3, including the UTC conversion at the edge). Concurrency, lock registry: the existence check before locking (Q2), replacing "CR 10 decides", with the two-units-of-work explanation (the snapshot-isolation reason and "safe only because accounts are never deleted") kept word for word. The check-order lines for `deposit` / `withdraw` / `transfer` gain the existence check. "HTTP API" gets "Details (CR 10)": `TransactionOut` fields (Q5), statement query and response names (Q3, Q4, Q11), report shape (Q6, Q7), the HTTP check order. |
| `docs/python-guide/09-fastapi.md` | **Modified.** §3 gets a short subsection, "Query parameters as a model", using `StatementQuery`: `Annotated[Model, Query()]`, `alias="from"` because `from` is a keyword, `AwareDatetime` plus an `AfterValidator` (and why only `ValueError` / `AssertionError` become validation errors, so the `OverflowError` is re-raised), a `model_validator` for a rule across two fields (in Java, a class-level Bean Validation constraint), and `extra="forbid"` for query strings. One sentence on why the response says `start` / `end`. |
| `docs/python-guide/08-async.md` | **Modified.** §5 registry paragraph: one or two sentences. Don't let untrusted keys create entries in a registry that never shrinks; `Bank` checks that the account exists in its own short unit of work before it takes the lock. |
| `docs/python-guide/07-testing.md` | **Modified.** §10 tree: `test_api_transfers.py` and `test_api_admin.py`. |

## Implementation steps

Each step starts with a failing test, then the smallest code that passes, then `pytest`,
`ruff check .`, `ruff format --check .` and `mypy`.

1. **Fixtures and the lock registry (Q2).** First move `opened_account` and `other_account` to
   `conftest.py`, renaming the stored receiver `other_account` to **`opened_other_account`** in
   both `conftest.py` and `test_bank.py` (plan review 2, S1: `tests/test_account.py` and
   `tests/test_statement.py` already define an unstored `other_account`) and add `close_in_storage`, using it in `test_bank.py`'s two closed-account
   tests. This is a pure refactor: the suite stays green. Then write
   `test_operation_on_unknown_account_leaves_no_lock_behind`. It is red: `deposit` and
   `withdraw` leave one entry, and a transfer with an unknown receiver leaves two. Add
   `_require_accounts_exist` and call it in `_change_balance` and `transfer`.
   `test_operation_on_another_account_does_not_wait_for_a_locked_account` now fails: the gate
   lands on the withdrawal's existence check, outside the lock, and `next(units)` raises
   `StopIteration` during the deposit. Change its iterator to four units, in order: a plain
   unit, the gated unit, then two plain units. Then the whole `test_bank.py` passes, including
   the race and deadlock tests.
2. **Deposit.** Write `test_deposit_returns_201_with_the_transaction` (red: 404
   `route_not_found`). Add `MoneyIn`, `schemas/transactions.py` and the `deposit` route.
   Rename the route-table test to `test_api_routes_are_exactly_the_documented_endpoints` and
   add the deposit pair. It lists CR 09's six routes exactly, so it goes red as soon as a
   route is added, and steps 3 to 6 each add their own pair the same way. Then add the rest of
   the deposit-and-withdrawal tests, parametrized over both paths where the rule is shared
   (they go red on the `/withdrawals` cases).
3. **Withdrawal.** Add the `withdraw` route; the shared tests and the withdrawal-only tests
   (`insufficient_funds`) pass.
4. **Transfers.** Write `test_transfer_returns_201_with_the_senders_transaction` (red). Add
   `TransferCreate`, `routes/transfers.py` and the router in `main.py`, then the remaining
   transfer tests.
5. **Statement.** Write `test_statement_returns_the_full_history_with_totals` (red). Add
   `schemas/statements.py` (with `UtcBound`) and `get_statement`. Then the period, time zone and
   bounds tests, including
   `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error`. The
   alias, `extra="forbid"` and error-shape facts these tests pin were verified in plan review 1
   (see Design). No fallback is planned.
6. **Balances report.** Write `test_balances_without_clients_returns_an_empty_report` (red).
   Add `schemas/reports.py`, `routes/admin.py` and the router, then the full-report test.
7. **OpenAPI.** The existing whole-document OpenAPI tests (problem media type, no
   `HTTPValidationError`) cover the new routes with no change; confirm they pass. Open `/docs`
   once by hand (`fastapi dev`) and check that the statement shows `from` / `to` query
   parameters (as `UtcBound`) and that each new route lists its error codes.
8. **Docs.** `api-errors.md`, `architecture.md`, guides 07, 08 and 09, as listed above.
   `test_every_error_code_is_documented` still passes (no new codes).
9. **Mutation checks.** Run each one with `PYTHONDONTWRITEBYTECODE=1`, as in CR 08, and revert
   it afterwards:
   - A: remove the `_require_accounts_exist` call from `_change_balance`. The deposit and
     withdrawal cases of the lock test must fail.
   - B: remove it from `transfer`. The transfer cases of the lock test must fail.
   - C: replace `UtcBound` with plain `datetime` in `StatementQuery`. The naive-bound test must
     fail: `Bank` raises `ValueError`, which the default `ASGITransport` re-raises into the test.
   - D: remove `check_period_order`. The `from`-after-`to` test must fail in the same way.
   - E: remove `extra="forbid"` from `StatementQuery`. Both cases of the unknown-parameter test
     (`?form=`, `?start=`) must fail with a `200`.
   - F: pass `title=None` instead of `body.title` in `create_transfer`. The title assertion in
     the 201 test must fail.
   - G: remove the `AfterValidator(_to_utc)` from `UtcBound`, leaving `AwareDatetime`. The
     out-of-UTC-range test must fail with `OverflowError` raised into the test.
10. **Final checks:** `pytest --cov=banking` (at least 90%; aim for 100% of `api/` and
    `bank.py`), `ruff check .`, `ruff format --check .`, `mypy`, and
    `python scripts/release_guard.py`. No dependency changes, so `pip-audit` is optional. Grep
    the changed files for this repository's URL and for local paths (private-data rule).

## Test plan

API tests arrange through `bank` (or the shared `opened_account` / `other_account`), act
through HTTP with full `/api/v1/...` URLs, and check errors with `assert_problem`. Following
guide 09 §7, there is one API test per error mapping, not a re-test of every business rule.

| Acceptance criterion | Test(s) |
| --- | --- |
| `POST /accounts/{id}/deposits` and `/withdrawals` with `{"amount": "10.00", "currency": "USD"}` return the created transaction (201) | `tests/api/test_api_accounts.py`: `test_deposit_returns_201_with_the_transaction` and `test_withdraw_returns_201_with_the_transaction` (the whole body except `id`: `account_id`, `type`, `amount`, `balance_after`, `timestamp == "2026-01-15T09:30:00Z"` from the fixed clock, `transfer_id` and `title` `null`), `test_money_operation_changes_the_balance` (parametrized over both paths: `GET /accounts/{id}` afterwards), `test_money_operation_is_performed_by_the_system_user` (reads the ledger through `new_uow`) |
| `POST /transfers` with `from_account_id`, `to_account_id`, `amount`, `currency`, optional `title` returns both transactions / the transfer ID (201), read as the `TRANSFER_OUT` with its `transfer_id` (Q1) | `tests/api/test_api_transfers.py`: `test_transfer_returns_201_with_the_senders_transaction` (`type == "TRANSFER_OUT"`, sender's `balance_after`, `title`), `test_transfer_id_links_to_the_receivers_entry` (the body's `transfer_id` equals the `TRANSFER_IN`'s in the receiver's ledger), `test_transfer_moves_money_between_the_accounts`, `test_transfer_without_title_has_null_title` (parametrized: field left out, `null`), `test_transfer_response_shows_nothing_of_the_receiver` (the keys are exactly `TransactionOut`'s, and `account_id` is the sender's) |
| `GET /accounts/{id}/statement?from=&to=` returns the statement | `tests/api/test_api_accounts.py`: `test_statement_returns_the_full_history_with_totals` (opening `"0.00"`, three entries oldest first, `total_in`, `total_out`, `closing_balance`, `start` / `end` `null`, `account`), `test_statement_after_the_last_transaction_has_only_an_opening_balance` (`from` one minute after `FIXED_TIME`: no entries, opening equals closing), `test_statement_accepts_bounds_in_any_time_zone` (`from=2026-01-15T10:30:00+01:00`, sent with httpx `params=` so the `+` is encoded; the entry at `FIXED_TIME` is included and `start == "2026-01-15T09:30:00Z"`), `test_statement_with_equal_bounds_is_empty` |
| `GET /admin/balances` returns all clients' balances with per-currency totals | `tests/api/test_api_admin.py`: `test_balances_without_clients_returns_an_empty_report` (`{"clients": [], "totals": {}}`), `test_balances_returns_every_client_with_accounts_and_totals` (two clients, one with an EUR account opened before a USD account and one with none; the exact JSON, totals `{"USD": ..., "EUR": ...}` in `Currency` order) |
| Every error from CR 06 to CR 08 returns the documented status and `code` (one test per error) | **Deposits and withdrawals** (`test_api_accounts.py`, parametrized over both paths unless noted): `test_money_operation_on_unknown_account_returns_404_account_not_found`, `test_money_operation_on_closed_account_returns_409_account_closed`, `test_money_operation_in_another_currency_returns_422_currency_mismatch`, `test_money_operation_with_invalid_amount_returns_422_invalid_amount` (`"0.00"`, `"-5.00"`, `"10.001"`, `"1000000000000000.00"`; `detail` is the domain message), `test_deposit_above_maximum_balance_returns_422_invalid_amount`, `test_withdraw_more_than_balance_returns_409_insufficient_funds`. **Transfers** (`test_api_transfers.py`): `test_transfer_to_same_account_returns_422_same_account_transfer`, `test_transfer_with_unknown_account_returns_404_account_not_found` (sender / receiver), `test_transfer_with_invalid_title_returns_422_invalid_transfer_title` (`""`, `"   "`, 141 characters), `test_transfer_with_closed_account_returns_409_account_closed` (sender / receiver), `test_transfer_in_another_currency_returns_422_currency_mismatch`, `test_transfer_with_invalid_amount_returns_422_invalid_amount` (`"0.00"`, `"-1.00"`, `"10.001"`), `test_transfer_more_than_balance_returns_409_insufficient_funds`. **Statement** (`test_api_accounts.py`): `test_statement_of_unknown_account_returns_404_account_not_found`, `test_statement_with_naive_bound_returns_422_validation_error` (`from` / `to`, plus date-only `"2026-01-01"`; `loc == ["query", <name>]`, `type == "timezone_aware"`), `test_statement_with_malformed_bound_returns_422_validation_error` (`"yesterday"`, empty), `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error` (`from=0001-01-01T00:00:00+01:00`, `to=9999-12-31T23:59:59-01:00`; `loc == ["query", <name>]`, `type == "value_error"`), `test_statement_with_from_after_to_returns_422_validation_error` (error `type == "value_error"`, message contains `from must not be after to`), `test_statement_with_unknown_query_parameter_returns_422_validation_error` (`?form=...` and `?start=...`; `type == "extra_forbidden"`). **Service** (`tests/test_bank.py`): `test_operation_on_unknown_account_leaves_no_lock_behind` (deposit, withdraw, transfer with unknown sender, transfer with unknown receiver) |
| Request amounts only as strings with at most 2 decimals; response amounts are strings | `test_money_operation_with_malformed_amount_returns_422_validation_error` (JSON number `10.5`, `"abc"`, `"1e5"`, Arabic-Indic `"١٠"`; both paths) and `test_money_operation_with_unknown_field_returns_422_validation_error` in `test_api_accounts.py`; `test_transfer_with_malformed_body_returns_422_validation_error` (missing `to_account_id`, JSON number amount, unknown field, malformed UUID) in `test_api_transfers.py`; the `"10.001"` cases above (more than 2 decimals is `invalid_amount`); `test_deposit_pads_amounts_to_two_decimals` (`"10"` → `"10.00"` in `amount` and `balance_after`); every 201 / 200 test compares amounts as strings |
| Routes exist exactly as documented | `test_api_routes_are_exactly_the_documented_endpoints` in `test_api_main.py`; the existing OpenAPI tests cover the new routes |

Details the tests pin:

- **No generated ID or current time is asserted.** Times come from `fixed_clock`
  (`FIXED_TIME`, `2026-01-15T09:30:00Z`); IDs come from the arranged objects, the response, or
  the ledger.
- **The lock test is white-box on purpose:** it asserts `not bank._locks`. The registry has no
  public view, and adding one only for a test would be API for tests. CR 05 made the same
  stated exception for `repr(storage)`. The comment in the test says so.
- **Closed accounts** are arranged with `close_in_storage` (no `close()` until CR 14).
- **`test_deposit_above_maximum_balance_...`** opens an account at `"999999999999999.99"` and
  deposits `"0.01"`.
- **`?start=` is rejected:** this pins that the parameter names are `from` / `to` and never
  the Python field names. A future `populate_by_name=True` (or Pydantic's `validate_by_name`)
  would otherwise quietly open a second spelling of the API.

## Standards that apply

- [09 §2 thin routes](../../../python-guide/09-fastapi.md#2-where-the-api-sits-in-this-project):
  one `Bank` call per route; `Money.parse` is input conversion.
- [09 §3 a route](../../../python-guide/09-fastapi.md#3-a-route-step-by-step): `from_domain`
  classmethods, `extra="forbid"`, schemas don't repeat domain rules (title length, Q8), `""`
  paths, `responses=problem_responses(...)` with `validation_error`.
- [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place):
  no new mapping, routes never raise `HTTPException`; a client's bad input is never a 500
  (the `UtcBound` conversion).
- [09 §7 testing](../../../python-guide/09-fastapi.md#7-testing-the-api): `api` fixture,
  `assert_problem`, arrange through `bank`.
- [08 §5 locks](../../../python-guide/08-async.md): the lock registry, never removing a lock,
  the gated concurrency test.
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `Self`, `X | None`,
  `type UtcBound = Annotated[...]`, `Annotated[..., Query()]`, no `Any`.
- [07 §1 layout](../../../python-guide/07-testing.md#1-layout-and-naming) (`test_api_` files,
  one shared `conftest.py`), [§4 fixtures](../../../python-guide/07-testing.md) (fixtures used
  by several files live in `conftest.py`),
  [§6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste)
  (both money paths, both transfer sides).
- `CLAUDE.md` money rules: `Decimal` via `Money.parse`, never `float`; JSON amounts are
  strings.

## Reasoning: why this approach

**Routes only, because CR 09 did the groundwork.** CR 09 mapped every `BankingError`, built
`AmountIn` and `MoneyOut`, and added tests that check every route's OpenAPI entry. So this CR
mostly writes schemas and five thin routes. Each route makes one `await bank.x(...)` call. The
tests are the bigger part, because the AC asks for one test per error.

**The transfer response is the sender's entry (Q1).** Read literally, "both transactions"
would put the `TRANSFER_IN` into the sender's response. That entry holds the receiver's
`balance_after`. CR 07 deliberately keeps it out of `Bank.transfer`'s return value, so no
caller can leak it by accident. In CR 11 a customer may transfer to someone else's account,
and the response would then show a stranger's balance. The AC's other reading, "the transfer
ID", is met in full: the `TRANSFER_OUT` carries `transfer_id`, and a test proves it is the
receiver entry's ID too. Reusing `TransactionOut` also gives the three money `POST`s one
response shape. In Java terms, the service returns one DTO per command, not a composite object
with a field the caller must remember to drop.

**Existence before locking (Q2).** Today `_lock_for` creates a lock for any `UUID`, before
the account is loaded. Locks are never removed, which is the safe choice explained in CR 06.
So every random ID an HTTP caller sends stays in memory for good, an unbounded growth anyone
can trigger. The fix keeps every concurrency rule as it is: one short read-only unit of work
runs before the lock, and since accounts are never deleted, "exists" can't turn false before the
lock is taken. It is a separate unit of work on purpose (see Design: a database snapshot taken
before the lock wait would be stale inside the lock). It costs one extra read per operation;
with a database that would be one extra query, still cheap. It belongs in `Bank`, not in the
route: the registry is `Bank`'s, and a route would need a second `Bank` call. The alternatives
(a `WeakValueDictionary`, removing the lock after a failed lookup) are the "subtle" options
CR 06 rejected, because a waiting task can still hold the lock being removed. The cost: one
existing concurrency test counted units of work and must be told about the extra one.

**The statement query is a Pydantic model, not two loose parameters.** The `from > to` rule
involves two parameters, so it can't live on either one alone. In a model it is a
`model_validator`. Pydantic wraps its `ValueError` in a validation error and FastAPI raises
that as a `RequestValidationError`, so the error handler from CR 09 answers
`422 validation_error` with no new code. With loose parameters, the check would sit in the
route body, and the route would then have to raise an HTTP error itself, which CR 09 forbids.
The model also gives `extra="forbid"` for the query string (Q11) and documents both parameters
in OpenAPI.

**Every input problem with the bounds is caught at the edge (plan review 1, M1).** Revision 1
claimed that `AwareDatetime` plus the order check meant `Bank` could never fail on HTTP input.
The review found a gap: a timezone-aware bound near year 1 or year 9999 is valid input but has
no UTC equivalent, and `Bank`'s `astimezone(UTC)` raised `OverflowError`, a 500. The lesson is
general. A validator is a contract about *which exceptions* count as "invalid input": Pydantic
converts `ValueError` and `AssertionError` (and its own `PydanticCustomError`) into validation
errors, and treats anything else as a bug
([Pydantic: raising validation errors](https://docs.pydantic.dev/latest/concepts/validators/#raising-validation-errors)).
So `_to_utc` does the conversion that would overflow and translates the one exception that
means "your input is out of range". Converting at the edge also removes the question of which
zone the order check compares in. The domain needs no change: for a *Python* caller, an
unconvertible bound is a programming error, like a naive one (see Notes for later CRs).

**Why the aliases are only on the query model.** `from` is a keyword, so `StatementQuery.from`
can't exist and the field needs an alias. On a *request* model that costs nothing: FastAPI
builds it, and our code only reads `period.start`. On a *response* model it would cost a lot.
Pydantic uses `alias` as the `__init__` parameter name (PEP 681 `dataclass_transform`, which
is how mypy checks our `from_domain` calls), so `cls(from=...)` would be a syntax error. A
`serialization_alias` would avoid that, but FastAPI also validates the returned data against
the response model, and mixing serialization-only aliases with that validation is a known
trouble spot. Calling the response fields `start` / `end` sidesteps all of this and matches the
domain's names (Q4).

**Amounts: the same split as CR 09.** The schema decides the shape: a string of ASCII
digits, never a JSON number. `Money` and `Account` decide the rules: at most two decimals,
positive, at most the maximum, enough funds. So "at most 2 decimals" (the AC) is enforced by
the domain and answered as `invalid_amount` with the domain's message, the same error a Python
caller gets. Copying the rule into a regex would give two rules that can drift apart, and an
over-precise amount would get the vaguer `validation_error`.

**Responses drop personal data by default (Q5).** `Transaction.client_name` was snapshotted
for text statements (CR 03 / CR 08). The JSON consumer is either the account's owner, who knows
their own name, or an admin, who can `GET /clients/{id}`. Leaving it out of the schema means
CR 15 (anonymisation) has one less place to worry about. A response schema is an allow-list:
Pydantic drops anything not declared, so leaving a field out is a real guarantee, not a
convention.

**One fixture per setup (plan review 1, S1).** Revision 1 planned a new `funded_account`,
which would have been a twin of `test_bank.py`'s `opened_account`. Moving the existing fixtures
into `conftest.py` costs nothing in pytest, because fixtures are looked up by name, and it means
every test file uses the same words for the same setup.

**Admin endpoint with no admin check yet.** `GET /admin/balances` lists every client's name and
balance. Until CR 11 every endpoint is open, and the app only runs locally. The `/admin` prefix
and `tags=["admin"]` mark where CR 11's role dependency goes, for the whole router at once
(`APIRouter(dependencies=[...])`).

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| Return both entries (`TransferOut{transfer_id, outgoing, incoming}`) | Literal reading of "both transactions" | Shows the sender the receiver's balance (a leak once CR 11 allows transfers to others); needs `Bank.transfer` to return a pair, which CR 07 rejected | `TransactionOut` of `TRANSFER_OUT` (Q1) |
| Return only `{"transfer_id": ...}` | Minimal, no leak | The caller has to make another call to see its new balance; a different shape from deposits and withdrawals | Full `TRANSFER_OUT` |
| Accept the lock-registry growth | No `Bank` change | Anyone can grow server memory with random UUIDs, without limit | Existence check before locking (Q2) |
| Remove the lock after a failed lookup, or a `WeakValueDictionary` | Registry bounded without an extra read | Subtle: a waiting task may hold the lock being removed (CR 06 Q4 alternatives) | Existence check |
| One unit of work: check, take the lock, keep reading in it | One read instead of two | With a snapshot-isolation database the snapshot predates the lock wait, so reads inside the lock are stale (lost update) | Separate read-only unit before the lock (review N1) |
| Existence check in the route (`await bank.get_account(id)` first) | No `Bank` change | Two `Bank` calls in one route (breaks "thin routes"); Python callers of `Bank` still leak locks | In `Bank` |
| Statement bounds as dates (`?from=2026-01-01&to=2026-01-31`, `to` inclusive) | Friendlier for people | Needs a time zone for "a day" (the customer's? UTC?); differs from `Bank`'s half-open contract | Aware datetimes, half-open (Q3) |
| Catch `OverflowError` in `Bank._as_utc` and raise `ValueError` | Fixes Python callers too | At the `Bank` level a `ValueError` is still a programming error and a 500 through HTTP; the API must reject bad input itself | `UtcBound` in the schema (M1); the `Bank` side is a follow-up |
| `AwareDatetime` only, no UTC conversion (revision 1) | Simpler | Extreme aware bounds overflow in `Bank` and return 500 (plan review 1, M1) | `UtcBound` |
| Loose query parameters (`Query(alias="from")`) plus a check in the route | No query model | The `from > to` check would sit in the route body and need its own way to send a 422; unknown parameters ignored | `StatementQuery` model (aliases verified in plan review 1) |
| Response fields `from` / `to` via `serialization_alias` | Matches the query names | Aliases on a response model are awkward with FastAPI's response validation; a keyword can't be an `__init__` argument | `start` / `end` (Q4) |
| Totals as `{"USD": "250.00"}` | Smaller | The only money value that isn't a `MoneyOut` | `dict[Currency, MoneyOut]` (Q6) |
| Totals as a list of `MoneyOut` | No repeated currency key; ordered by definition | Not "keyed by currency" (CR 08 note); clients must search the list | `dict[Currency, MoneyOut]` |
| Include `client_name` / `performed_by` in `TransactionOut` | Everything the text statement shows | Personal data (CR 15) and admin user IDs (CR 11) in every response; easy to add later, breaking to remove | Leave them out (Q5) |
| A new `funded_account` fixture (revision 1) | No change to `test_bank.py` | A twin of `opened_account` under another name | Move `opened_account` / `other_account` to `conftest.py` (S1) |
| A `to_money()` method on `MoneyIn` / `TransferCreate` | No `Money.parse` call in routes | Schemas would call domain code that raises domain errors; CR 09's `open_account` parses in the route | `Money.parse` in the route, as in CR 09 |
| `TransferCreate` with a nested `money: MoneyIn` | Reuses `MoneyIn` | The CR asks for flat `amount` / `currency` | Flat fields |
| Map `""` to `None` for the title | Lenient | Silently changes input; the domain deliberately rejects a blank title (CR 07 Q6) | `422 invalid_transfer_title` (Q8) |

## Risks

- **Query-model behaviour after a FastAPI upgrade.** The alias, `extra="forbid"` and error-shape
  facts were verified in plan review 1 on FastAPI 0.168.0 / Pydantic 2.14.4. If an upgrade
  changes them, the statement tests fail; no fallback is planned.
- **The `loc` of a model-validator error** is `["query"]`, less specific than a field's. Tests
  pin the error `type` and message, not that `loc`.
- **`+` in query strings.** `from=2026-01-15T10:30:00+01:00` typed raw into a URL decodes the
  `+` as a space, and the value is no longer a valid datetime (a `validation_error`). This is
  standard URL behaviour. `api-errors.md` says to use `Z` or `%2B`, and the test sends the value
  through httpx `params=`, which encodes it.
- **Query-string details, all accepted** (review N3): Pydantic's lax datetime parsing also
  accepts a Unix timestamp (`?from=0` is 1970-01-01 UTC); a repeated parameter
  (`?from=a&from=b`) silently uses the last value, FastAPI's rule for scalar parameters; an
  empty `?from=` is a 422, not "no bound". `api-errors.md` mentions the last two; no test pins
  them.
- **The extra unit of work** adds a yield point (in `YieldingUnitOfWork`) *before* the lock.
  Plan review 1 ran the race and deadlock tests five times with the change, and they stayed
  green. Correctness doesn't depend on that yield, because the check only reads.
- **The gated test is tied to how many units of work each operation opens** (review N2). The
  iterator and its comment are updated now. If the count changes again, a factory that hands out
  the gate only for the *n*-th unit would keep the count in one place.
- **`/admin/balances` is open until CR 11.** It reveals every client's name and balance to
  anyone who can reach the server. Accepted: local use only, and CR 11 comes next.
- **The route-table test reads OpenAPI** (CR 09 deviation 1), so a route with
  `include_in_schema=False` would not be caught. No new route uses that setting.

### Notes for later CRs (not acted on here)

- **CR 11:** add the admin-role dependency to `routes/admin.py`'s `APIRouter(dependencies=...)`.
  Pass the logged-in user as `performed_by` instead of `SYSTEM_USER_ID` in the three money
  routes. Statement, deposit and withdrawal: owner or admin only, otherwise `404
  account_not_found`. Transfers: from own accounts only, to any open account. Decide what the
  receiver errors reveal (CR 07 note). The ownership check fits into the pre-lock lookup: an
  account's owner never changes, so checking it there is as safe as the existence check, and
  probing foreign IDs then creates no lock entries either. If `_require_accounts_exist` returns
  the accounts it loaded, CR 11 can do this without a second read.
- **CR 12:** require the `Idempotency-Key` header on the three money `POST`s; a missing header
  is already a `validation_error`. CR 06's open question (a per-key lock in the idempotency
  layer, or the key passed into `Bank`) stays open; Q2 doesn't affect it. The three money
  `POST`s return a plain `TransactionOut`, which is easy to store and replay.
- **CR 13:** `GET /admin/audit-log` goes in `routes/admin.py`. Its `limit` / `offset` can use
  the `StatementQuery` pattern: a query model with `extra="forbid"`, and any rule across fields
  in a `model_validator`.
- **CR 14:** closing endpoints; `account_closed` already maps to 409. `close_account` must take
  the account's lock; it can reuse `_require_accounts_exist`.
- **CR 15:** `TransactionOut` already leaves out `client_name`; the text `str(statement)` still
  prints it.
- **Follow-up, not a CR (review N7):** `Bank.statement` still raises `OverflowError` for a
  *Python* caller that passes an aware bound with no UTC equivalent, and its `Raises` docstring
  doesn't list it. Either document it, or catch it in `_as_utc` and raise `ValueError`, like
  the other bound errors. The HTTP path is safe after M1.

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`. It decides CR 07 Q3 (transfer returns the `TRANSFER_OUT`, Q1) and CR 06 Q4 / follow-up 4 (existence check before locking, Q2), and applies CR 08's statement-bound note (`AwareDatetime`, `from > to` → 422, Q3) and CR 09's notes for CR 10 (routes only, reuse `AmountIn` / `MoneyOut`, `validation_error` on every route with parameters or a body, update `api-errors.md`). FastAPI query-model behaviour checked against the [FastAPI docs](https://fastapi.tiangolo.com/tutorial/query-param-models/); the alias case left to step 5. Pydantic's `Z` suffix for UTC datetimes follows Pydantic's own serialization tests ([pydantic `tests/test_json.py`, 2.12.5](https://sources.debian.org/src/pydantic/2.12.5-2/tests/test_json.py)). CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | **M1:** statement bounds are `type UtcBound = Annotated[AwareDatetime, AfterValidator(_to_utc)]`; `_to_utc` converts to UTC and turns `OverflowError` into `ValueError`, so an aware bound with no UTC equivalent is `422 validation_error`, not a 500. Q3, Design, Reasoning, Alternatives, the `api-errors.md` row, new test `test_statement_with_bound_outside_the_utc_range_returns_422_validation_error`, and mutation G. **S1:** `funded_account` dropped; `opened_account` and `other_account` move from `test_bank.py` to `conftest.py` unchanged; `close_in_storage` also replaces `test_bank.py`'s two inline closes; citation corrected to guide 07 §4; step 1 starts with this refactor. **S2:** the step 5 "check first" paragraph, the fallback and the alias risk are replaced by the facts verified in the review; `?start=` added to the unknown-parameter test (and to mutation E), with Q11 explaining why. **Nice to know:** N1, why two units of work (Design, Reasoning, Alternatives, `architecture.md` row); N2, the gated-test coupling in Risks; N3, repeated and empty query parameters in Risks and `api-errors.md`; N4, `propertyNames` in OpenAPI; N5, `UtcBound` as an OpenAPI component; N6, CR 11 / CR 12 / CR 13 notes; N7, a follow-up for `Bank.statement`'s `OverflowError` with Python callers. Exact error `type`s (`timezone_aware`, `extra_forbidden`, `value_error`) now pinned in the test plan. Design otherwise unchanged. |
| 3 | [Plan review 2](reviews/plan-review-2.md) (approved with changes) | Orchestrator edit: **S1** the moved stored receiver fixture is renamed `opened_other_account` (in `conftest.py` and `test_bank.py`), so `other_account` keeps one meaning; wherever this plan says the moved `other_account`, read `opened_other_account`. No design change; no third review round (the reviewer said none is needed). |
