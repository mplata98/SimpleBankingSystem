# Plan review

> Reviewer: python-reviewer (plan mode), round 2.
> Reviewed: [plan.md](../plan.md) (revision 2) against [plan-review-1.md](plan-review-1.md),
> [request.md](../request.md), `CLAUDE.md`, guide pages 06 to 09 and the current
> `src/banking/exceptions.py` / `money.py`.

## Summary

Every round 1 item was addressed correctly, and the revision history lists each one. Nothing new
rises above Nice to know.

### Round 1 items

| Item | Status | Where in revision 2 |
| --- | --- | --- |
| S1 neutral `InsufficientFundsError` message | Fixed | Q13, Design `exceptions.py`, step 2 and step 6 `match=`, Reasoning "Error messages" |
| S2 `tzinfo is UTC` instead of a zero-offset check | Fixed | Q9, `Transaction` docstring and `__post_init__`, step 3 (`+01:00` and zero-offset `GMT` rejected; `timezone(timedelta(0))` and `fromisoformat` accepted), Reasoning, Alternatives, Risks |
| S3 correct reason for the `Account` currency guard | Fixed | Behaviour `__init__` guards, Reasoning "Runtime type guards", Alternatives row |
| S4 dedicated test for `open()`'s client guard | Fixed | Step 8 (`test_open_with_non_client_raises_type_error`, plus the plain-string currency case), Test plan rows for opening and Q2 |
| S5 guide 04, `InvalidAmountError` docstring, architecture exception tree | Fixed | Changes by file (04 row, `exceptions.py` row, `architecture.md` row), step 1, step 10 |
| N1 `copy_negate()` in `signed_amount` | Adopted | Design bullet, Reasoning, Alternatives |
| N4 keyword-only `balance` / `requested` | Adopted | Design `exceptions.py`, Behaviour `withdraw`, step 2 |

### New claims checked (project `.venv`)

- `datetime.fromisoformat("...Z").tzinfo is UTC`: True.
- `copy.deepcopy` and `pickle` round-trip of a `UTC` datetime keep `tzinfo is UTC`: True, True.
- `.astimezone(UTC)` on a zero-offset `GMT` datetime gives `tzinfo is UTC`: True (so the Risks
  advice for CR 16 works).
- `timezone(timedelta(0), "UTC") is UTC`: False. Not used by the plan; noted only because it shows
  the singleton rule depends on the *name* being absent, which the Reasoning already says.
- `InvalidAmountError(str(initial_balance), "opening balance must not be negative")` fits the
  existing `__init__(amount: Decimal | str, reason: str)` and matches `require_positive`'s style.

---

## Must fix

None.

## Should fix

None.

---

## Nice to know

### N1. `withdraw`'s "Raises: as deposit(), plus" inherits a clause that cannot happen

- **Where:** Design, `Account.withdraw` docstring.
- `deposit` documents `InvalidAmountError` for "the new balance would exceed MAX_AMOUNT". A
  withdrawal only lowers the balance, so that clause never applies to `withdraw`. "As deposit()"
  is a fine shorthand in a plan, but in the real docstring (which guide 06 §13 will quote), list
  `withdraw`'s own `Raises` in full:

  ```python
  Raises:
      TypeError: If money is not Money or client is not a Client.
      ValueError: If client does not own this account, or the clock does not return a UTC datetime.
      AccountClosedError: If the account is closed.
      CurrencyMismatchError: If money is in another currency.
      InvalidAmountError: If money is zero or negative.
      InsufficientFundsError: If money is larger than the balance. The balance is unchanged.
  ```

- **Why:** a docstring is read on its own (`help(Account.withdraw)`, IDE hover); "see the other
  method" makes the reader do the diff, and here the diff matters.

### N2. `open()`'s `Raises` omits the clock `ValueError`

- **Where:** Design, `Account.open` docstring.
- `open` calls `deposit` when `initial_balance > 0`, so a bad clock raises `ValueError` from
  `Transaction.__post_init__`. Add `ValueError: If the clock does not return a UTC datetime.` for
  consistency with `deposit`. No new test needed (the deposit test covers the path).

---

## Verdict

**approved**
