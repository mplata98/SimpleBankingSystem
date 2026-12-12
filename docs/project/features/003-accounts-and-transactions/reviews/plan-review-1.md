# Plan review

> Reviewer: python-reviewer (plan mode), round 1.
> Reviewed: [request.md](../request.md), [plan.md](../plan.md) (revision 1), against `CLAUDE.md`,
> `docs/project/architecture.md`, guide pages 06 to 09, the current code in `src/banking/` (CR 01
> and CR 02), and the later CR requests that build on this one (04, 05, 06, 07, 14; also 10 and 16
> where relevant).

## Summary

A strong plan. Every acceptance criterion is mapped to named tests, the layering is respected
(sync domain only, no service/API changes), and the key decisions (clock passed per operation,
owning `Client` passed for the name snapshot, `open()` returning `(account, opening | None)`,
"build first, assign last", `signed_amount`, the `Money` upper bound) are well argued and
checked against the later CRs. The API fits CR 05 (`open_account` stores what `open` returns),
CR 06 (`Bank.withdraw` loads account + client and calls `account.withdraw`), CR 07 (`_record`
seam with `transfer_id` / `title`, one clock for both legs) and CR 14 (`CLOSING_PAYOUT` as a
debit, `status` turning into a property later) without rework.

There are no Must-fix items. Five Should-fix items: one message that will be wrong as soon as
CR 07 reuses the error, one validation claim that is inaccurate in a season-dependent way, one
piece of reasoning that is factually wrong, one missing guard test, and a missed guide page.

Baseline on this branch before any change: `pytest --cov=banking` 108 passed, 100% coverage;
`ruff check .` clean; `mypy` clean.

### Claims verified with a throwaway prototype

I built the planned `Transaction` and `Account` outside the repo (scratchpad, project `.venv`,
Python 3.14, mypy 2.4 with `--python-version 3.12 --strict`):

| Claim in the plan | Result |
| --- | --- |
| `@dataclass(frozen=True, slots=True, kw_only=True)` with `field(default_factory=uuid4)`, a `@property` and `@override __str__` works | Yes. Generated `repr` and `hash` work; `str` gives exactly `2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith)`. |
| `tx.amount = ...  # type: ignore[misc]` and `account.balance = ...  # type: ignore[misc]` | Correct codes; both are `[misc]` under strict mode, no unused-ignore error. |
| `Account(value, Currency.USD)  # type: ignore[arg-type]` with `value: object` | Correct code. |
| `Final` attributes on a slotted class reject reassignment in mypy | Yes: `Cannot assign to final attribute "id"  [misc]`. |
| Parametrizing over `Callable[..., Transaction]` with `Account.deposit` needs no ignore | Correct. |
| `sum((t.signed_amount for t in txs), start=Money(...))` type-checks | Yes, revealed type `Money`. |
| `type Clock = Callable[[], datetime]` with default `utc_now` and `clock=lambda: FIXED_TIME` | Type-checks. |
| Frozen assignment raises; assigning `balance` raises; `__slots__` blocks a `transactions` attribute | `FrozenInstanceError` (a subclass of `AttributeError`); `AttributeError: property 'balance' of 'Account' object has no setter`; `AttributeError ... no __dict__`. |
| CR 04 can copy accounts | `copy.copy` / `copy.deepcopy` of a slotted `Account` and `deepcopy`/`pickle` of a frozen slotted `Transaction` all work. |
| A bad clock leaves the balance unchanged | Yes (the `Transaction` is built before `_balance` is assigned). |
| `Decimal("1E+30") + Decimal("0.01")` silently loses the cent | Confirmed. |
| `copy_abs()` on `Decimal("1E+1000000")` compares fine against `MAX_AMOUNT` | Yes. |
| `type(...)` inside methods still means the builtin despite a field named `type` | Yes. |
| **`Account(cid, "USD")` fails with "Currency mismatch: cannot combine USD with USD"** | **No**, see S3. |
| **`utcoffset() != timedelta(0)` rejects "non-UTC zones"** | **Only some of them**, see S2. |

---

## Must fix

None.

---

## Should fix

### S1. `InsufficientFundsError` message says "withdraw", but CR 07 transfers raise it too

