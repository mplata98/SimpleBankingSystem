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
  `POST /api/v1/clients/{client_id}/accounts`.
- **Example `detail`:** `Client 3f2b8c4e-0d7a-4c1e-9b5a-2e6f1a7d9c30 not found`

### `account_not_found`

The URL is right, but no account has that ID. (From CR 11, an account that exists but isn't
yours gives the same answer, so the API never reveals which IDs exist.)

- **Returned by:** `GET /api/v1/accounts/{account_id}`,
  `POST /api/v1/accounts/{account_id}/deposits`, `POST /api/v1/accounts/{account_id}/withdrawals`,
  `GET /api/v1/accounts/{account_id}/statement`, `POST /api/v1/transfers` (the sender or the
  receiver; the sender is checked first).
- **Example `detail`:** `Account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f not found`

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

The operation needs an open account, and this one is closed.

- **Returned by:** `POST /api/v1/accounts/{account_id}/deposits`,
  `POST /api/v1/accounts/{account_id}/withdrawals`, `POST /api/v1/transfers` (the sender or the
  receiver). Accounts can be closed from CR 14.
- **Example `detail`:** `Account 9a1c5e2f-6b3d-4f8a-8c7e-1d2b3a4c5e6f is closed`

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

For the statement's `from` and `to` query parameters it also covers: a bound without a time zone
(including a date without a time, such as `2026-01-01`), text that is not a datetime, a bound
outside the years 1 to 9999 once converted to UTC (such as `0001-01-01T00:00:00+01:00`), `from`
after `to`, and an unknown query parameter (a typo such as `form`, or `start` / `end`, which are
the response's field names, not parameter names). Notes on query strings:

- A `+` in a time zone offset must be sent as `%2B`, or use `Z` for UTC. A raw `+` in a URL
  reads as a space, so the value is no longer a valid datetime.
- An empty `?from=` is an error, not "no bound". Leave the parameter out for no bound.
- A repeated parameter (`?from=a&from=b`) uses the last value.

This is the only problem with an `errors` list. Each entry has:

- `loc`: where the problem is, for example `["body", "name"]` or `["path", "client_id"]`;
- `msg`: what is wrong, in English, for example `Field required`;
- `type`: Pydantic's error type, for example `missing` or `string_pattern_mismatch`.

The value you sent is never copied into `errors` (names are personal data). Some messages quote a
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
