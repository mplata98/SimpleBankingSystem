# CR: Client

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 01 Money and currencies (`BankingError`).

## Summary

Add the `Client` domain class: a bank customer with a unique ID, a name that an admin can
change, and a status.

## Motivation

"Adding new clients with a unique ID, name…" and "Unique IDs must be assigned to each client" in
[requirements.md](../requirements.md). Money is held in accounts (CR 03), not on the client.

## Acceptance criteria

- [ ] A new `Client` gets a `uuid4` ID automatically; two clients never share an ID.
- [ ] The name is stripped of surrounding whitespace; an empty name or one longer than 100
      characters raises `InvalidClientNameError`.
- [ ] Duplicate names are allowed (the ID identifies the client).
- [ ] `rename(new_name)` applies the same validation and changes the name.
- [ ] Status is an enum `ClientStatus` (`ACTIVE`, `CLOSED`); new clients are `ACTIVE`. (The close
      and anonymise actions come in CR 14 and 15.)
- [ ] `__repr__` and `__str__` are defined.

## Scope

- **In:** `src/banking/client.py`, `InvalidClientNameError` in `exceptions.py`, tests.
- **Out:** accounts, login/users, storage, closing.

## Learning goals

Classes vs dataclasses, `uuid`, avoiding class-level counters (hidden global state), validation in
`__init__`, when *not* to use a property.

## Notes / constraints

No class-level ID counter. Synchronous domain code only.