- **Where:** plan, Design, `exceptions.py` block; Q13; step 6 (`match=` text).
- **What is wrong:** the message is fixed in the exception's `__init__`:
  `"Insufficient funds: cannot withdraw {requested}, balance is {balance}"`. The class docstring
  itself says "(later: transfer)", and CR 07 requires a transfer with insufficient funds to raise
  `InsufficientFundsError`. From CR 10 on, `detail` of the 409 `insufficient_funds` problem
  response shows this text, so a customer making a transfer would read "cannot withdraw". Fixing
  it in CR 07 would mean changing the message (and this CR's tests) again, which is exactly the
  rework the plan should avoid.
- **Standard:** 06 §7 (clear, accurate messages); CLAUDE.md "invalid operations raise custom
  exceptions with clear messages".
- **Fix:** use a wording that is true for every debit:

  ```python
  super().__init__(f"Insufficient funds: requested {requested}, balance is {balance}")
  ```

  and update Q13 and the step 6 `match=` to
  `re.escape("Insufficient funds: requested 100.01 USD, balance is 100.00 USD")`.
- **Why:** an exception type is shared by every operation that raises it, so its message must not
  name one operation. The caller already knows which operation it called.

### S2. The timestamp check accepts some non-UTC zones, and which ones depends on the season

- **Where:** plan Q9, Design (`Transaction` docstring "naive, or another offset"), Reasoning
  "Transaction validates only its timestamp" ("catches both a naive datetime ... and a non-UTC
  zone"), step 3 tests.
- **What is wrong:** `utcoffset() != timedelta(0)` checks the *offset*, not the *zone*. Verified:
  `datetime(2026, 1, 15, tzinfo=ZoneInfo("Europe/London"))` is **accepted** (offset 0 in winter),
  the same zone in July is **rejected** (offset +1). A misconfigured clock such as
  `lambda: datetime.now(ZoneInfo("Europe/London"))` would pass every test written in winter and
  start raising `ValueError` on the last Sunday of March. `__str__` also prints the literal text
  `UTC` for such a timestamp.
- **Standard:** 06 §10 (timezone-aware datetimes); the CR says "timezone-aware UTC".
- **Fix (recommended):** check the zone object, which is what the CR asks for:

  ```python
  def __post_init__(self) -> None:
      # `is UTC`, not "offset is zero": Europe/London has offset 0 only in winter.
      if self.timestamp.tzinfo is not UTC:
          raise ValueError(f"Transaction timestamp must be timezone-aware UTC, got {self.timestamp!r}")
  ```

  Verified: `datetime.now(UTC)`, `timezone(timedelta(0))` and `datetime.fromisoformat(...)` with
  `+00:00` or `Z` (what CR 16 will read back from SQLite) all return the `datetime.UTC`
  singleton, so they pass; `ZoneInfo("UTC")` and `timezone(timedelta(0), "GMT")` are rejected.
  Add a zero-offset non-UTC case to the step 3 test, e.g. parametrize
  `test_transaction_non_utc_timestamp_raises_value_error` over `timezone(timedelta(hours=1))` and
  `timezone(timedelta(0), "GMT")` (no tzdata needed, so it is portable).
  **Alternative:** keep the offset check, but then correct the wording in Q9, the docstring and
  the Reasoning to "the UTC offset must be zero", and say why that is acceptable.
- **Why:** a validation rule whose result depends on the date the code runs is the kind of bug
  tests with a fixed clock cannot catch. Checking identity against `UTC` makes the rule
  independent of the calendar.

### S3. The reasoning for the `Account` currency guard is factually wrong

- **Where:** plan, Behaviour, `__init__` guards ("Without the currency guard, `Account(cid, "USD")`
  would later fail with the baffling `Currency mismatch: cannot combine USD with USD`"), and
  Reasoning "Runtime type guards at the entry points" (same claim).
- **What is wrong:** `__init__` builds `Money(Decimal("0"), currency)`, and `Money.__post_init__`
  already guards the currency. Verified: without any guard in `Account`,
  `Account(cid, "USD")` raises `TypeError: Money currency must be a Currency, not str` at
  construction. The "USD with USD" trap is real for code that compares with `is`, but this code
  never gets that far.
- **Standard:** CLAUDE.md "briefly explain why"; this plan's reasoning is copied into
  `architecture.md` and the guide, so it must be correct.
- **Fix:** keep the guard (its message names `Account`, which is clearer than an error about
  `Money`, and it runs before any attribute is set), but replace the reason with:
  "`Money` would reject a plain `"USD"` too, but its message talks about `Money`, which the
  caller never mentioned; the guard names the real culprit." Or drop the guard and let `Money`
  raise; both are fine, only the claim must change.
- **Why:** this is a study project. A wrong "why" teaches a wrong lesson, which is worse than a
  missing one.

### S4. `open()`'s client guard has no test of its own

- **Where:** plan, step 8 and the Test plan row for opening.
- **What is wrong:** `open` deliberately calls `_require_client(client)` first ("a clear
  `TypeError` instead of an `AttributeError` on `client.id`"), and its docstring promises
  `TypeError: If client, currency or initial_balance has the wrong type`. Only the
  `initial_balance` case is tested (`test_open_with_non_money_initial_balance_raises_type_error`).
  Coverage will not notice, because `_require_client` is also hit by the deposit/withdraw tests,
  but if someone moves the call below `cls(client.id, ...)`, the promised behaviour breaks with
  no failing test.
- **Standard:** 07 §8 (test the behaviour you promise); CLAUDE.md "every acceptance criterion
  needs a test"; the plan's own rule "each public entry point that takes such input checks it".
- **Fix:** add to step 8:

  ```python
  @pytest.mark.parametrize("value", [None, "Ann Smith", uuid4()], ids=["none", "str", "uuid"])
  def test_open_with_non_client_raises_type_error(value: object) -> None:
      with pytest.raises(TypeError, match=re.escape("client must be a Client")):
          Account.open(value, Currency.USD, ZERO_USD, performed_by=SYSTEM_USER_ID)  # type: ignore[arg-type]  # runtime guard
  ```

  and optionally `test_open_with_plain_string_currency_raises_type_error` (the `"USD"` case
  through `open`).
- **Why:** a test pins down *where* a guard runs, not just that the line executes. Coverage
  measures lines, not promises.

### S5. The guide sweep misses one page, and two descriptions of `InvalidAmountError` go stale

- **Where:** plan, Changes by file, and step 10.
- **What is wrong:**
  1. `docs/python-guide/04-dev-tools.md` line 44 still shows `client.deposit("100")` with the
     mypy message `expected "Decimal"`. After this CR there is no `Client.deposit`, and
     `Account.deposit` takes `Money`. A repo-wide search finds no other stale page outside the
     four the plan lists.
  2. The `MAX_AMOUNT` bound adds a new reason for `InvalidAmountError`, but the class docstring
     in `exceptions.py` ("unparseable, not finite, >2 decimals, or not positive") and the
     exception tree in `architecture.md` (`# zero/negative, >2 decimals, negative opening balance`)
     are not in the plan's change list.
- **Standard:** CLAUDE.md Documentation rules ("When you add a tool, convention or design
  decision, update the matching page"); the plan's own goal "every snippet consistent with the
  real signatures".
- **Fix:** add rows to Changes by file:
  - `docs/python-guide/04-dev-tools.md`: the mypy example becomes
    `def deposit(self, money: Money, ...) -> Transaction: ...` and
    `account.deposit("100", ...)  # mypy: Argument 1 ... has incompatible type "str"; expected "Money"`.
  - `src/banking/exceptions.py`: `InvalidAmountError` docstring adds "or above the maximum".
  - `docs/project/architecture.md`: the `InvalidAmountError` comment in the exception tree adds
    "above the maximum". Also replace "withdrawal/transfer larger than balance" wording only if
    S1's message changes (it is already neutral).
- **Why:** the guide teaches with this repo's code; a single stale snippet makes a learner doubt
  all the others.

---

## Nice to know

### N1. `signed_amount`: use `copy_negate()`, for the same reason the plan uses `copy_abs()`

- **Where:** Design, `signed_amount` bullet: `Money(-self.amount.amount, ...)`.
- Unary minus on a `Decimal` is an arithmetic operation and rounds to the context precision
  (28 digits); `copy_negate()` only flips the sign and is always exact. Verified:
  `-Decimal("1234567890123456789012345678901.5")` gives `-1.234567890123456789012345679E+30`.
  With `MAX_AMOUNT` in place it can never round, so this is not a bug, but the plan explains
  `copy_abs()` vs `abs()` two sections earlier, and the same reasoning reads better applied
  consistently:

  ```python
  return Money(self.amount.amount.copy_negate(), self.amount.currency)
  ```

### N2. For CR 07: a transfer's two legs are two separate mutations

`account.withdraw`-style debit on the sender succeeds and mutates it *before* the receiver leg
runs. If the receiver leg then fails (closed receiver, or a balance pushed over `MAX_AMOUNT`),
the in-memory sender has already changed. This is fine **only** if CR 04's repositories hand out
copies (the UoW discards them on error), or if CR 07 validates both legs before mutating either.
The plan's "build first, assign last" is per account; worth writing into the Risks list as a
pointer for CR 04/07, next to the existing "one timestamp for both legs" note. CR 07 also needs
both clients loaded (the `TRANSFER_IN` row snapshots the *receiver's* client name, and the
ownership check needs the receiver's `Client`).

### N3. For CR 16: there is no way yet to rebuild an `Account` from stored data

`Account.__init__` always mints a new `uuid4()` and a zero balance, and `id` is `Final`. CR 04
can copy objects (`copy.copy` works on the slotted class, verified), but CR 16 will have to
rebuild an account with a stored `id`, balance and status. Q1 already cites "SQLite rebuilds them"
as an argument, so it is worth one sentence in Risks: "CR 16 needs a rehydration path (for
example a private `_restore` classmethod, or `id` as an optional keyword parameter), the same
open question as for `Client`; not added now (YAGNI)". Do not add it in this CR: a public way to
set a balance would bypass the invariant.

### N4. `InsufficientFundsError(balance, requested)`: two arguments of the same type

Both are `Money`, so swapping them at a call site type-checks and silently produces a wrong
message. The plan rejects positional fields on `Transaction` for exactly this reason. Making them
keyword-only costs nothing:

```python
def __init__(self, *, balance: "Money", requested: "Money") -> None: ...
raise InsufficientFundsError(balance=self._balance, requested=money)
```

The order in the message (requested first) then no longer has to match the parameter order.

### N5. Who is `performed_by` in CR 05's `open_account`?

CR 05's signature is `open_account(client_id, currency, initial_balance)`, with no
`performed_by`, while `Account.open` requires it. That is fine: `Bank` passes `SYSTEM_USER_ID`
until CR 11 supplies the admin's ID. Worth a line in Risks so CR 05's plan does not rediscover
it.

### N6. `Account.open` also shadows a builtin (like `id` and `type`)

Inside the `Account` class body, after `def open`, the name `open` means the method. Method bodies
don't see class-body names, so `open("file")` inside a method still means the builtin. It is
harmless and idiomatic (`dict.fromkeys`, `datetime.now` are the same pattern); the Risks bullet on
`id` / `type` could just add `open`.

### N7. Learning point: why the `# type: ignore[...]` codes are `[misc]`, not `[attr-defined]`

mypy reports "Property "balance" defined in "Account" is read-only" and "Cannot assign to field
"amount"" (frozen dataclass) under the generic `[misc]` code, because neither has a dedicated
error code. Because `warn_unused_ignores` is on in strict mode, a wrong code makes mypy fail, so
the ignores in the tests double as assertions that the static protection exists. Verified with
the prototype; the plan's codes are right.

### N8. Scope

The `Money` bound (Q8) and the guide rewrites go beyond the CR's "In" list
(`account.py`, `transaction.py`, exceptions, tests). Both are explicit, justified, and recorded
as CR 01/02 follow-ups, so this is fine. Keeping step 10 (docs) last means the code review can
check code and docs separately. The commit type stays `feat` (new behaviour), with the bound
mentioned in the body.

---

## Checklist

| Check | Result |
| --- | --- |
| Every acceptance criterion addressed and mapped to a test | Yes (Test plan table covers all ten criteria plus the invariant and Q2/Q8/Q12). |
| Over-2-decimal amounts | Covered by CR 01's `Money` tests; such `Money` cannot reach `deposit`. Correct mapping. |
| Layering (sync domain, async repo/`Bank`, thin API) | Respected; no async, no FastAPI/Pydantic imports in the domain. |
| Architecture change explicit and justified | None; open details recorded in `architecture.md`. |
| No getters/setters, `Decimal` money, custom exceptions, no one-impl interfaces | Yes (`@property` balance, `Money`, `Callable` clock instead of a `Clock` protocol). |
| Locks where state is shared | Not applicable to the sync domain; CR 06 owns them. |
| Steps small, ordered, test-first | Yes, ten steps, each naming its tests first. |
| Exports in `__init__.py`, package test | Yes (Q12). |
| Error mapping in the API | Not applicable (CR 09/10); codes `insufficient_funds` / `account_closed` already in `architecture.md`. |
| Fits later CRs 04, 05, 06, 07, 14 | Yes; see N2, N3, N5 for things those plans must handle. |
| Secrets or private information in the plan | None found (placeholder name "Ann Smith", nil UUID, no paths or emails). |

## Verdict

**approved with changes**: address S1 to S5 (all small plan edits; S2 changes one line of the
design and one test). The Nice-to-know items are optional; N1 and N4 are one-line improvements
worth taking.
