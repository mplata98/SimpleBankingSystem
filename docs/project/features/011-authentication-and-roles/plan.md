# Plan for CR-011: Authentication and roles

> Written by: architect agent. Status: Draft → Reviewed → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

Until now every endpoint has been open and every ledger entry has said `performed_by=SYSTEM_USER_ID`.
This CR adds **who is calling** (authentication) and **what they may do** (authorization):

- A **`User`** domain object: a login with a username, an Argon2 password hash, a role (`ADMIN`
  or `CUSTOMER`), `is_active`, and, for customers only, the `client_id` of their `Client`. Users
  are stored through a new **`UserRepository`** reached as `uow.users`, like the other stores.
- **Login** is the OAuth2 password flow: `POST /api/v1/auth/token` with a form
  (`username`, `password`) returns a JWT that is valid for about 30 minutes. Every other endpoint
  needs `Authorization: Bearer <token>`. A missing, invalid or expired token, wrong credentials and
  an inactive user all give **401** as an RFC 9457 problem response.
- **Roles.** Admins manage clients and accounts (`/clients/*`) and read `/admin/*`; a customer
  calling them gets **403**. Both roles may deposit, withdraw, transfer and read statements, but a
  customer only on **their own** accounts. Another customer's account gives **404
  `account_not_found`**, exactly as an unknown ID does. The only exception is a transfer's
  receiver, which may be any open account.
- **`performed_by`** on every new ledger entry is the logged-in user's ID. `SYSTEM_USER_ID` goes.
- **`POST /clients`** also creates the client's customer login (username plus initial password),
  in the same unit of work.
- **`GET /me`** and **`GET /me/accounts`** show the logged-in user and their accounts.
- **Configuration from the environment:** the JWT signing key and the first admin's credentials
  are read at startup. Nothing secret is ever committed; a git-ignored `.env` works locally.

Out of scope (request.md): refresh tokens, revocation, password reset, external identity providers.
Also not planned: rate limiting or lockout after failed logins (see Risks), and anything for the
dropped CR 16.

Earlier plans left these items for CR 11, and this plan picks them all up:

- CR 05: who is `performed_by` in `open_account`; a login created with its client in one unit
  of work, with tests that fail each write in turn.
- CR 06 and CR 07: pass the logged-in user as `performed_by`.
- CR 07: decide what transfer errors may reveal about another customer's receiving account.
- CR 08: statements for the owner or an admin only; the balances report for admins only.
- CR 09: `401 not_authenticated` and `403 forbidden` in `ErrorCode`; `WWW-Authenticate` on 401s;
  the login form carries a password, so `errors` must never show input; `ClientCreate` grows
  the login fields.
- CR 10: the admin dependency on `routes/admin.py`'s router; the ownership check inside the
  existence check that runs before locking, so foreign IDs create no lock entries.

## Open questions

The owner pre-approved autopilot plans, so each question has a default that this plan uses.
**Flagged** marks a default that changes or adds to the agreed design.

