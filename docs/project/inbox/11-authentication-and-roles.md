# CR: Authentication and roles

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 10 (all endpoints exist to protect).

## Summary

Add users who log in with OAuth2 password flow and get a JWT, with `ADMIN` and `CUSTOMER` roles
that control what each user can do.

## Motivation

"Clients can securely manage their balances" in [requirements.md](../requirements.md); the owner
wants a proper business-style security setup.

## Acceptance criteria

- [ ] `User` with ID, username, Argon2 password hash (pwdlib), role (`ADMIN`, `CUSTOMER`),
      `is_active`, and for customers a link to their `Client`. Plain passwords are never stored or logged.
- [ ] `UserRepository` (async Protocol + in-memory).
- [ ] `POST /api/v1/auth/token` (OAuth2 password form) returns a short-lived JWT (about 30 min,
      signed with PyJWT); wrong credentials or an inactive user → 401.
- [ ] `GET /me` and `GET /me/accounts` for the logged-in user.
- [ ] Creating a client (`POST /clients`) also creates its customer login (username + initial password).
- [ ] Admin-only: client create/list/get/rename, open account, `/admin/*`. A customer calling them → 403.
- [ ] Customers may deposit, withdraw, transfer *from* and read statements of **their own accounts only**;
      another customer's account → 404 `account_not_found`, identical to a non-existent account.
- [ ] Customers may transfer *to* any open account.
- [ ] `performed_by` on every transaction is the user from the token.
- [ ] The first admin is created at startup from environment variables; the JWT secret comes from
      the environment too (never committed).
- [ ] Missing/invalid/expired token → 401 problem response.

## Scope

- **In:** users, auth routes, security dependencies, role/ownership checks, tests, doc updates.
- **Out:** refresh tokens, token revocation, password reset, external identity providers.

## Learning goals

OAuth2 password flow, JWT, password hashing (Argon2), FastAPI security dependencies, settings from
environment variables, authorization vs authentication.
