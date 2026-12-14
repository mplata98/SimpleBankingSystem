# API errors

Every error the HTTP API returns has the same shape, whatever caused it: one of our business
rules, a request FastAPI could not accept, a URL that doesn't exist, or a bug. This page explains
that shape, then each HTTP status in plain language, and under it each of our error `code`s.

The mapping lives in one module, [`src/banking/api/errors.py`](../../src/banking/api/errors.py);
the codes are the `ErrorCode` enum in
[`src/banking/api/schemas/problems.py`](../../src/banking/api/schemas/problems.py). The
interactive docs at `/docs` list the codes each endpoint can return.

## What an error response looks like

Errors follow [RFC 9457 "Problem Details for HTTP APIs"](https://www.rfc-editor.org/rfc/rfc9457).
The response has the media type `application/problem+json` and a JSON body like this:

```json
{
  "type": "/problems/client_not_found",
  "title": "Client not found",
  "status": 404,
  "detail": "Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 not found",
  "code": "client_not_found"
}
```

| Field | Meaning |
| --- | --- |
| `type` | Identifies the kind of problem: `/problems/<code>` (see below). |
| `title` | A short, fixed summary of the kind of problem, for people. |
| `status` | The HTTP status code, repeated in the body. |
| `detail` | What went wrong in this request, for people. It holds IDs and amounts, never names or transfer titles. |
| `code` | **Our stable, machine-readable reason.** Programs should branch on `code`, not on `title` or `detail`, whose wording may change. |
| `errors` | Only for `validation_error`: one entry per problem in the request (see [`validation_error`](#validation_error)). |

**About `type`.** It is a relative URI reference, `/problems/<code>`, for example
`/problems/account_not_found`. RFC 9457 allows that: a problem type has to *identify* the kind of
problem, not be a page you can open. It is an identifier, not a link to fetch: requesting
`/problems/account_not_found` from the API gives a `404 route_not_found`. The explanation of each
type is on this page, under a heading that is the code itself (the `### code` headings below).

**Why a `code` as well as the status?** One status covers many reasons. A 404 can mean "you typed
the URL wrong" (`route_not_found`) or "that account doesn't exist" (`account_not_found`); the
`code` tells them apart.

## In which order a request is checked

When a request has more than one problem, the first check that fails decides the answer:

1. A body that isn't valid JSON: `422 validation_error`, even without a token.
2. The bearer token (`401 not_authenticated`), then the role (`403 forbidden`).
3. Path, query, header and body validation, all reported together in one
   `422 validation_error` (so a missing `Idempotency-Key` and a bad body are listed side by side).
4. The amount text (`422 invalid_amount`).
5. The business rules, in the order each endpoint documents (for example "unknown account" before
   "wrong currency"). For the three money endpoints, the idempotency checks run after "unknown
   account": first [`idempotency_key_in_use`](#idempotency_key_in_use) (another request with the
   key is still running), then, once the account is locked, a replay of the original response or
   [`idempotency_key_reused`](#idempotency_key_reused), and only then the money rules.

So an anonymous `POST /api/v1/clients` with an invalid body is a 401, and a customer's is a 403:
the schema of an admin endpoint is not reported to people who may not call it.

## 401 Unauthorized

**Standard meaning:** the request needs to say who is calling, and it didn't, or the server
couldn't believe it. Despite the standard name, this is about *authentication* (who you are),
not permission (that is 403).

### `not_authenticated`

Who you are could not be established. Every endpoint except the login needs
`Authorization: Bearer <token>`, with a token from `POST /api/v1/auth/token`. The response
carries the header `WWW-Authenticate: Bearer`. The `detail` says which case it was:

| `detail` | When |
| --- | --- |
| `Not authenticated` | No `Authorization: Bearer` header. |
| `Could not validate credentials` | A malformed token, a wrong signature, a missing claim, or a user that doesn't exist or is no longer active (for example the login of a closed client, from the very next request). |
| `Token has expired` | The token is older than its lifetime (30 minutes by default). Log in again. |
| `Incorrect username or password` | A failed login: an unknown username, a wrong password or an inactive user (such as a closed client's login) all give this same answer, so the API never reveals which usernames exist, or which clients are closed. |

The detail is always one of these four texts, never an internal ID: should a lookup of an unknown
user ever escape the login and token checks, its answer is `Could not validate credentials` too.

- **Returned by:** every endpoint except `POST /api/v1/auth/token` (missing or bad token), and
  `POST /api/v1/auth/token` itself (wrong credentials).
- **Example `detail`:** `Could not validate credentials`

## 403 Forbidden

**Standard meaning:** the server knows who you are, but you may not do this.

### `forbidden`

The endpoint is for admins, and you are logged in as a customer. Customers may use `/me`,
`/accounts/...` (their own accounts, except closing one) and `/transfers` (from their own
accounts).

- **Returned by:** `POST /api/v1/clients`, `GET /api/v1/clients`,
  `GET /api/v1/clients/{client_id}`, `PATCH /api/v1/clients/{client_id}`,
  `POST /api/v1/clients/{client_id}/accounts`, `POST /api/v1/clients/{client_id}/close`,
  `POST /api/v1/accounts/{account_id}/close`, `GET /api/v1/admin/balances`,
  `GET /api/v1/admin/audit-log`.
- **Example `detail`:** `This action requires the ADMIN role`

## 404 Not Found

**Standard meaning:** the server has nothing at the address you asked for, or the thing the
address points to doesn't exist.

### `route_not_found`

No endpoint matches the URL. Usually a typo, a missing `/api/v1` prefix, or a resource name
that doesn't exist. Every API URL starts with `/api/v1`; the docs are at `/docs`.

- **Returned by:** any URL that matches no route.
- **Example `detail`:** `No route matches /api/v1/client`

### `client_not_found`

The URL is right, but no client has that ID.

- **Returned by:** `GET /api/v1/clients/{client_id}`, `PATCH /api/v1/clients/{client_id}`,
  `POST /api/v1/clients/{client_id}/accounts`, `POST /api/v1/clients/{client_id}/close`.
- **Example `detail`:** `Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 not found`

### `account_not_found`

The URL is right, but no account has that ID, or (for a customer) the account belongs to
another client. Both get exactly the same answer, so the API never reveals which IDs exist. An
admin may use any account.

- **Returned by:** `GET /api/v1/accounts/{account_id}`,
  `POST /api/v1/accounts/{account_id}/deposits`, `POST /api/v1/accounts/{account_id}/withdrawals`,
  `GET /api/v1/accounts/{account_id}/statement`, `POST /api/v1/accounts/{account_id}/close`,
  `POST /api/v1/transfers` (the sender or the receiver; the sender is checked first).
- **Example `detail`:** `Account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f not found`

### `transaction_not_found`

No ledger entry has that ID. **Not returned by any endpoint today.** The code exists because
every domain error has one: the ledger's lookup by ID (used to replay an idempotent request)
raises it for an unknown ID. A replay can't reach it, because a remembered request and its
transaction are stored together, and the ledger never deletes anything.

- **Returned by:** no endpoint today.
- **Example `detail`:** `Transaction 5d0c7a3e-2b1f-4e8d-9a6c-3f7b2e1d4c5a not found`

## 405 Method Not Allowed

**Standard meaning:** the URL exists, but not with this HTTP method (for example `DELETE` where
only `GET` and `POST` are supported).

### `method_not_allowed`

The path matches an endpoint, but the method doesn't. The response has an `Allow` header naming
a method that works. When two endpoints share a path (`GET` and `POST /api/v1/clients`), it names
only one of them, so check `/docs` for the full list.

- **Returned by:** any existing path called with a method it doesn't support.
- **Example `detail`:** `Method DELETE is not allowed for /api/v1/clients`

## 409 Conflict

**Standard meaning:** the request is well-formed, but it conflicts with the current state of the
resource. The same request could succeed later, once the state has changed.

### `insufficient_funds`

A withdrawal or transfer asks for more money than the account holds. The balance may reach
exactly zero, never below.

- **Returned by:** `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers`.
- **Example `detail`:** `Insufficient funds: requested 150.00 USD, balance is 100.00 USD`

### `account_closed`

The operation needs an open account, and this one is closed. Closing an account that is
already closed gets this code too: "already closed" is the same state. A closed account stays
readable (the account, its statement, the balances report), but no money moves on it any more.

A retry with the same `Idempotency-Key` of a deposit, withdrawal or transfer that succeeded
*before* the account was closed still returns the original response, because that request did
succeed; any new request gets this code.

- **Returned by:** `POST /api/v1/accounts/{account_id}/deposits`,
  `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers` (the sender or the
  receiver), `POST /api/v1/accounts/{account_id}/close` (already closed).
- **Example `detail`:** `Account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f is closed`

A transfer's receiver may be another client's account. That this receiver exists, is closed or
(below) has another currency is told to the sender on purpose, as real banks do: otherwise the
sender couldn't tell why the transfer failed. It is only told to someone who already knows the
account's random ID. The sender's own account, statements and account reads never reveal
anything about another client's account.

### `account_not_empty`

Only an account whose balance is exactly zero can be closed on its own. Withdraw or transfer the
money first, or close the whole client (`POST /api/v1/clients/{client_id}/close`), which pays
every balance out and then closes the accounts.

- **Returned by:** `POST /api/v1/accounts/{account_id}/close`.
- **Example `detail`:** `Account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f still holds 12.50 USD; only an empty account can be closed`

### `client_closed`

The client is closed, and closed clients are frozen: they can't be closed again, renamed, or get
a new account. A closed client and its accounts stay readable. An anonymised client is closed
too, so it gets the same answer.

- **Returned by:** `POST /api/v1/clients/{client_id}/close` (already closed or anonymised),
  `PATCH /api/v1/clients/{client_id}`, `POST /api/v1/clients/{client_id}/accounts`.
- **Example `detail`:** `Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 is closed`

### `client_not_closed`

The client is still active, and only a closed client can be anonymised: a hard close comes after
a soft close. Close the client first (`POST /api/v1/clients/{client_id}/close`), then anonymise
it. Nothing was changed.

- **Returned by:** `POST /api/v1/clients/{client_id}/anonymise`.
- **Example `detail`:** `Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 is not closed; close it before anonymising`

### `client_anonymised`

The client is already anonymised. Anonymising is irreversible and happens once: its name is
already the placeholder and its login is already deleted. Nothing was changed.

- **Returned by:** `POST /api/v1/clients/{client_id}/anonymise` (a second time).
- **Example `detail`:** `Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 is already anonymised`

### `username_taken`

Another user already has this username. Usernames are compared without regard to case, so
`Ann.Smith` and `ann.smith` are the same. The username is not repeated in the message.

- **Returned by:** `POST /api/v1/clients` (nothing is stored: neither the client nor its login).
  A closed client's username stays taken: its login is disabled, not deleted. Once the client is
  anonymised, its login is deleted and the username is free again.
- **Example `detail`:** `Username is already taken`

### `idempotency_key_in_use`

Another request with the same `Idempotency-Key` (from the same user) is still being processed.
Nothing was done for this request. Wait briefly and send it again: once the first request has
finished, the retry gets the definitive answer, either the original response (a replay) or
[`idempotency_key_reused`](#idempotency_key_reused).

While the first request runs, this code wins even over a different body, because it isn't known
yet what the first request will do.

- **Returned by:** `POST /api/v1/accounts/{account_id}/deposits`,
  `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers`.
- **Example `detail`:** `A request with this idempotency key is still in progress; retry later`

## 422 Unprocessable Content

**Standard meaning:** the request reached a real endpoint, but its content can't be accepted
(this includes a body that isn't valid JSON, reported as `validation_error`). Sending the same request again gives the same
error; the content has to change.

(Older documents call 422 "Unprocessable Entity"; it is the same status.)

### `validation_error`

The request doesn't have the shape the endpoint expects, so it was rejected before any business
rule ran. Examples: a required field is missing, a field has the wrong JSON type, an unknown
field was sent (often a typo such as `initial_balanse`), an amount is not decimal text, a
currency is not `USD`, `EUR` or `PLN`, or an ID in the URL is not a UUID.

For the three money endpoints (deposits, withdrawals, transfers) it also covers the
`Idempotency-Key` header: missing (`loc` `["header", "Idempotency-Key"]`, `type` `missing`), or
not 1 to 255 visible ASCII characters (`string_pattern_mismatch`, or `string_too_long` above 255).

For the statement's `from` and `to` query parameters it also covers: a bound without a time zone
(including a date without a time, such as `2026-01-01`), text that is not a datetime, a bound
outside the years 1 to 9999 once converted to UTC (such as `0001-01-01T00:00:00+01:00`), `from`
after `to`, and an unknown query parameter (a typo such as `form`, or `start` / `end`, which are
the response's field names, not parameter names). Notes on query strings:

- A `+` in a time zone offset must be sent as `%2B`, or use `Z` for UTC. A raw `+` in a URL
  reads as a space, so the value is no longer a valid datetime.
- An empty `?from=` is an error, not "no bound". Leave the parameter out for no bound.
- A repeated parameter (`?from=a&from=b`) uses the last value.

For the audit log's `limit` and `offset` query parameters it covers: a `limit` outside 1 to 100,
a negative `offset`, text that is not a whole number (such as `abc`), and an unknown query
parameter (a typo such as `limt`). The role is checked first, so a customer gets `403 forbidden`
instead. A value such as `1.0` is accepted as `1`, and a repeated parameter uses the last value.

This is the only problem with an `errors` list. Each entry has:

- `loc`: where the problem is, for example `["body", "name"]` or `["path", "client_id"]`;
- `msg`: what is wrong, in English, for example `Field required`;
- `type`: Pydantic's error type, for example `missing` or `string_pattern_mismatch`.

The value you sent is never copied into `errors` (names and passwords must not be echoed). For
example, a password shorter than 15 characters gives an entry at `["body", "password"]` that says
it must be 15 to 128 characters, without the password. Some messages quote a
single character of it, though; for example, a malformed UUID gives
``Input should be a valid UUID, invalid character: found `n` at 0`` for the ID `not-a-uuid`.

- **Returned by:** every endpoint that takes path or query parameters or a body.
- **Example `detail`:** `The request is not valid; see errors.`
- **Example `errors`:** `[{"loc": ["body", "name"], "msg": "Field required", "type": "missing"}]`

### `invalid_amount`

The amount has the right shape (decimal text such as `"100.50"`), but breaks a rule: more than
two decimal places, a negative opening balance, above the maximum of `999999999999999.99`
(including a deposit or transfer that would take the balance above it), or zero or negative for
a deposit, withdrawal or transfer.

- **Returned by:** `POST /api/v1/clients/{client_id}/accounts`,
  `POST /api/v1/accounts/{account_id}/deposits`, `POST /api/v1/accounts/{account_id}/withdrawals`,
  `POST /api/v1/transfers`.
- **Example `detail`:** `Invalid amount 10.001: more than 2 decimal places`

### `currency_mismatch`

The amount is in a different currency than the account. There are no exchange rates.

- **Returned by:** `POST /api/v1/accounts/{account_id}/deposits`,
  `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers`.
- **Example `detail`:** `Currency mismatch: cannot combine USD with EUR`

For a transfer to another client's account, this reveals the receiver's currency (see the note
under [`account_closed`](#account_closed)).

### `invalid_username`

The username breaks the rules: 3 to 32 characters, only ASCII letters, digits, `.`, `_` and `-`,
and starting with a letter or digit. It is stored in lower case. The username itself is not
repeated in the message.

- **Returned by:** `POST /api/v1/clients`.
- **Example `detail`:** `Invalid username: must be 3 to 32 characters: ASCII letters, digits, '.', '_' or '-', starting with a letter or digit`

### `invalid_client_name`

The client name is empty (or only spaces), or longer than 100 characters after removing the
spaces around it. The name itself is not repeated in the message.

- **Returned by:** `POST /api/v1/clients`, `PATCH /api/v1/clients/{client_id}` (a rejected
  rename keeps the old name).
- **Example `detail`:** `Invalid client name: must not be empty`

### `invalid_transfer_title`

The transfer title is empty (or only spaces), or longer than 140 characters. Leave the title out
(or send `null`) if you don't want one.

- **Returned by:** `POST /api/v1/transfers`.
- **Example `detail`:** `Invalid transfer title: must be at most 140 characters`

### `same_account_transfer`

The transfer names the same account as sender and receiver.

- **Returned by:** `POST /api/v1/transfers`.
- **Example `detail`:** `Cannot transfer from account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f to itself`

### `idempotency_key_reused`

The `Idempotency-Key` was already used, by the same user within the last 24 hours, for a
**different** request: another amount, currency, account, title, or another endpoint (a key
used for a deposit can't be reused for a withdrawal). Use a new key for a new operation.

"The same request" means the same operation as it would be stored: `"10.5"` and `"10.50"` are
the same amount, a title is compared without its surrounding spaces, and the order of JSON
fields doesn't matter. Only successful requests are remembered: a request that failed (for
example with `insufficient_funds`) changed nothing, so a retry with its key runs again.

- **Returned by:** `POST /api/v1/accounts/{account_id}/deposits`,
  `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers`.
- **Example `detail`:** `This idempotency key was already used for a different request`

## 500 Internal Server Error

**Standard meaning:** something went wrong on the server; the request may have been fine.

### `internal_error`

A bug. The response says nothing about the cause on purpose (internal details can leak secrets
or data), but the server logs the full traceback. Please report it with the time of the request.

- **Returned by:** any endpoint, in principle.
- **Example `detail`:** `An unexpected error occurred.`

## Other statuses

**Standard meaning:** depends on the status; see the
[MDN list of HTTP status codes](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status).

### `http_error`

An HTTP error raised by the framework that has no code of its own. It keeps the framework's
status, and the `title` is the status's standard phrase (or `"Error"` for a status with no
standard phrase, such as 499). Our endpoints don't produce it today;
it exists so that *every* error still has the problem shape.

- **Returned by:** no endpoint today.
- **Example `detail`:** whatever the framework reported, for example `Bad Request`.

---

<sub>[Project docs index](README.md) · [Back to README](../../README.md)</sub>