| # | Question | Default (used by this plan) |
| --- | --- | --- |
| Q1 | **Flagged.** Where do authorization checks live? | **Split by kind.** *Role* checks ("is this an admin endpoint?") are FastAPI dependencies on the routers (`require_admin`). *Ownership* checks ("is this account yours?") are in `Bank`, in one helper used by every account lookup, so "not yours" is the same `AccountNotFoundError` as "not found" and is tested without HTTP. The reasons are under Reasoning. |
| Q2 | **Flagged (changes `Bank`'s API).** How does `Bank` learn who is acting? | `get_account`, `deposit`, `withdraw`, `transfer` and `statement` take a required keyword-only **`actor: User`**, which replaces `performed_by: UUID` on the three money methods. `Bank` checks the actor's access and records `actor.id`. `open_account` gains a required keyword-only **`performed_by: UUID`** (the opening `DEPOSIT` records it; only admins reach it). `create_client` and `rename_client` get no "who" parameter now, because they record nothing about it until CR 13's audit log. This departs from the CR 05 note, which asked for `performed_by` on all three admin methods. |
| Q3 | Keep `SYSTEM_USER_ID`? | **Remove it** from `src/`. Every ledger entry is made by a real user now, and a leftover constant invites a route to write a fake user into the ledger. Domain and repository tests that only need *some* UUID use a new `TEST_USER_ID` in `tests/helpers.py`. This is a mechanical rename in its own step (step 11). |
| Q4 | Username rules? | 3 to 32 ASCII characters from `A-Z a-z 0-9 . _ -`, starting with a letter or digit, checked with `re.fullmatch`. Usernames are **case-insensitive**: stored in lower case, and lookups lower-case their input. Creation and lookup use the **same pattern**: a login name that doesn't match it is simply "not found" (the generic 401), never `invalid_username`. Invalid at creation → `InvalidUsernameError` (`422 invalid_username`). Already taken → `UsernameTakenError` (`409 username_taken`). The messages never contain the username (personal data, like client names). |
| Q5 | Password rules? | **15 to 128 characters**, with no composition rules. NIST SP 800-63B-4 requires at least 15 characters for a password used as the only factor and recommends allowing long passwords ([NIST 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b/authenticators)). The rule lives only at the API edge, because the domain never sees a plain password. It is one Pydantic type, `Password` (a `SecretStr` with a length check), used by `ClientCreate.password` and by the admin password in `Settings`. A violation is `422 validation_error` at `["body", "password"]`, and the response never echoes the password. |
| Q6 | Token contents and lifetime? | HS256, signed with `BANKING_JWT_SECRET_KEY`. Claims: `sub` (the user's UUID as a string; PyJWT 2.10+ requires `sub` to be a string), `iat` and `exp`, with all three required on decode and the algorithm pinned to `["HS256"]`. Lifetime `BANKING_ACCESS_TOKEN_MINUTES`, default **30** (1 to 1440). The token holds **no role**: the user is loaded on every request, so deactivation and role changes take effect at once. The response is `{"access_token", "token_type": "bearer", "expires_in": 1800}` with `Cache-Control: no-store` (RFC 6749 §5.1). |
| Q7 | Error codes for authentication? | One code, **`401 not_authenticated`**, for a missing, malformed, wrongly signed or expired token, an unknown or inactive token user, and a failed login, always with `WWW-Authenticate: Bearer`. The `detail` texts are "Not authenticated", "Could not validate credentials", "Token has expired" and "Incorrect username or password". A failed login is a 401 because the CR says so, although RFC 6749 §5.2 would use `400 invalid_grant`. `403 forbidden` is for a customer on an admin endpoint. |
| Q8 | **Flagged (CR 07 note).** What may a transfer reveal about another customer's receiving account? | **Accept what real banks reveal.** An unknown receiver is `404 account_not_found`. A closed one is `409 account_closed`. One in another currency is `422 currency_mismatch` ("cannot combine EUR with USD"), which shows its currency. Hiding these would leave the sender unable to tell why the transfer failed. Receiver *existence* is revealed by design (a transfer to it can succeed), but only to someone who already knows a random 122-bit UUID. Sender, statement and account reads never reveal another customer's account. |
| Q9 | How are settings read? | **pydantic-settings**: `Settings(BaseSettings)` with the prefix `BANKING_` and an optional `.env` (already in `.gitignore`), read **in the lifespan**, never at import, so importing `banking.api.main` needs no environment. Variables: `BANKING_JWT_SECRET_KEY` (required, at least 32 characters), `BANKING_ADMIN_USERNAME` (default `admin`), `BANKING_ADMIN_PASSWORD` (required, `Password` rules), `BANKING_ACCESS_TOKEN_MINUTES` (default 30). If one is missing or invalid, startup fails with a clear `ValidationError` whose text never shows the secret (`hide_input_in_errors=True`). |
| Q10 | First admin: create or "ensure"? | **Create at every startup.** Storage is in memory and starts empty, so there is never an existing admin to find. A database adapter (not planned) would need "create if missing". |
| Q11 | What do `/me` and `/me/accounts` return? | `GET /me` returns `UserOut` = `{id, username, role, client_id}` (`client_id` is `null` for an admin; no hash, no `is_active`). `GET /me/accounts` returns the customer's accounts as `list[AccountOut]` in opening order, or `[]` for an admin (an admin has no client). |
| Q12 | What does `POST /clients` return now? | Still `201` with `ClientOut`, unchanged: the admin sent the username and knows it. The body grows `username` and `password`. |
| Q13 | Admins and inactive users. | As in `architecture.md`, an admin may operate **any** account. An inactive user operates nothing (`User.can_operate` is `False`), and the API already rejects their token with 401. Login for an inactive user is the same 401 as a wrong password. |
| Q14 | Where is the password hashed? | In `api/security.py` (pwdlib, Argon2id), always through `asyncio.to_thread`, because a hash takes tens of milliseconds of CPU on purpose (about 33 ms measured) and would block the event loop. `Bank` and `User` only ever see a `PasswordHash`, a `NewType` over `str`, so mypy rejects a plain password where a hash is expected. |
| Q15 | Can two concurrent user creations take the same username? | No. `Bank` guards **every** user creation (`create_client` and `create_admin`) with one `asyncio.Lock`, held around the unit of work including its commit, the same read-check-write rule as the account locks. Without it, a unit of work that suspends before committing (a database would) lets both pass the uniqueness check. |
| Q16 | How do existing API tests authenticate? | The **`api` fixture becomes the admin's client** (a bearer token for a stored admin), so most existing API tests keep working unchanged, because the admin may do everything they do. New fixtures: `customer_api` (Ann Smith's login) and `anonymous_api` (no token). Tests other than login tests get their tokens from `create_access_token`. Every stored test user has one real hash, `TEST_PASSWORD_HASH`, built once when `tests/helpers.py` is imported, so any of them can log in. |

## Design

### Layers

The layering in `architecture.md` stays as it is, and so does the sync core: `User` is
synchronous and knows no cryptography.

```
HTTP ─▶ api/dependencies.py  get_current_user (OAuth2PasswordBearer + JWT), require_admin  ← role checks
          │                     api/security.py: Argon2 (pwdlib, in a thread), JWT (PyJWT)
          ▼
        routes ── await ──▶ Bank(actor=user) ── _require_access (User.can_operate) ──▶ uow.users / ...
```

### Domain: `src/banking/user.py` (new, sync)

```python
PasswordHash = NewType("PasswordHash", str)
"""An Argon2 password hash. Only banking.api.security makes one from a password; to mypy a plain
str (such as a password) is not a PasswordHash."""

MIN_USERNAME_LENGTH: Final = 3
MAX_USERNAME_LENGTH: Final = 32
USERNAME_PATTERN: Final = re.compile(
    rf"[A-Za-z0-9][A-Za-z0-9._-]{{{MIN_USERNAME_LENGTH - 1},{MAX_USERNAME_LENGTH - 1}}}"
)
"""The username rule, stated once: creation and lookup both use it, with fullmatch."""


class Role(StrEnum):
    """What a user may do."""

    ADMIN = "ADMIN"
    CUSTOMER = "CUSTOMER"


class User:
    """A login: username, password hash and role. A customer is linked to one Client.

    Raises (on construction):
        TypeError: If username or password_hash is not a str, role is not a Role, or client_id
            is neither a UUID nor None.
        ValueError: If password_hash is empty, a customer has no client_id, or an admin has one.
        InvalidUsernameError: If username breaks the username rules.
    """

    __slots__ = ("client_id", "id", "is_active", "password_hash", "role", "username")

    def __init__(
        self,
        *,
        username: str,
        password_hash: PasswordHash,
        role: Role,
        client_id: UUID | None = None,
    ) -> None:
        self.username: Final = _validated_username(username)  # stored in lower case
        self.password_hash: Final = _validated_hash(password_hash)
        self.role: Final = role
        self.client_id: Final = client_id  # checked against role
        self.id: Final[UUID] = uuid4()
        self.is_active = True  # a plain attribute: CR 14 disables the login of a closed client

    def can_operate(self, account: Account) -> bool:
        """True if this user may act on the account: an admin on any, a customer on their own."""
        return self.is_active and (
            self.role is Role.ADMIN or account.client_id == self.client_id
        )

    # __repr__: User(id=UUID('...'), username='ann.smith', role=Role.CUSTOMER,
    #           client_id=UUID('...'), is_active=True). Never the password hash.
    # __str__:  "ann.smith (CUSTOMER)"
    # Identity equality inherited from object, like Client (an entity).
```

- Every argument is keyword-only: `username` and `password_hash` are both `str` at runtime and
  easy to swap.
- `_validated_username` checks the type, then `USERNAME_PATTERN.fullmatch(...)`, then returns
  `.lower()`. The pattern runs **before** lowercasing, and `[A-Za-z]` in a `str` pattern matches
  ASCII only. That rejects look-alikes such as the Kelvin sign `K` (U+212A), which `.lower()`
  would turn into an ASCII `k`. `fullmatch` is used instead of `^...$`, because `$` also matches
  before a trailing newline.
- The pattern is built from the two length constants, so the rule is written once (an `rf`
  string: `{{` is a literal brace, `{MIN_USERNAME_LENGTH - 1}` is interpolated).
- `can_operate` takes the `Account`, not a `client_id`, so callers can't pass the wrong ID.
  `user.py` imports `account.py`, and nothing imports in the other direction, so there is no cycle.
- Neither `__repr__` nor `__str__` shows the hash: a hash in a log line still helps an offline attack.

### Exceptions: `src/banking/exceptions.py`

```python
class InvalidUsernameError(BankingError):      # (reason: str); message never holds the username
class UsernameTakenError(BankingError):        # (); "Username is already taken"
class UserNotFoundError(BankingError):         # (user_id: UUID | None = None);
                                               #   "User <id> not found" / "User not found" (by username)
class AuthenticationError(BankingError):       # (detail: str); who you are could not be established
class PermissionDeniedError(BankingError):     # (); "This action requires the ADMIN role"
```

`PermissionDeniedError` and not `PermissionError`: the builtin `PermissionError` is an `OSError`
for file permissions, and shadowing it would be a trap.

`AuthenticationError` and `PermissionDeniedError` are raised only by `api/`, but they live in
`exceptions.py` under `BankingError`: that is the agreed home for every custom exception, and it
lets the one central `BankingError` handler map them.

### Storage

- `repositories.py`, new `UserRepository(Protocol)`:

  ```python
  async def add(self, user: User) -> None             # TypeError, ValueError (ID), UsernameTakenError
  async def get(self, user_id: UUID) -> User          # UserNotFoundError
  async def get_by_username(self, username: str) -> User  # exact match; UserNotFoundError
  ```

  There is no `update` yet: nothing changes a user in this CR (YAGNI). CR 14 adds it.
- `unit_of_work.py`: a `users: UserRepository` property.
- `in_memory/user_repository.py`, new `InMemoryUserRepository`, the same shape as
  `InMemoryClientRepository` (`ChainMap(staged, committed)`, deep copies in and out, a repr that
  shows counts). `get_by_username` and the uniqueness check in `add` scan the view's values,
  which is O(n) and fine in memory; a database would use a unique index.
- `in_memory/unit_of_work.py`: `InMemoryStorage.users: dict[UUID, User]`, one more line in
  `apply()`, `users=` in its repr; `InMemoryUnitOfWork.users` and `_users`.

### Service: `src/banking/bank.py`

New and changed signatures (the existing docstrings are extended with the new `Raises` entries):

```python
def __init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
    ...
    self._users_lock: Final = asyncio.Lock()  # every user creation holds it (unique usernames)

async def create_client(
    self, name: str, *, username: str, password_hash: PasswordHash
) -> Client:
    """Register a client together with its customer login, in one unit of work."""
    client = Client(name)  # name first, then the username: both before any unit of work
    user = User(
        username=username, password_hash=password_hash, role=Role.CUSTOMER, client_id=client.id
    )
    async with (self._users_lock, self._new_uow() as uow):  # lock encloses the commit
        await uow.clients.add(client)
        await uow.users.add(user)  # UsernameTakenError: the client is not stored either
    return client

async def create_admin(self, username: str, password_hash: PasswordHash) -> User:
    """Register an admin login (the lifespan creates the first one)."""
    user = User(username=username, password_hash=password_hash, role=Role.ADMIN)
    async with (self._users_lock, self._new_uow() as uow):  # same lock: same invariant
        await uow.users.add(user)
    return user

async def get_user(self, user_id: UUID) -> User: ...  # TypeError guard; UserNotFoundError

async def get_user_by_username(self, username: str) -> User:
    """Return the user with this username (case-insensitive).

    Never raises anything but UserNotFoundError (and TypeError for a non-str): a name that
    breaks the username rules can't belong to anyone, so it is simply not found. Login then gives
    the same 401 for it as for an unknown name.
    """
    _require_str(username, "username")
    if not USERNAME_PATTERN.fullmatch(username):  # the creation rule, so look-alikes don't match
        raise UserNotFoundError()
    async with self._new_uow() as uow:
        return await uow.users.get_by_username(username.lower())

async def open_account(
    self, client_id: UUID, currency: Currency, initial_balance: Money, *, performed_by: UUID
) -> Account: ...

async def get_account(self, account_id: UUID, *, actor: User) -> Account: ...
async def deposit(self, account_id: UUID, money: Money, *, actor: User) -> Transaction: ...
async def withdraw(self, account_id: UUID, money: Money, *, actor: User) -> Transaction: ...
async def transfer(
    self,
    from_account_id: UUID,
    to_account_id: UUID,
    money: Money,
    *,
    actor: User,
    title: str | None = None,
) -> Transaction: ...
async def statement(
    self,
    account_id: UUID,
    *,
    actor: User,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Statement: ...
```

**"Not yours" is "not found" in exactly one place.** A module-level helper, next to
`_require_uuid`:

```python
def _require_access(actor: User, account: Account) -> None:
    """Raise AccountNotFoundError unless actor may operate the account ("not yours" is "not found")."""
    if not actor.can_operate(account):
        raise AccountNotFoundError(account.id)
```

It is used by all three places that load an account for an actor:

- **Before locking.** `_require_accounts_exist(*account_ids)` becomes:

  ```python
  async def _require_accessible(
      self, actor: User, account_id: UUID, *, receiver_id: UUID | None = None
  ) -> None:
      """Raise AccountNotFoundError unless actor may operate account_id; then if receiver_id
      (a transfer's receiver, which any account may be) is unknown."""
      async with self._new_uow() as uow:  # read-only, before any lock, as in CR 10
          _require_access(actor, await uow.accounts.get(account_id))
          if receiver_id is not None:
              await uow.accounts.get(receiver_id)
  ```

  It runs in the same unit of work as before, so the number of units per operation doesn't
  change (the `GatedUnitOfWork` tests depend on it), and a foreign ID never creates a lock entry.
  Checking before the lock is safe for the same reason as the existence check: an account's
  `client_id` is `Final`, so its owner never changes. `receiver_id` is a named keyword, not
  varargs: there is at most one, and the name says what it is.
- **`get_account` and `statement`** call `_require_access(actor, account)` right after the
  lookup in their own unit of work. So the check order is: guards, lookup, ownership (both 404),
  then the statement bounds.
- **Check order for a transfer:** ID guards, actor guard, same account, sender exists and is
  operable by the actor, receiver exists, then the locks and the rest as before.
- **New guards** `_require_user(actor)` (`TypeError("actor must be a User, not str")`) and
  `_require_str`, next to `_require_uuid`. `_change_balance` and `transfer` record
  `performed_by=actor.id`.
- `Bank` never checks roles for its admin methods (`create_client`, `rename_client`,
  `open_account`, `list_clients`, `get_client`, `balances_report`): their endpoints are guarded by
  `require_admin` (Q1). The class docstring says so.

### API

**`api/paths.py`** (new, two constants). It removes both a duplicate and a circular-import
concern: `main.py` imports the routes, which import `dependencies.py`, so `dependencies.py`
can't import `API_PREFIX` from `main.py`.

```python
API_PREFIX: Final = "/api/v1"
"""Every API route starts with this; /docs and /openapi.json stay at the root."""

TOKEN_URL: Final = f"{API_PREFIX}/auth/token"
"""The login route; OAuth2PasswordBearer tells /docs to log in here."""
```

`main.py` imports `API_PREFIX` from here, and its existing uses are unchanged.

**`api/settings.py`** (new):

```python
class Settings(BaseSettings):
    """Configuration from BANKING_* environment variables (or a git-ignored .env)."""

    model_config = SettingsConfigDict(
        env_prefix="BANKING_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",            # other variables in .env are not ours
        frozen=True,
        hide_input_in_errors=True, # str(ValidationError) must never print the secret
    )

    jwt_secret_key: SecretStr
    admin_username: str = "admin"
    admin_password: Password
    access_token_minutes: int = Field(default=30, ge=1, le=1440)

    @field_validator("jwt_secret_key")
    @classmethod
    def check_secret_key_length(cls, value: SecretStr) -> SecretStr: ...  # >= 32 characters

    @property
    def access_token_lifetime(self) -> timedelta: ...
```

- `SecretStr` hides the value in `repr`/`str` (`'**********'`), so a logged `Settings` shows no
  secret.
- **Which mechanism protects what.** `hide_input_in_errors=True` only changes the *text* of a
  `ValidationError` (what a startup traceback or log line prints). `exc.errors()` still holds
  the rejected input, and FastAPI's default 422 body would include it. In HTTP responses the
  real guarantee is `errors.py`'s allow-list: `FieldError` copies only `loc`, `msg` and `type`.
  `test_create_client_with_short_password_returns_422_without_echoing_it` pins that.
- The lifespan builds it with `Settings()`. mypy reports `call-arg` there (confirmed in plan
  review 1), because without a plugin it sees required fields that pydantic-settings fills from
  the environment. So that line gets `# type: ignore[call-arg]` with a comment. The pydantic
  mypy plugin would remove the need, but it also loosens type checks on every schema's
  constructor (`init_typed = false` by default), so one justified ignore is the smaller change
  (guide 09 §8 says so).
- Passing a value to `Settings(...)` gives it pydantic-settings' highest priority. So a
  `Settings(...)` that receives **every** field ignores the environment and `.env` entirely,
  which is how the tests' `settings` fixture stays independent of the machine.

**`api/security.py`** (new). It imports pwdlib and PyJWT, and nothing from `settings.py` (which
imports `Password` from here), so the two modules don't import each other:

```python
MIN_PASSWORD_LENGTH: Final = 15
MAX_PASSWORD_LENGTH: Final = 128
ALGORITHM: Final = "HS256"

type Password = Annotated[SecretStr, AfterValidator(_check_password_length)]

def hash_password(password: str) -> PasswordHash:
    """Return the Argon2id hash. CPU-heavy on purpose: from async code use asyncio.to_thread."""

def verify_password(password: str, password_hash: PasswordHash) -> bool:
    """True if the password matches.

    Raises:
        pwdlib.exceptions.UnknownHashError: If password_hash is not a hash pwdlib knows. A stored
            hash that can't be parsed is a data bug, not a wrong password, so it is not caught.
    """

def warm_up() -> None:
    """Compute the dummy hash now (the lifespan calls it in a thread at startup)."""

async def authenticate(bank: Bank, username: str, password: str) -> User:
    """Return the active user with these credentials.

    Raises:
        AuthenticationError: Unknown or malformed username, wrong password or inactive user
            (one message).
    """
    # Unknown username: still verify against _dummy_hash(), so the response takes as long as for
    # a wrong password and does not reveal which usernames exist (FastAPI's documented pattern).
    # The password is verified before is_active is looked at, for the same reason.

def create_access_token(
    user_id: UUID, *, secret_key: str, lifetime: timedelta, now: datetime
) -> str: ...

def decode_access_token(token: str, *, secret_key: str) -> UUID:
    """Return the user ID in a valid token.

    Raises:
        AuthenticationError: "Token has expired" for jwt.ExpiredSignatureError; "Could not
            validate credentials" for any other jwt.InvalidTokenError, a missing claim, or a
            sub that is not a UUID.
    """
```

- `_HASHER: Final = pwdlib.PasswordHash.recommended()` (Argon2id, `m=65536, t=3, p=4`). It is
  referenced as `pwdlib.PasswordHash` so it can't be confused with our `PasswordHash`
  `NewType`. Building it at import does no I/O and no hashing.
- `_dummy_hash()` is `@functools.cache`d and hashes `secrets.token_urlsafe(32)`, so it contains
  no password literal. It is not computed at import (no side effects on import). The lifespan
  calls `await asyncio.to_thread(warm_up)` at startup, so the first unknown-username login
  doesn't pay for a hash *and* a verify (about 66 ms instead of 33 ms), which would make it
  measurably slower than a wrong password.
- `authenticate` runs `verify_password` with `await asyncio.to_thread(...)`, and so do the
  routes that hash.
- `jwt.decode(token, secret_key, algorithms=[ALGORITHM], options={"require": ["exp", "iat", "sub"]})`.
  The `algorithms` list is pinned and never read from the token header, which stops the
  "alg: none" and algorithm-confusion attacks; the tests name both.
- `UUID(claims["sub"])` is a parser, not a format check: it also accepts `{...}`, upper-case and
  `urn:uuid:` forms. That is harmless here, because only we mint signed tokens.
- `now` is passed in: routes use the real `utc_now()`, never the `Bank`'s clock. PyJWT checks
  `exp` against the real time, so a token stamped with the tests' fixed 2026-01-15 clock would
  already be expired. Tests use exactly that to build an expired token.

**`api/dependencies.py`** (extended):

```python
oauth2_scheme: Final = OAuth2PasswordBearer(tokenUrl=TOKEN_URL, auto_error=False)

def get_settings(request: Request) -> Settings: ...          # from app.state, like get_bank
type SettingsDep = Annotated[Settings, Depends(get_settings)]

async def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme)], bank: BankDep, settings: SettingsDep
) -> User:
    """The active user the bearer token belongs to. Raises AuthenticationError (401)."""
    # None -> "Not authenticated"; decode_access_token; bank.get_user, where UserNotFoundError
    # becomes "Could not validate credentials"; is_active False -> the same message.

type CurrentUserDep = Annotated[User, Depends(get_current_user)]

async def require_admin(user: CurrentUserDep) -> User:
    """The current user if they are an admin. Raises PermissionDeniedError (403)."""

type AdminDep = Annotated[User, Depends(require_admin)]
```

- `auto_error=False`: with the default, `OAuth2PasswordBearer` raises its own `HTTPException(401)`
  for a missing header, which our `HTTPException` handler would report as `http_error`. Raising
  `AuthenticationError` ourselves keeps every 401 in one table, and routes still never raise
  `HTTPException`.
- `require_admin` is an `async def` even though it awaits nothing: FastAPI runs a plain `def`
  dependency in a worker thread, which costs a thread hop for one comparison.
- The scheme still appears in OpenAPI (`securitySchemes`, with `tokenUrl` `/api/v1/auth/token`;
  confirmed in plan review 1), so `/docs` gets an **Authorize** button.

**`api/errors.py`:** `ErrorCode` gains `NOT_AUTHENTICATED`, `FORBIDDEN`, `INVALID_USERNAME` and
`USERNAME_TAKEN`. They go into `PROBLEM_TYPES` (401 "Not authenticated", 403 "Forbidden", 422
"Invalid username", 409 "Username taken"). `DOMAIN_ERROR_CODES` gains:

- `AuthenticationError` → `NOT_AUTHENTICATED`;
- `UserNotFoundError` → `NOT_AUTHENTICATED`, as a safe fallback (`get_current_user` and
  `authenticate` catch it first);
- `PermissionDeniedError` → `FORBIDDEN`;
- `InvalidUsernameError` → `INVALID_USERNAME`;
- `UsernameTakenError` → `USERNAME_TAKEN`.

Also new:

```python
PROBLEM_HEADERS: Final[Mapping[ErrorCode, Mapping[str, str]]] = {
    ErrorCode.NOT_AUTHENTICATED: {"WWW-Authenticate": "Bearer"},  # RFC 6750 §3
}
```

`_known_problem` passes `headers=PROBLEM_HEADERS.get(code)`. Plain `Bearer` matches FastAPI's
tutorial. RFC 6750 §3.1 also allows `Bearer error="invalid_token"` for a bad token, an optional
refinement that is not planned.

**Schemas:**

- `schemas/auth.py`: `TokenOut(access_token: str, token_type: Literal["bearer"] = "bearer", expires_in: int)`.
- `schemas/users.py`: `UserOut(id: UUID, username: str, role: Role, client_id: UUID | None)`
  with `from_domain(user)`.
- `schemas/clients.py`: `ClientCreate` gains `username: str` (rules in `User`, like the name in
  `Client`) and `password: Password`, plus `hide_input_in_errors=True`. `ClientRename` doesn't
  change, which is the reason CR 09 kept the two classes apart. `Password` keeps its
  `AfterValidator` (message "must be 15 to 128 characters"); `Field(min_length=...)` on
  `SecretStr` would also work and show the limits in OpenAPI, but with Pydantic's message
  "Value should have at least 15 items". The field's `description` states the limits for `/docs`
  instead.

**Routes:**

| Route | Guard | Change |
| --- | --- | --- |
| `POST /auth/token` (new, `routes/auth.py`) | none | `form: Annotated[OAuth2PasswordRequestForm, Depends()]`; `authenticate`, then `create_access_token(..., now=utc_now())`; sets `Cache-Control: no-store`; `200 TokenOut`; responses `not_authenticated`, `validation_error`. |
| `GET /me`, `GET /me/accounts` (new, `routes/me.py`) | `CurrentUserDep` | `UserOut.from_domain(user)`; `bank.list_accounts(user.client_id)`, or `[]` when `client_id is None` (an admin has no client; this is a fact about the data, not a rule). |
| `/clients/*` (`routes/clients.py`) | `APIRouter(dependencies=[Depends(require_admin)])` | `create_client` hashes `body.password` with `await asyncio.to_thread(hash_password, ...)` and passes `username` and `password_hash`; `open_account` takes `admin: AdminDep` (cached, so `require_admin` runs once) and passes `performed_by=admin.id`; new response codes `invalid_username`, `username_taken`. |
| `/admin/*` (`routes/admin.py`) | `APIRouter(dependencies=[Depends(require_admin)])` | none |
| `/accounts/*`, `/transfers` | `user: CurrentUserDep` | pass `actor=user`; `SYSTEM_USER_ID` imports removed. |

Router-level `responses=problem_responses(ErrorCode.NOT_AUTHENTICATED)` (plus `FORBIDDEN` on the
admin routers) documents the new statuses on every protected route at once. FastAPI merges a
router's `responses` with each route's own.

**HTTP check order** (confirmed by the plan review's prototype on FastAPI 0.168.0):

1. The JSON body is parsed: malformed JSON is a 422, even without a token.
2. Dependencies run in order: the token (401), then the role (403). A route-level
   `user: CurrentUserDep` declared after the path parameters still runs first.
3. Path, query and body validation (422).
4. The route's `Money.parse`.
5. `Bank`'s own order.

So an anonymous `POST /clients` with an invalid body gives 401, and a customer's gives 403: the
schema of an admin endpoint is not reported to people who may not call it. A test pins this.

**`api/main.py` lifespan** (the composition root):

```python
settings = Settings()  # type: ignore[call-arg]  # fields come from the environment
storage = InMemoryStorage()
bank = Bank(new_uow=lambda: InMemoryUnitOfWork(storage))
admin_hash = await asyncio.to_thread(hash_password, settings.admin_password.get_secret_value())
await bank.create_admin(settings.admin_username, admin_hash)
await asyncio.to_thread(warm_up)  # the dummy hash, so unknown-user logins aren't slower
app.state.settings = settings
app.state.bank = bank
```

`create_app()` includes the two new routers. The module-level `app = create_app()` still needs
no environment, because `Settings` is read only when the server starts.

### Dependencies (new)

| Package | Why | Version |
| --- | --- | --- |
| `pyjwt>=2.15` | JWT encode/decode. FastAPI's tutorial uses it. | 2.15.1 is current ([changelog](https://pyjwt.readthedocs.io/en/latest/changelog.html)). 2.13.x and 2.14.0 have advisories fixed in 2.15.0 (for example PYSEC-2026-4141 and PYSEC-2026-4183; `pip-audit` lists them), and 2.13.x also PYSEC-2026-4143 ([OSV](https://osv.dev/PYSEC-2026-4143)). |
| `pwdlib[argon2]>=0.4` | Argon2id hashing (pulls in `argon2-cffi`). FastAPI's tutorial switched to it from passlib, which is barely maintained and breaks on Python 3.13+ ([pwdlib README](https://raw.githubusercontent.com/frankie567/pwdlib/main/README.md), [FastAPI OAuth2 with JWT](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)). | 0.4.2 is current; no known vulnerabilities. |
| `pydantic-settings>=2.16` | Typed settings from the environment and `.env`. | 2.16.4 is current; 2.14.1 is affected by CVE-2026-58203 / GHSA-4xgf-cpjx-pc3j (fixed in 2.14.2), so the floor includes the fix. |

All three ship `py.typed`, so mypy needs no overrides (plan review 1). `python-multipart`
(needed for the login form) already comes with `fastapi[standard]`. After
`pip install -e ".[dev]"`, run `pip-audit --skip-editable` and record the installed versions in
the notes.

## Changes by file

| File | Change |
| --- | --- |
| `pyproject.toml` | Add `pyjwt>=2.15`, `pwdlib[argon2]>=0.4`, `pydantic-settings>=2.16` to `dependencies`, each with a short comment. |
| `src/banking/user.py` | **New:** `PasswordHash`, `Role`, `User`, `MIN_USERNAME_LENGTH`, `MAX_USERNAME_LENGTH`, `USERNAME_PATTERN`. |
| `src/banking/exceptions.py` | Five new exceptions (see Design). |
| `src/banking/repositories.py` | New `UserRepository` Protocol. |
| `src/banking/unit_of_work.py` | `users` property. |
| `src/banking/in_memory/user_repository.py` | **New:** `InMemoryUserRepository`. |
| `src/banking/in_memory/unit_of_work.py`, `in_memory/__init__.py` | `users` store, `apply`, repr; export the new class. |
| `src/banking/bank.py` | `_users_lock` used by `create_client` and `create_admin`; `get_user`, `get_user_by_username` (pattern check, then lookup); `actor:` on the account methods; `performed_by:` on `open_account`; `_require_accessible` (replaces `_require_accounts_exist`); module-level `_require_access`, `_require_user`, `_require_str`; docstrings. |
| `src/banking/transaction.py` | Remove `SYSTEM_USER_ID`; fix the `performed_by` comment. |
| `src/banking/__init__.py` | Export `User`, `Role`, `PasswordHash` and the five exceptions. |
| `src/banking/api/paths.py` | **New:** `API_PREFIX` (moved from `main.py`), `TOKEN_URL`. |
| `src/banking/api/settings.py` | **New:** `Settings`. |
| `src/banking/api/security.py` | **New:** `Password`, hashing, `warm_up`, `authenticate`, token functions. |
| `src/banking/api/dependencies.py` | `oauth2_scheme`, `get_settings` / `SettingsDep`, `get_current_user` / `CurrentUserDep`, `require_admin` / `AdminDep`. |
| `src/banking/api/errors.py` | New mappings, `PROBLEM_HEADERS`. |
| `src/banking/api/schemas/problems.py` | Four new `ErrorCode` members. |
| `src/banking/api/schemas/auth.py`, `schemas/users.py` | **New:** `TokenOut`, `UserOut`. |
| `src/banking/api/schemas/clients.py` | `ClientCreate.username`, `.password`, `hide_input_in_errors`. |
| `src/banking/api/routes/auth.py`, `routes/me.py` | **New** routers. |
| `src/banking/api/routes/clients.py`, `admin.py`, `accounts.py`, `transfers.py` | Guards, `actor=` / `performed_by=`, hashing in `create_client`, response codes; `admin.py` docstring ("open until CR 11") updated. |
| `src/banking/api/main.py` | `API_PREFIX` imported from `paths.py`; settings, admin bootstrap and `warm_up` in the lifespan; include the new routers. |
| `tests/helpers.py` | `TEST_USER_ID`; `TEST_SECRET_KEY: Final = "test-secret-key-" + "0" * 48` (64 characters, low entropy: no PyJWT key-length warning even for HS512); `TEST_PASSWORD` (e.g. `"test-password-0000"`); `TEST_PASSWORD_HASH: Final = hash_password(TEST_PASSWORD)`, one real Argon2 hash built when the module is imported (about 33 ms per run), so every stored test user can log in; `add_client(bank, name, *, username=None)` (a unique username when none is given); `bearer(user, settings)` → headers. |
| `tests/conftest.py` | `settings` (every field explicit, see step 7); async `admin` and `customer` (Ann Smith, owner of `opened_account`); `opened_account` / `opened_other_account` create logins (`ann.smith`, `ben.jones`); `app` overrides `get_settings` too; `api` = admin client, plus `customer_api` and `anonymous_api`. |
| `tests/test_user.py` | **New.** |
| `tests/in_memory/test_in_memory_user_repository.py` | **New.** |
| `tests/in_memory/test_in_memory_unit_of_work.py` | Users staged, committed, discarded; repr. |
| `tests/test_exceptions.py`, `tests/test_package.py` | New exceptions; `__all__`. |
| `tests/test_bank.py` | Login on `create_client` (atomicity, uniqueness, race with `create_admin`); user lookups; `actor=` everywhere; ownership tests; `create_client` arranges through `add_client`; `repr(storage)` expectations gain `users=`. |
| `tests/api/test_api_settings.py`, `test_api_security.py`, `test_api_auth.py`, `test_api_me.py` | **New.** |
| `tests/api/test_api_dependencies.py` | `get_current_user`, `require_admin`, `get_settings`; the lifespan end-to-end test. |
| `tests/api/test_api_main.py` | Route table (+3), every route except login requires auth, security scheme and token URL, lifespan bootstrap, the 403 table. |
| `tests/api/test_api_errors.py` | 401 carries `WWW-Authenticate: Bearer`. |
| `tests/api/test_api_clients.py`, `test_api_accounts.py`, `test_api_transfers.py`, `test_api_admin.py` | Login fields on `POST /clients`; ownership 404s; transfer to a foreign account; `performed_by`. |
| `tests/test_account.py`, `test_statement.py`, `test_report.py`, `test_transaction.py`, `tests/in_memory/*` | `SYSTEM_USER_ID` → `TEST_USER_ID` (step 11, mechanical). |
| `docs/project/architecture.md` | Status line; package layout (`user.py` details, `in_memory/user_repository.py`, `api/paths.py`, `api/settings.py`, `api/security.py`, `routes/auth.py`, `routes/me.py`, `schemas/auth.py`, `schemas/users.py`; `API_PREFIX` now in `paths.py`); domain model details for `User`; Security section "Details (implemented, CR 11)": Q1, Q2, Q4, Q6 to Q8, Q15; exception tree; `Bank` signature and check-order paragraphs (`actor`, ownership before locking); remove "until CR 11" sentences; Key design decisions rows (split authorization, `PasswordHash` `NewType`, hashing in a thread). |
| `docs/project/api-errors.md` | Sections for `not_authenticated`, `forbidden`, `invalid_username`, `username_taken`; 401/403 in the status table; endpoint lists; the HTTP check order with 401/403; Q8's disclosure note under `account_closed` / `currency_mismatch`. |
| `docs/project/development.md` | "Configuration" section: the `BANKING_*` variables, a local `.env` (git-ignored, never committed), generating a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`, and logging in at `/docs` via **Authorize**. Placeholders only (`<your-generated-key>`). |
| `docs/python-guide/09-fastapi.md` | New **§8 Authentication and authorization**. It covers: the OAuth2 password flow; `OAuth2PasswordBearer(auto_error=False)`; JWT claims and the pinned algorithm (`alg: none`); `CurrentUserDep` / `AdminDep`; router-level `dependencies=`; authentication vs authorization; "not yours" = 404; settings with pydantic-settings and `SecretStr`; `hide_input_in_errors` vs the `FieldError` allow-list; the `call-arg` ignore vs the pydantic mypy plugin; and the dependency-before-body order, with the Spring parallel (the security filter chain runs before `@Valid`). "Running the app" becomes §9 (no links point to its anchor). §5 lifespan snippet (`API_PREFIX` from `paths.py`) and §7 fixtures updated. |
| `docs/python-guide/08-async.md` | §6: Argon2 as the real `asyncio.to_thread` example; §5: the user-creation lock (one lock for an invariant, held by every writer). |
| `docs/python-guide/06-pythonic-practices.md` | §8: `NewType` vs a `type` alias (`PasswordHash`); `SYSTEM_USER_ID` in snippets → a user ID. |
| `docs/python-guide/07-testing.md` | §8: testing a cached function through `cache_info()` instead of patching; §10 API tests: `api` / `customer_api` / `anonymous_api`, minting tokens instead of logging in, `monkeypatch.setenv` / `delenv` / `chdir` for settings; `SYSTEM_USER_ID` → `TEST_USER_ID` in snippets. |
| `docs/python-guide/04-dev-tools.md` | The one `SYSTEM_USER_ID` mention. |

`CLAUDE.md` is not edited (see "For the owner" under Risks).

## Implementation steps

> **Revision 3 changes (plan review 2), binding over the steps below where they differ:**
> - **S1:** `test_lifespan_warms_up_the_dummy_hash` starts with `_dummy_hash.cache_clear()`
>   (the cache is shared by the whole run, so without the clear the test can never fail). Add
>   mutation **K**: remove the `warm_up` call from the lifespan; that test must fail.
> - **S2:** `clean_environment` is a named, **non-autouse** fixture in `tests/conftest.py` that
>   deletes every environment variable whose upper-cased name starts with `BANKING_`
>   (pydantic-settings matches names case-insensitively). Use it in `test_api_settings.py`,
>   `test_api_dependencies.py` and `test_api_main.py` (`test_lifespan_creates_a_bank`), together
>   with `monkeypatch.chdir(tmp_path)` so no `.env` is read.
> - **Nice to know adopted:** the dummy verify runs `_dummy_hash()` inside the worker thread
>   (a small helper passed to `asyncio.to_thread`), not as an argument evaluated on the event loop.

Each step starts with the failing tests named here and ends with the full suite green:
`pytest`, `ruff check .`, `ruff format --check .` and `mypy`. The order is chosen so that no
step needs temporary code. Settings and security come before `Bank`'s login change, so
`POST /clients` hashes for real the first time it changes. The dependencies come before `Bank`'s
`actor` change, so the routes can pass a real user the moment the signatures change.

1. **Exceptions and their codes.** Tests first: `test_exceptions.py` cases for the five new
   classes (messages; no username in them). As soon as the classes exist, `test_api_errors.py`'s
   completeness, status-source and "every code documented" tests go red. Then add the classes,
   the four `ErrorCode` members, `PROBLEM_TYPES`, `DOMAIN_ERROR_CODES`, `PROBLEM_HEADERS` and the
   four `api-errors.md` sections. New test
   `test_not_authenticated_problem_has_www_authenticate_header`: a test-only route on the test
   app raises `AuthenticationError`, as the existing `internal_error` test does with its error.
2. **`User`.** `tests/test_user.py` first (see Test plan), then `user.py`; export the new names
   from `banking/__init__.py` (`test_package.py`).
3. **User storage.** `test_in_memory_user_repository.py` and the new unit-of-work tests first,
   then the Protocol, `InMemoryUserRepository`, `InMemoryStorage.users`, `apply`, the reprs and
   `uow.users`.
4. **Paths and settings.** Move `API_PREFIX` into the new `api/paths.py` and add `TOKEN_URL` (a
   pure move; the existing tests stay green). Then `test_api_settings.py` first, which uses an
   autouse fixture to isolate each test from the machine:

   ```python
   @pytest.fixture(autouse=True)
   def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
       """No exported BANKING_* variable and no developer .env may change these tests."""
       for name in ("JWT_SECRET_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD", "ACCESS_TOKEN_MINUTES"):
           monkeypatch.delenv(f"BANKING_{name}", raising=False)
       monkeypatch.chdir(tmp_path)  # env_file=".env" is relative to the working directory
   ```

   The tests set what they need with `monkeypatch.setenv` and cover:
   - the variables are read;
   - a missing secret is rejected;
   - a secret under 32 characters is rejected;
   - an admin password under 15 characters is rejected;
   - the default is 30 minutes;
   - `repr` hides both secrets;
   - the `ValidationError` text doesn't contain the rejected secret.

   Add `pydantic-settings` and run `pip-audit --skip-editable`. Then write `settings.py`, and,
   in a new `security.py`, only the `Password` type and the length constants.
5. **Security.** `test_api_security.py` first: hash and verify, the unknown-hash error, the
   token round trip, expiry, claims, the dummy-hash path, and `authenticate` against a user
   stored directly with `uow.users.add` (the same technique as `close_in_storage`; `Bank`'s user
   methods come in step 6). Add `pyjwt` and `pwdlib[argon2]`, run `pip-audit` again, then
   complete `security.py`.
6. **`Bank` users and logins, and `POST /clients`.** In `helpers.py` add `add_client`,
   `TEST_PASSWORD`, `TEST_PASSWORD_HASH` and `TEST_USER_ID`. New tests in `test_bank.py`:
   - the login is stored;
   - a taken username stores no client;
   - a crash on either write stores nothing (a crashing users fake next to the existing crashing
     fakes, one per write);
   - the concurrent same-username race with `YieldingUnitOfWork`, parametrized over
     `create_client` + `create_client`, `create_admin` + `create_client`, and
     `create_admin` + `create_admin`;
   - the name is checked before the username;
   - `create_admin`, `get_user`, `get_user_by_username` (case-insensitive; a name that breaks
     the pattern, such as the Kelvin-sign spelling, is not found).

   New API tests: login fields required, invalid username 422, duplicate username 409 with no
   client stored, and a short password giving 422 `validation_error` without echoing it. Then
   change `Bank`, `ClientCreate` and the `create_client` route (hashing through
   `asyncio.to_thread(hash_password, ...)`). Finally the pure renames: the remaining
   `bank.create_client("...")` Arrange calls become `add_client(bank, "...")`; `conftest.py`'s
   `opened_account` / `opened_other_account` get the usernames `ann.smith` / `ben.jones`; and the
   existing `POST /clients` API tests send `username` and `password`. The test count, apart from
   the new tests, doesn't change.
7. **Dependencies and fixtures.** First, `test_api_dependencies.py` on a small test-only route
   added to the `app` fixture's app. Each bad token below returns 401 `not_authenticated` with
   `WWW-Authenticate`:
   - no token, garbage, an empty string;
   - signed with another key;
   - `HS384`, signed with the right key (algorithm confusion);
   - `alg: none` (`jwt.encode(claims, None, algorithm="none")`);
   - a tampered signature (a valid token with `"!!!!"` appended);
   - expired (built with `now=FIXED_TIME`);
   - without `exp`;
   - a non-UUID `sub`;
   - an unknown user;
   - an inactive user.

   A valid token resolves the user, and `require_admin` gives a customer 403. Then add the
   `dependencies.py` additions and the `conftest.py` fixtures. `settings` passes every field
   explicitly, so neither the environment nor `.env` can change it (mypy-clean, verified in plan
   review 1):

   ```python
   @pytest.fixture
   def settings() -> Settings:
       """Test settings: every field explicit, so no environment variable or .env can change them."""
       return Settings(
           jwt_secret_key=SecretStr(TEST_SECRET_KEY),
           admin_username="admin",
           admin_password=SecretStr(TEST_PASSWORD),
           access_token_minutes=30,
       )
   ```

   The other fixtures: async `admin` and `customer`; `api` as the admin client; `customer_api`;
   `anonymous_api`; and `app`, which now also overrides `get_settings`. No production route uses
   the dependencies yet, so the existing API tests stay green whichever client they use.
8. **`Bank` ownership and `actor`, with their call sites.** Bank tests first:
   - a customer on another client's account gets `AccountNotFoundError` with the unknown-ID
     message, parametrized over deposit, withdraw, `get_account`, `statement` and the transfer
     sender, and creates no lock entry;
   - a customer can transfer *to* a foreign account;
   - `performed_by` is the actor's ID, and `open_account` records `performed_by`;
   - an admin may operate any account; an inactive actor operates nothing;
   - the `actor` type guard.

   API tests: the ownership 404s, compared with the unknown-ID body; the transfer to a foreign
   account (201, and 409 when it is closed); and `performed_by` from the token. Then change
   `Bank` (`_require_access`, `_require_accessible`, `_require_user`, the signatures) and, in
   the same step, its call sites: the money, account and statement routes take
   `user: CurrentUserDep` and pass `actor=user`; `open_account` takes `admin: AdminDep` and
   passes `performed_by=admin.id`. Pure rename in `test_bank.py`: `performed_by=SYSTEM_USER_ID`
   becomes `actor=admin` on the money methods, and `actor=admin` is added to `get_account` /
   `statement`. The existing API tests pass unchanged through the admin `api` fixture.
9. **Role guards and the new routes.** Tests first: `test_api_auth.py`, `test_api_me.py`, the
   route-table, security-scheme and token-URL tests in `test_api_main.py`,
   `test_every_route_except_login_requires_a_token`, the 403 table, and the "customer with an
   invalid body gets 403, anonymous gets 401" order. Then add `routes/auth.py`, `routes/me.py`,
   `schemas/auth.py` and `schemas/users.py`; put `dependencies=[Depends(require_admin)]` on the
   clients and admin routers; add the router-level `responses=`; and include the new routers in
   `create_app()`.
10. **Lifespan bootstrap.** Rewrite `test_get_bank_serves_the_bank_created_by_the_lifespan` as
    `test_lifespan_creates_the_admin_from_the_environment`. The lifespan tests use the same
    `delenv` / `chdir(tmp_path)` isolation as step 4 and set the `BANKING_*` variables with
    `monkeypatch.setenv`. The test then runs the lifespan by hand: log in as the admin, create a
    client, log in as that customer, deposit. Add
    `test_lifespan_without_secret_key_fails_to_start` (the variable deleted, not just unset in
    `.env`) and `test_lifespan_warms_up_the_dummy_hash` (`_dummy_hash.cache_info().currsize == 1`
    after startup), and let `test_lifespan_creates_a_bank` set the environment. Then change
    `lifespan`.
11. **Remove `SYSTEM_USER_ID`.** `grep -rn SYSTEM_USER_ID src/` now finds only the definition.
    Delete it, and in the domain and repository tests replace it with `TEST_USER_ID` from
    `helpers` (a pure rename; the test count must not change). Afterwards
    `grep -rn SYSTEM_USER_ID src tests docs/python-guide docs/project/architecture.md` comes back
    empty. Earlier feature records keep the name, because they are never rewritten.
12. **Docs**, as in Changes by file. Afterwards grep `docs/` for the old names
    (`performed_by=SYSTEM_USER_ID`, `_require_accounts_exist`, `create_client("`, `API_PREFIX`
    in `main.py` snippets) so guide snippets match the code (CR 10 lesson).
13. **Mutation checks and final checks.** Run mutations A to J (Test plan) one by one: each must
    turn the named tests red, then be reverted. Then run `pytest --cov=banking` (at least 90%;
    target 100% of the new modules), `ruff check .`, `ruff format --check .`, `mypy`,
    `mypy --no-incremental`, `pip-audit --skip-editable` and `pre-commit run --all-files`
    (gitleaks). Also grep the diff for `eyJ` (a committed JWT; gitleaks' default `jwt` rule
    blocks it), real-looking keys, `/home/` and e-mail addresses. If gitleaks flags a test
    placeholder, change the placeholder (lower its entropy), never `.gitleaks.toml`.

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| `User` with ID, username, Argon2 hash (pwdlib), role, `is_active`, client link for customers; plain passwords never stored or logged | `tests/test_user.py`: `test_customer_user_has_role_client_and_is_active`, `test_admin_user_has_no_client`, `test_users_get_distinct_ids`, `test_username_is_stored_in_lower_case`, `test_invalid_username_raises_invalid_username_error` (parametrized: too short, too long, leading `.`, space, non-ASCII `ł`, Kelvin sign, trailing newline), `test_invalid_username_message_does_not_contain_it`, `test_customer_without_client_raises_value_error`, `test_admin_with_client_raises_value_error`, `test_empty_password_hash_raises_value_error`, `test_non_string_password_hash_raises_type_error`, `test_user_repr_does_not_show_the_password_hash`, `test_user_str_shows_username_and_role`, `test_can_operate` (parametrized matrix: admin/any → True, customer/own → True, customer/foreign → False, inactive admin → False), `test_users_are_equal_only_to_themselves`. `tests/api/test_api_security.py`: `test_hash_password_returns_an_argon2id_hash` (`startswith("$argon2id$")`), `test_hash_password_never_returns_the_password`, `test_verify_password_accepts_the_right_password`, `test_verify_password_rejects_a_wrong_password`, `test_verify_password_with_unknown_hash_format_raises` (`pwdlib.exceptions.UnknownHashError`: a corrupt stored hash is a bug, not a wrong password). Never logged: `test_settings_repr_does_not_show_secrets`, `test_settings_validation_error_does_not_show_the_secret` (`test_api_settings.py`), `test_client_create_repr_does_not_show_the_password`, `test_create_client_with_short_password_returns_422_without_echoing_it` (`test_api_clients.py`). |
| `UserRepository` (async Protocol + in-memory) | `tests/in_memory/test_in_memory_user_repository.py`: `test_add_then_get_returns_a_copy`, `test_get_by_username_finds_the_user`, `test_get_unknown_user_raises_user_not_found`, `test_get_by_unknown_username_raises_user_not_found`, `test_add_same_id_twice_raises_value_error`, `test_add_taken_username_raises_username_taken` (parametrized: taken in committed data, taken in this block's staged data), `test_add_non_user_raises_type_error`, `test_changing_a_user_after_add_changes_nothing`, `test_repr_shows_counts_not_usernames`. `test_in_memory_unit_of_work.py`: `test_users_are_committed_on_normal_exit`, `test_users_are_discarded_on_error`, `test_storage_repr_counts_users`. The Protocol is checked by mypy where `InMemoryUnitOfWork.users` returns it. |
| `POST /api/v1/auth/token` returns a short-lived JWT (about 30 min, PyJWT); wrong credentials or inactive user → 401 | `tests/api/test_api_auth.py`: `test_login_returns_a_bearer_token` (200, `token_type == "bearer"`, `expires_in == 1800`, `Cache-Control: no-store`), `test_login_token_expires_after_the_configured_minutes` (decoded with `TEST_SECRET_KEY` and `algorithms=["HS256"]`, the pattern to copy, never `verify_signature=False`: `exp - iat == 1800`), `test_login_token_grants_access_to_me`, `test_login_username_is_case_insensitive`, `test_login_with_wrong_password_returns_401_not_authenticated`, `test_login_with_unknown_username_returns_the_same_401_as_a_wrong_password` (whole bodies equal), `test_login_with_malformed_username_returns_the_same_401_as_a_wrong_password` (parametrized: `""`, `"a" * 200`, `"ann smith"`, the Kelvin-sign spelling of an existing name), `test_login_of_inactive_user_returns_401_not_authenticated`, `test_login_without_password_returns_422_validation_error` (no `input` in `errors`). `test_api_security.py`: `test_access_token_round_trips_the_user_id`, `test_authenticate_returns_the_active_user`, `test_authenticate_rejects_wrong_password_unknown_user_and_inactive_user_alike` (parametrized, same message), `test_authenticate_unknown_username_verifies_against_the_dummy_hash` (see below). |
| `GET /me` and `GET /me/accounts` for the logged-in user | `tests/api/test_api_me.py`: `test_me_returns_the_customer_profile`, `test_me_returns_the_admin_profile_without_client`, `test_me_never_returns_the_password_hash` (`set(body) == {"id", "username", "role", "client_id"}`), `test_my_accounts_lists_only_my_accounts_in_opening_order`, `test_my_accounts_of_admin_is_empty`. |
| Creating a client also creates its customer login | `tests/test_bank.py`: `test_create_client_stores_the_customer_login`, `test_create_client_with_taken_username_raises_and_stores_no_client`, `test_create_client_stores_nothing_when_a_write_fails` (parametrized over the client write and the user write, with crashing fakes), `test_concurrent_user_creation_with_same_username_creates_one` (`YieldingUnitOfWork`; parametrized over client + client, admin + client and admin + admin; exactly one `UsernameTakenError`), `test_create_client_checks_name_before_username`, `test_create_admin_stores_an_admin`, `test_get_user_by_username_ignores_case`, `test_get_user_by_username_with_name_breaking_the_rules_raises_user_not_found` (parametrized: `""`, too long, space, Kelvin sign). `tests/api/test_api_clients.py`: `test_create_client_creates_a_login_that_works` (POST, then log in with the given password), `test_create_client_with_taken_username_returns_409_username_taken`, `test_create_client_with_invalid_username_returns_422_invalid_username`, `test_create_client_without_login_fields_returns_422_validation_error`. |
| Admin-only: client create/list/get/rename, open account, `/admin/*`; a customer → 403 | `tests/api/test_api_main.py` (next to the route table): `test_admin_endpoint_called_by_customer_returns_403_forbidden` (parametrized over the six admin routes), `test_admin_endpoint_called_by_customer_with_invalid_body_returns_403_not_422`. Admins succeed: the existing client and admin API tests, through the admin `api` fixture. `tests/api/test_api_dependencies.py`: `test_require_admin_rejects_a_customer_with_403_forbidden`, `test_require_admin_returns_the_admin`. |
| Customers act on their own accounts only; another customer's account → 404 `account_not_found`, identical to a non-existent one | `tests/test_bank.py`: `test_customer_operation_on_foreign_account_raises_account_not_found` (parametrized over deposit, withdraw, `get_account`, `statement`, transfer sender; message equals the unknown-ID one with the ID swapped), `test_customer_operation_on_foreign_account_creates_no_lock`, `test_customer_operation_on_own_account_succeeds`, `test_admin_may_operate_any_account`, `test_inactive_actor_operates_nothing`, `test_foreign_statement_is_not_found_before_bounds_are_checked`, `test_operation_with_non_user_actor_raises_type_error`. API: `test_customer_request_for_foreign_account_returns_the_same_404_as_an_unknown_account` (parametrized over `GET /accounts/{id}`, deposits, withdrawals, statement, transfer sender; whole problem bodies compared with the ID replaced) in `test_api_accounts.py` / `test_api_transfers.py`. |
| Customers may transfer *to* any open account | `tests/test_bank.py`: `test_customer_can_transfer_to_another_clients_account`. `tests/api/test_api_transfers.py`: `test_customer_transfer_to_foreign_account_returns_201`, `test_customer_transfer_to_foreign_closed_account_returns_409_account_closed` (pins Q8), `test_customer_transfer_to_unknown_account_returns_404_account_not_found`. |
| `performed_by` on every transaction is the user from the token | `tests/test_bank.py`: `test_deposit_records_the_actor_as_performed_by` (parametrized over deposit, withdraw), `test_transfer_records_the_actor_on_both_entries`, `test_open_account_records_performed_by_on_the_opening_deposit`. API: `test_money_operation_records_the_logged_in_user` (parametrized over deposit, withdrawal, transfer; reads the ledger through `bank.statement(..., actor=admin)`), `test_open_account_records_the_admin_on_the_opening_deposit`. Structural: step 11's empty grep for `SYSTEM_USER_ID` in `src/`. |
| First admin created at startup from env variables; JWT secret from env (never committed) | `tests/api/test_api_dependencies.py`: `test_lifespan_creates_the_admin_from_the_environment` (end to end, see step 10), `test_lifespan_without_secret_key_fails_to_start`, `test_lifespan_warms_up_the_dummy_hash`. `tests/api/test_api_settings.py`: `test_settings_read_banking_environment_variables`, `test_settings_require_the_secret_key`, `test_settings_reject_a_short_secret_key`, `test_settings_reject_a_short_admin_password`, `test_settings_default_token_lifetime_is_30_minutes`, `test_settings_passed_explicitly_ignore_the_environment` (an exported `BANKING_ACCESS_TOKEN_MINUTES=5` doesn't change an explicit 30). "Never committed": the step 13 grep and `pre-commit run --all-files`. |
| Missing/invalid/expired token → 401 problem response | `tests/api/test_api_dependencies.py`: `test_request_with_bad_token_returns_401_not_authenticated` (parametrized as in step 7: none, garbage, empty, wrong key, `HS384`, `alg-none`, `tampered-signature`, expired, no `exp`, non-UUID `sub`, unknown user, inactive user; each asserts `assert_problem(..., status=401, code="not_authenticated")` and `WWW-Authenticate: Bearer`), `test_expired_token_detail_says_expired`. `tests/api/test_api_main.py`: `test_every_route_except_login_requires_a_token` (walks the OpenAPI paths, fills path parameters with `UNKNOWN_ID`, sends no body and no token, expects 401 for all), `test_openapi_protects_every_route_except_login` (a `security` entry on each operation), `test_oauth2_token_url_is_the_login_route`, `test_api_routes_are_exactly_the_documented_endpoints` (+3 routes). |

Notes on the tests:

- **Real objects, no mocks.** Tokens for non-login tests come from `create_access_token`, and
  users from `Bank`. `TEST_PASSWORD_HASH` is the one Argon2 hash for all test users, built once
  per run when `helpers.py` is imported. It is an immutable `str`, so sharing it is safe, and
  every stored test user can log in like a real one. `monkeypatch` is used only for environment
  variables and the working directory: the thing under test *is* reading the environment.
- **The timing equaliser is tested through the real cache**, with no patching and no timing.
  `functools.cache` gives `_dummy_hash` a `cache_info()`, so the test can see that an
  unknown-username login went through it:

  ```python
  async def test_authenticate_unknown_username_verifies_against_the_dummy_hash(bank: Bank) -> None:
      before = _dummy_hash.cache_info()
      with pytest.raises(AuthenticationError):
          await authenticate(bank, "nobody", TEST_PASSWORD)
      after = _dummy_hash.cache_info()
      assert after.hits + after.misses == before.hits + before.misses + 1
  ```

  It counts hits plus misses, so it holds whether or not an earlier test (or the lifespan's
  `warm_up`) already computed the hash. The test imports a private name on purpose: it pins a
  security property that no public behaviour shows.
- **Gitleaks:** no literal JWT (`eyJ...`) in tests or docs. Tests build their tokens at runtime,
  and docs write `<token>`. Plan review 1 ran gitleaks on the planned placeholders: clean.

**Mutation checks** (step 13; each must turn at least one named test red, then be reverted):

| # | Mutation | Expected to fail |
| --- | --- | --- |
| A | `can_operate` returns `True` for every active user | foreign-account Bank and API tests |
| B | `_require_access` raises `ClientNotFoundError` instead | the "same 404" API test |
| C | `algorithms=[ALGORITHM, "HS384"]` in `decode_access_token` | the `HS384` case |
| D | drop `"exp"` from `options["require"]` | the "no `exp`" case |
| E | skip the `is_active` check in `get_current_user` | the "inactive user" case |
| F | remove `dependencies=[Depends(require_admin)]` from the clients router | the 403 table |
| G | remove `self._users_lock` from `create_client` or from `create_admin` (each separately) | the parametrized same-username race test |
| H | drop `PROBLEM_HEADERS` | the `WWW-Authenticate` assertions |
| I | ownership check moved inside the locked block | `test_customer_operation_on_foreign_account_creates_no_lock` |
| J | `authenticate` returns early (no dummy verify) for an unknown username | `test_authenticate_unknown_username_verifies_against_the_dummy_hash` |

## Standards that apply

- [06 §2 properties and plain attributes](../../../python-guide/06-pythonic-practices.md#2-getters-setters-and-property):
  `is_active` is a plain attribute until CR 14; `Final` on the identity fields.
- [06 §3 value object vs entity](../../../python-guide/06-pythonic-practices.md#3-data-classes-instead-of-boilerplate):
  `User` is an entity, a plain class with `__slots__`, like `Client`.
- [06 §7 exceptions](../../../python-guide/06-pythonic-practices.md#7-exceptions): one hierarchy,
  no builtin shadowing (`PermissionDeniedError`), messages without personal data.
- [06 §8 typing](../../../python-guide/06-pythonic-practices.md#8-typing): `NewType` for
  `PasswordHash`, `type` aliases for the dependency types, `Final`, `@override`.
- [06 §4](../../../python-guide/06-pythonic-practices.md#4-not-everything-needs-to-be-a-class):
  security is module-level functions, not an `AuthService` class; `_require_access` is a plain
  function.
- [07 §4 fixtures](../../../python-guide/07-testing.md#4-fixtures),
  [07 §6 parametrize](../../../python-guide/07-testing.md#6-parametrize-instead-of-copy-paste),
  [07 §7 fakes that force a failure](../../../python-guide/07-testing.md#7-mocks-and-test-doubles),
  [07 §8 what to test](../../../python-guide/07-testing.md#8-what-to-test-and-what-not) (the
  dummy-hash test), [07 §10 API tests](../../../python-guide/07-testing.md#10-async-tests).
- [08 §5 locks](../../../python-guide/08-async.md#5-shared-state-and-locks) (one lock per
  invariant, held by every writer, enclosing the commit),
  [08 §6 never block the loop](../../../python-guide/08-async.md#6-never-block-the-event-loop)
  (`asyncio.to_thread` for Argon2).
- [09 §2 thin routes](../../../python-guide/09-fastapi.md#2-where-the-api-sits-in-this-project),
  [09 §4 `Depends`](../../../python-guide/09-fastapi.md#4-dependency-injection-with-depends),
  [09 §5 lifespan](../../../python-guide/09-fastapi.md#5-startup-and-shutdown-lifespan),
  [09 §6 errors](../../../python-guide/09-fastapi.md#6-errors-map-domain-exceptions-to-http-in-one-place)
  (routes never raise `HTTPException`).

## Reasoning: why this approach

**Authentication versus authorization, and where each lives.** Authentication answers "who are
you?" and belongs at the edge: only the HTTP layer sees a bearer token. Authorization answers
"may you do this?", and here it comes in two kinds:

- **Role checks** depend only on the endpoint ("`/clients` is for admins"). FastAPI expresses
  that declaratively: `APIRouter(dependencies=[Depends(require_admin)])` guards every route of
  the router, including routes a later CR adds, so a new admin route can't forget the check.
  That is the "FastAPI security dependencies" learning goal, and it matches the architecture's
  "Who" column one router at a time. The Java parallel is Spring Security's
  `requestMatchers("/clients/**").hasRole("ADMIN")`. Just as Spring's filter chain runs before
  `@Valid` checks the controller argument, FastAPI resolves dependencies before it validates
  parameters and body, so a 401 or 403 comes before a 422.
- **Ownership checks** depend on the data ("does this account's `client_id` match yours?"), so
  they need the account, which `Bank` loads anyway. One module-level function, `_require_access`,
  is the only code that turns "not yours" into `AccountNotFoundError`, and all three account
  lookups use it. So "not yours" and "not found" can't drift apart, which is what the 404 rule
  needs, and there is one line to review and one target for mutations A and B. The check is
  tested without HTTP, and in the money operations it runs before the lock, so probing foreign
  IDs never grows the lock registry (CR 10's note). An API dependency that loaded the account
  first would duplicate the lookup and leave `Bank` callable without any check.

`Bank`'s admin methods don't re-check the role. The only callers are the guarded routes and the
tests, and a second check would be a rule in two places. If `Bank` ever gets another front end
(a CLI), its admin methods can take an `actor` then.

**`actor: User` instead of `performed_by: UUID`.** A UUID can record who acted, but it can't
say what they may do. Passing the `User` lets `Bank` check access and record `actor.id` from one
argument, so a route can't authorize one user and record another. The keyword is renamed because
the type changed: `performed_by=` still means "record this ID" (on `open_account`, whose caller
is already authorized), while `actor=` means "check, then record". It stays keyword-only and
required for the CR 06 reason: no default means no route can forget it. `Bank` trusts the
`actor` it is given (the API loaded it fresh for this request); it doesn't re-load it.

**The plain password never reaches the domain.** The API hashes it at the edge, and `User`
stores only a `PasswordHash`. `NewType` costs nothing at runtime (`PasswordHash("x")` *is* the
string `"x"`), but mypy treats it as a different type, so
`bank.create_client(..., password_hash=body.password)` is a type error. A `type PasswordHash = str`
alias would not help: an alias is just another name for `str`. Java would need a wrapper class
for this.

**Hashing in a thread.** Argon2 is slow and memory-hard on purpose (about 33 ms and 64 MiB with
pwdlib's defaults). On the event loop that would stall every other request for that time,
which breaks the "never block the loop" rule. `asyncio.to_thread` runs it in a worker thread,
and `argon2-cffi` releases the GIL during the computation, so other requests really do keep
running.

**Same 401 for every login failure, same timing.** An unknown, malformed or look-alike username
and a wrong password all give the same body. For unknown usernames the code verifies against a
dummy hash (FastAPI's own pattern), and the dummy hash is computed at startup, so its first use
isn't slower. Neither the message nor the response time tells an attacker which usernames
exist. The password is checked before `is_active` for the same reason. `get_user_by_username`
applies the creation pattern before lowercasing, so the name that logs in is exactly the name
that was created: one normalisation rule, one place. This is the same concern as Unicode
identifier normalisation in [PEP 3131](https://peps.python.org/pep-3131/).

**The token carries only `sub`, and the user is re-read per request.** A role claim in the token
would stay valid for 30 minutes after an admin is demoted or a client is closed (CR 14). One
in-memory read per request is cheap, and it makes deactivation immediate without the revocation
list that the CR puts out of scope. The algorithm list is pinned when decoding, because trusting
the token's own `alg` header is the classic JWT mistake; the tests name both `alg: none` and
HS384 confusion.

**Settings are read in the lifespan, not at import.** `banking.api.main` builds `app` at import
for `fastapi dev`, and `tests/conftest.py` imports it. Reading the environment there would make
every test run, and every import, need secrets. In the lifespan, a missing secret stops the
server at startup with a clear error (fail fast), and tests inject their own `Settings` through
`dependency_overrides`, exactly like `Bank`. Because values passed to `Settings(...)` have the
highest priority, a fixture that passes every field is immune to the developer's environment,
and `SecretStr(...)` at the call site shows the reader which values are secret.
pydantic-settings is what the FastAPI docs recommend, and it gives typed values, `SecretStr`
masking and `.env` support in one class. In Java this is `@ConfigurationProperties`.

**Test data fails like real data.** All stored test users share one real hash
(`TEST_PASSWORD_HASH`). A fake hash string would make `verify_password` raise
`UnknownHashError` the first time a test logged in as such a user, and the test would get a 500
that looks like a production bug. `verify_password` deliberately lets that error propagate: an
unparseable stored hash is corrupt data, not a wrong password, and returning `False` would hide
it. The cost is one Argon2 hash per test run.

**Admin-authenticated `api` fixture.** About a hundred existing API tests act as "someone who may
do everything". Making `api` the admin keeps them unchanged and puts the new behaviour into new,
explicitly named fixtures (`customer_api`, `anonymous_api`). The cost is that `api` no longer
says "admin" in its name; its docstring does.

**One lock for user creation, held by every writer.** Unique usernames are a read-check-write
across the whole user store. A lock protects an invariant, not one method, so both
`create_client` and `create_admin` hold `_users_lock` around their unit of work, including the
commit, the same pattern as the account locks. CR 14 and CR 15 can copy that rule without an
exception. User creation is rare, so serialising it costs nothing. The race test uses the
existing `YieldingUnitOfWork`, because in-memory storage never suspends: without a yield point
the test would pass with or without the lock.

**Step order.** A signature change and its callers go in one step (step 8), and everything a
step needs comes from an earlier step: settings and security before the login change, the
dependencies before the `actor` change. So every step ends with the whole suite green and no
temporary code. The renames (`add_client`, `actor=admin`, `TEST_USER_ID`) sit at the end of
their steps, kept apart from the behaviour changes, so a reviewer can skim them.

**Revision 2 note.** Plan review 1's findings were accepted in full. None changed the design.
They were a test fixture that couldn't pass mypy, test gaps, and one helper that makes "not
yours" a single code path. Where the review offered a choice (S6), option (a) was taken, a real
hash, for the "fail like real data" reason above.

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| All authorization in `Bank` (every method takes `actor`, admin methods raise `PermissionDeniedError`) | One place for every rule; `Bank` is safe for any caller | Touches all ~180 `Bank` calls in tests; 403 only after body validation; no use of router-level dependencies, the FastAPI pattern this CR is meant to teach | The API is the only front end; the role is a property of the endpoint |
| All authorization in API dependencies (an `owned_account` dependency that loads and checks) | `Bank` unchanged apart from `performed_by` | Two lookups per request; `Bank` usable without ownership checks; "not yours" and "not found" become two code paths that must be kept identical | Ownership is a data rule; the CR 10 note put it in the pre-lock lookup |
| Keep `performed_by: UUID` and add a separate `actor` | Smaller rename | Two arguments that must agree; a route could authorize one user and record another | One `actor` both checks and records |
| `create_client(name)` unchanged plus a separate `register_customer(...)` | Fewer test edits | Two ways to create a client, one without a login; easy for a route to call the wrong one | The CR ties client and login together |
| passlib (`CryptContext`) | Older, widely documented | Barely maintained; doesn't work on Python 3.13+ | pwdlib is its maintained successor and the FastAPI tutorial's choice |
| bcrypt | Common | Truncates passwords at 72 bytes; not memory-hard | Argon2id is the CR's choice and the current recommendation |
| python-jose / Authlib for JWT | More features (JWE, JWK sets) | python-jose is poorly maintained; Authlib is far bigger than one HS256 token needs | PyJWT is small, maintained, and the FastAPI tutorial's choice |
| `os.environ` and a hand-written frozen dataclass | No dependency | Hand-written parsing, validation, masking and `.env` loading | pydantic-settings does all of it in a few typed lines |
| The pydantic mypy plugin, so `Settings()` needs no ignore | No `# type: ignore` | `init_typed = false` by default loosens constructor checks on every schema | One justified ignore is the smaller change |
| Role in the JWT, no per-request user read | No storage read per request | A demotion or deactivation is ignored until the token expires | Revocation is out of scope, so immediate effect must come from the read |
| `OAuth2PasswordBearer` with `auto_error=True` | Less code | Its 401 is an `HTTPException`, reported as `http_error`, with FastAPI's text | Every 401 should be one code from one table |
| `400 invalid_grant` for a failed login (RFC 6749 §5.2) | Strict OAuth2 | The CR asks for 401; one 401 code is simpler for clients | Follow the CR; noted under Q7 |
| Hash the password inside `Bank` (inject a hasher) | `Bank` would take a plain password | Plain passwords would reach the service; a one-implementation hasher interface | Keep crypto at the edge; the domain sees only `PasswordHash` |
| Login lookup only lower-cases (no pattern check) | Simpler | Malformed names take a different path; look-alike spellings resolve to another name | One username rule for creation and lookup |
| A fake hash for test users (`FAKE_PASSWORD_HASH`) | No Argon2 cost | Logging in as such a user is a 500 (`UnknownHashError`), which looks like a production bug | One real hash per run (review 1, S6 option a) |
| Catch `PwdlibError` in `verify_password` and return `False` | A corrupt hash never gives a 500 | Hides corrupt data as "wrong password" | A data bug should be loud |
| `TOKEN_URL` in `dependencies.py` plus a test keeping it equal to `API_PREFIX` | No new module | A duplicated value, kept in step only by a test | `api/paths.py` states it once |
| Ownership check written out in each method | No helper | Three copies of the security rule | One `_require_access` |
| Keep `SYSTEM_USER_ID` | No rename in about 110 test lines | A constant that lets any code write a fake user into the ledger | The CR's goal is that every entry names the real user |
| Rename the `api` fixture to `admin_api` | Clearer names | Edits nearly every existing API test | Docstring instead; new fixtures carry explicit names |

## Risks

- **Large, mechanical test diff** (signatures, `add_client`, `actor=admin`, `TEST_USER_ID`). The
  renames are separate from the behaviour changes, with the test count checked unchanged after
  each pure rename. The reviewer can then read the new tests and skim the renames.
- **Test speed.** Each Argon2 call takes about 33 ms. One runs at `helpers.py` import, one per
  `POST /clients` API test, and one or two per login test. If the suite slows noticeably, record
  it as a follow-up (a cheaper Argon2 configuration for tests through a dependency) rather than
  weakening production parameters.
- **mypy.** `Settings()` needs one `call-arg` ignore (confirmed; self-correcting through
  `warn_unused_ignores`). The test fixture passes `SecretStr(...)` values and no `_env_file`, so
  it needs none. All three new packages ship `py.typed`.
- **The 401-before-422 order** rests on how FastAPI resolves a request: dependencies first, then
  parameter and body validation. That is current behaviour (confirmed on 0.168.0), not a
  documented guarantee, so the test that pins it makes a framework upgrade that changes it
  visible.
- **Gitleaks.** A literal JWT or a high-entropy "secret" in tests or docs blocks the commit.
  Mitigation: runtime-built tokens, low-entropy placeholders (checked clean in plan review 1),
  and `pre-commit run --all-files` in step 13. If it blocks, change the content, never the rules.
- **Brute force and login floods.** There is no rate limiting or lockout. Each Argon2 call holds
  about 64 MiB and one thread of the default executor (`min(32, cpu + 4)` threads), so many
  parallel logins compete for memory and threads with other `to_thread` work. Argon2's cost
  slows each guess, and the app runs locally. Recorded as a follow-up: rate limiting, plus an
  `asyncio.Semaphore` around hashing.
- **Username uniqueness depends on the Bank lock.** It works for one server instance only, like
  the account locks (the agreed single-instance decision). A database would add a unique index.
- **Receiver disclosure (Q8)** is a deliberate, documented trade-off. A further, theoretical
  oracle: a transfer that would push the receiver above `MAX_AMOUNT` is rejected with
  `invalid_amount`. It reveals a near-maximum receiver balance, but only to a sender who holds
  about 10^15 of that currency, because the funds check runs first.
- **Tests and the developer's environment.** Every test that reads the environment first deletes
  the `BANKING_*` variables (`monkeypatch.delenv(..., raising=False)`) and changes to `tmp_path`,
  so neither an exported variable nor a local `.env` affects it. The `settings` fixture passes
  every field to `Settings(...)`: init arguments are pydantic-settings' highest-priority source,
  so with every field given, the environment and `.env` can't change the result
  (`test_settings_passed_explicitly_ignore_the_environment` pins this).
- **For the owner (not a CR):** `CLAUDE.md`'s API conventions could gain one line ("protect routes
  with `CurrentUserDep` / router-level `require_admin`; settings come from `BANKING_*`"). This
  plan doesn't edit `CLAUDE.md`.

### Notes for later CRs (not acted on here)

- **CR 12 (idempotency):** keys are per user, and `user.id` is available as the route's
  `CurrentUserDep`. Store keys under `(user.id, key)`.
- **CR 13 (audit log):** add a required keyword-only `performed_by: UUID` to `create_client`,
  `rename_client` (and the closing methods), passed as `admin.id` from `AdminDep`. The audit
  entry is one more staged write in each method's unit of work.
- **CR 14 (closing):**
  - Closing a client disables its login (`user.is_active = False`). That needs
    `UserRepository.update` and a `users.get_by_client(client_id)` (or a scan). It takes effect
    at once, because every request re-reads the user.
  - Closing endpoints go under the guarded `/clients` and `/accounts` routers. `close_account` is
    admin-only, so it needs `AdminDep` on a router that is otherwise open to customers, and the
    403 table grows.
  - Revisit the `UserNotFoundError` → `401 not_authenticated` mapping when `get_by_client`
    arrives. If admin code ever raises it ("this client has no login"), an authenticated admin
    would get a 401; it may need its own code then.
  - Any new user write holds `_users_lock`.
- **CR 15 (hard close):** deleting the login needs a delete in `UserRepository`, which is CR 04's
  `ChainMap` tombstone problem. Decide whether a deleted username becomes free again (if so,
  under `_users_lock`).
- **Later list:** login rate limiting or lockout, with a semaphore around hashing; refresh tokens;
  password change; `WWW-Authenticate: Bearer error="invalid_token"` (RFC 6750 §3.1).

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | First draft from `request.md`, applying the CR 11 notes of CR 03 to CR 10: `performed_by` from the logged-in user (Q2), `SYSTEM_USER_ID` removed (Q3), client and login in one unit of work with fail-each-write tests, receiver disclosure decided (Q8), statements and reports guarded, `not_authenticated` / `forbidden` codes with `WWW-Authenticate`, the admin router dependency, ownership in the pre-lock lookup (Q1). Libraries checked against current sources: FastAPI's OAuth2/JWT tutorial (PyJWT, pwdlib, dummy-hash pattern), the PyJWT changelog (2.15.1 current; `sub` must be a string since 2.10; key-length warning since 2.11), OSV PYSEC-2026-4143 (PyJWT 2.13.x, fixed 2.14.0), the pwdlib README, pydantic-settings releases (2.16.x; GHSA-4xgf-cpjx-pc3j fixed in 2.14.2), and NIST SP 800-63B-4 (15-character minimum). CR 16 is dropped, so nothing is planned for a database. |
| 2 | [Plan review 1](reviews/plan-review-1.md) (approved with changes) | **M1:** the `settings` fixture passes every field explicitly, with `SecretStr(...)` and no `_env_file` (step 7 snippet); the Risks bullet explains init-argument priority; new `test_settings_passed_explicitly_ignore_the_environment`. **S1:** `TEST_SECRET_KEY` is 64 characters (no HS384/HS512 key-length warning). **S2:** `alg-none` and `tampered-signature` (plus `empty`) bad-token cases. **S3:** `get_user_by_username` applies `USERNAME_PATTERN` and only ever raises `UserNotFoundError` (Q4, Design, Reasoning); new tests for malformed and look-alike names at the `Bank` and login level. **S4:** `test_authenticate_unknown_username_verifies_against_the_dummy_hash` through `_dummy_hash.cache_info()`; mutation J; the "can't be tested" note replaced. **S5:** `create_admin` takes `_users_lock` (Design snippet, Q15); the race test is parametrized over client/admin pairs; mutation G covers both methods. **S6:** option (a): `FAKE_PASSWORD_HASH` and the session fixture are replaced by `TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)` in `helpers.py`; `verify_password` documents and propagates `UnknownHashError` (new test). **S7:** an autouse fixture deletes the `BANKING_*` variables and changes to `tmp_path` in the settings and lifespan tests. **S8:** one module-level `_require_access(actor, account)` used by `_require_accessible`, `get_account` and `statement`; mutation B targets it. **S9:** dependency notes corrected (PyJWT 2.14.0 advisories fixed in 2.15.0; pwdlib 0.4.2 current, floor `>=0.4`; all three ship `py.typed`). **Nice to know:** N1 plugin trade-off (Design, Alternatives, guide 09 §8); N2 `hide_input_in_errors` vs the `FieldError` allow-list; N3 `AfterValidator` kept, with the reason; N4 and N6 noted; N5 the expiry test decodes with the key; N7 `warm_up()` in the lifespan plus a test; N8 semaphore in the rate-limiting follow-up; N9 CR 14 note on the `UserNotFoundError` mapping; N10 `receiver_id` keyword instead of varargs; N11 username pattern built from `MIN_` / `MAX_USERNAME_LENGTH`; N12 new `api/paths.py` with `API_PREFIX` and `TOKEN_URL`; N13 the Spring filter-chain parallel in Reasoning. Design otherwise unchanged. |
| 3 | [Plan review 2](reviews/plan-review-2.md) (approved with changes) | Orchestrator edit: S1 (`cache_clear()` in the warm-up test, mutation K), S2 (named `clean_environment` fixture in `conftest.py`, prefix match on upper-cased names, used in three test files), and the dummy hash computed in the worker thread. Written as a binding note at the top of Implementation steps. No design change; no third review round. |
