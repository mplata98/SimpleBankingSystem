"""The Idempotency-Key request header of the money routes (CR 12).

The header is only declared and validated here. Bank does the checking and remembering, in the
same unit of work as the money movement (see docs/project/architecture.md): a middleware or a
separate store here couldn't store the record together with the money, and a middleware runs
before authentication, so it wouldn't know whose key it is.
"""

from typing import Annotated, Final

from fastapi import Header

from banking.idempotency import IDEMPOTENCY_KEY_PATTERN, MAX_IDEMPOTENCY_KEY_LENGTH

IDEMPOTENCY_KEY_HEADER: Final = "Idempotency-Key"

type IdempotencyKeyHeader = Annotated[
    str,
    Header(
        # The alias makes /docs show the header as clients write it. Lookup stays
        # case-insensitive; validation errors name it as loc ["header", "Idempotency-Key"].
        alias=IDEMPOTENCY_KEY_HEADER,
        # Pydantic's pattern is a search (the Rust regex engine has no fullmatch): anchor it.
        pattern=f"^{IDEMPOTENCY_KEY_PATTERN.pattern}$",
        max_length=MAX_IDEMPOTENCY_KEY_LENGTH,  # checked first: the clearer message
        description=(
            "Required. A unique value per operation (a UUID is recommended), 1 to 255 visible "
            "ASCII characters; don't put personal data in it. Retrying with the same key and "
            "body returns the original response; keys are per user and remembered for 24 hours."
        ),
    ),
]
"""A route parameter ``idempotency_key: IdempotencyKeyHeader`` reads the required header."""
