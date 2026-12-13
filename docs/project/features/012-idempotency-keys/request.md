# CR: Idempotency keys

> Drafted with Claude from the 2026-12-12 design session; decisions are the owner's.
> **Depends on:** CR 10 and CR 11 (keys are scoped per user).

## Summary

Make money-moving requests safe to retry: the same `Idempotency-Key` never moves money twice.

## Motivation

A client whose request timed out may retry it; without this, a withdrawal or transfer could
happen twice.

## Acceptance criteria

- [ ] `Idempotency-Key` header is **required** on deposit, withdrawal and transfer; missing → 422 problem response.
- [ ] Keys are scoped per user and remembered for 24 hours.
- [ ] A retry with the same key and the same request body returns the original response (status
      and body) without performing the operation again.
- [ ] The same key with a different body → 422 `idempotency_key_reused`.
- [ ] Two concurrent requests with the same key perform the operation at most once.
- [ ] In-memory idempotency store behind an async Protocol.

## Scope

- **In:** idempotency store, dependency/middleware for the three endpoints, tests, doc updates.
- **Out:** idempotency on other endpoints, persistent store (CR 16).

## Learning goals

Idempotency in distributed systems (interview classic), request hashing, expiry with an injectable clock.
