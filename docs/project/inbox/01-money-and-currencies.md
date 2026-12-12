# CR: Money and currencies

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** nothing (first CR).

## Summary

Introduce the money foundation: a `Currency` enum (USD, EUR, PLN), an immutable `Money` value
object, and the base of the custom exception hierarchy.

## Motivation

Every later feature handles amounts. Covers the "prevent invalid transactions" story and the
"raise clear errors" criterion in [requirements.md](../requirements.md), extended by the owner's
decision that accounts can be held in three currencies.

## Acceptance criteria

- [ ] `Currency` is a `StrEnum` with exactly `USD`, `EUR`, `PLN`.
- [ ] `Money` is immutable (frozen dataclass) with `amount: Decimal` and `currency: Currency`.
- [ ] `Money` can be added to and subtracted from `Money` of the same currency, and compared.
- [ ] Mixing currencies in arithmetic or comparison raises `CurrencyMismatchError`.
- [ ] Amounts with more than 2 decimal places are rejected with `InvalidAmountError` (never silently rounded).
- [ ] `float` amounts are rejected (only `Decimal`, or a string parsed into `Decimal`, are accepted).
- [ ] A helper validates "positive amount" for operations: zero or negative raises `InvalidAmountError`.
- [ ] `exceptions.py` defines `BankingError` (base), `InvalidAmountError`, `CurrencyMismatchError`;
      each error has a clear message.
- [ ] `Money` has `__repr__` (e.g. `Money(Decimal('10.50'), Currency.USD)`) and `__str__` (e.g. `10.50 USD`).

## Scope

- **In:** `src/banking/money.py`, `src/banking/exceptions.py`, their tests.
- **Out:** currency exchange, rates, other currencies.

## Learning goals

`decimal.Decimal` vs `float`, `StrEnum`, frozen/slotted dataclasses as value objects (Java
`record`), operator overloading (`__add__`, `__lt__`), exception hierarchies.

## Notes / constraints

- All three currencies use 2 decimal places.
- Keep the error class list small; later CRs add their own exceptions to `exceptions.py`.
