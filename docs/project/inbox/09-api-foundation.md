# CR: API foundation, errors and client endpoints

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 05 Bank service for clients and accounts.

## Summary

Create the FastAPI application with central RFC 9457 error handling and the client and account
management endpoints.

## Motivation

The owner's decision to expose the bank over HTTP, with clear, documented errors.

## Acceptance criteria

- [ ] `create_app()` builds the app; `Bank` is created in `lifespan` and injected with `Depends(get_bank)`.
- [ ] All routes live under `/api/v1`.
- [ ] Every error response is `application/problem+json` (RFC 9457) with `type`, `title`, `status`,
      `detail` and our stable `code`, including FastAPI's own errors: unknown route →
      `route_not_found`, wrong method, request validation (422).
- [ ] Domain errors map centrally in `api/errors.py`: not found → 404, state conflicts → 409,
      invalid input → 422 (see the table in [architecture.md](../architecture.md)).
- [ ] A doc page, `docs/project/api-errors.md`, explains in plain language each HTTP status (its
      standard meaning) next to each of our `code`s (what it means here, with an example); the
      problem `type` links to it, and the codes also appear in the OpenAPI responses shown at `/docs`.
- [ ] Money amounts are serialised as JSON **strings** (`"100.50"`), never numbers.
- [ ] Endpoints: `POST /clients`, `GET /clients`, `GET /clients/{id}`, `PATCH /clients/{id}` (rename),
      `POST /clients/{id}/accounts` (open, with currency and initial balance), `GET /accounts/{id}`.
- [ ] Endpoint tests with `httpx.AsyncClient` + `ASGITransport`.

## Scope

- **In:** `src/banking/api/` (main, dependencies, errors, client/account routes and schemas), the doc page, tests.
- **Out:** auth (CR 11): until then these endpoints are open.

## Learning goals

FastAPI app factory, lifespan, `Depends`, Pydantic v2 schemas separate from domain classes,
exception handlers, RFC 9457.
