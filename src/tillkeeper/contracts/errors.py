"""Error codes. Each has a fixed code, an HTTP status and a suggested next step."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from tillkeeper.contracts.types import Contract


class ErrorCode(StrEnum):
    """What went wrong. Codes never change their meaning."""

    INVALID_REQUEST = "invalid_request"
    TOO_LARGE = "too_large"
    TOO_SLOW = "too_slow"
    NOT_LOGGED_IN = "not_logged_in"
    PAYMENT_NEEDED = "payment_needed"
    NOT_ALLOWED = "not_allowed"
    NOT_FOUND = "not_found"
    RETRY_KEY_REUSED = "retry_key_reused"
    ALREADY_ANSWERED = "already_answered"
    TOO_MANY_REQUESTS = "too_many_requests"
    TOKEN_INVALID = "token_invalid"  # noqa: S105 - a code, not a secret
    TOKEN_EXPIRED = "token_expired"  # noqa: S105 - a code, not a secret
    TOKEN_USED = "token_used"  # noqa: S105 - a code, not a secret
    TOKEN_MISMATCH = "token_mismatch"  # noqa: S105 - a code, not a secret
    WRONG_OWNER = "wrong_owner"
    NOT_IN_ALLOWANCE = "not_in_allowance"
    ALLOWANCE_USED_UP = "allowance_used_up"
    INTERNAL_ERROR = "internal_error"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ErrorInfo:
    """The fixed facts about one error code."""

    status: int
    message: str
    next_step: str
    retry: bool = False


ERRORS: dict[ErrorCode, ErrorInfo] = {
    ErrorCode.INVALID_REQUEST: ErrorInfo(
        422, "The request is not in the right format.", "Fix the fields listed and send it again."
    ),
    ErrorCode.TOO_LARGE: ErrorInfo(413, "The request is too large.", "Send a smaller one."),
    ErrorCode.TOO_SLOW: ErrorInfo(
        408, "The request took too long to arrive.", "Send it again.", retry=True
    ),
    ErrorCode.NOT_LOGGED_IN: ErrorInfo(
        401, "The key is missing or not valid.", "Send a valid key in the Authorization header."
    ),
    ErrorCode.PAYMENT_NEEDED: ErrorInfo(
        402,
        "This check costs money.",
        "Pay over x402: the PAYMENT-REQUIRED header says how. Or use an agent's key.",
    ),
    ErrorCode.NOT_ALLOWED: ErrorInfo(
        403, "This key may not do that.", "Ask the owner to do it. An agent's key cannot."
    ),
    ErrorCode.NOT_FOUND: ErrorInfo(404, "Nothing has this ID.", "Check the ID."),
    ErrorCode.RETRY_KEY_REUSED: ErrorInfo(
        409,
        "This retry key was already used for a different payment.",
        "Use a new retry key for each new payment.",
    ),
    ErrorCode.ALREADY_ANSWERED: ErrorInfo(
        409, "This was already answered.", "Read the decision to see the answer."
    ),
    ErrorCode.TOO_MANY_REQUESTS: ErrorInfo(
        429, "Too many requests.", "Wait for the time in the Retry-After header.", retry=True
    ),
    ErrorCode.TOKEN_INVALID: ErrorInfo(
        403, "The approval token is not valid.", "Ask for a new check. Do not pay."
    ),
    ErrorCode.TOKEN_EXPIRED: ErrorInfo(
        403, "The approval token has expired.", "Ask for a new check. Do not pay."
    ),
    ErrorCode.TOKEN_USED: ErrorInfo(
        409, "The approval token was already used.", "Ask for a new check for a new payment."
    ),
    ErrorCode.TOKEN_MISMATCH: ErrorInfo(
        403,
        "The payment is not the one that was approved.",
        "Ask for a check of the payment you want to make.",
    ),
    ErrorCode.WRONG_OWNER: ErrorInfo(
        403,
        "This wallet belongs to another owner.",
        "Use the signer of the owner that the agent works for.",
    ),
    ErrorCode.NOT_IN_ALLOWANCE: ErrorInfo(
        403,
        "The allowance for when Tillkeeper is down does not cover this payment.",
        "Do not pay. Try again when Tillkeeper is back.",
    ),
    ErrorCode.ALLOWANCE_USED_UP: ErrorInfo(
        403,
        "The allowance for when Tillkeeper is down is used up.",
        "Do not pay. Try again when Tillkeeper is back.",
    ),
    ErrorCode.INTERNAL_ERROR: ErrorInfo(
        500, "Something went wrong on our side.", "Do not pay. Try again later.", retry=True
    ),
    ErrorCode.UNAVAILABLE: ErrorInfo(
        503, "The check is not available.", "Do not pay. Try again soon.", retry=True
    ),
}


class ErrorBody(Contract):
    """One error."""

    code: ErrorCode
    message: str
    next_step: str
    retry: bool
    fields: tuple[str, ...] = ()
    """For invalid_request: what is wrong with which field."""


class ErrorResponse(Contract):
    """The body of every reply that is not a success."""

    error: ErrorBody


class TillkeeperError(Exception):
    """Raised inside Tillkeeper. The API turns it into an ErrorResponse."""

    def __init__(self, code: ErrorCode, *fields: str) -> None:
        super().__init__(code.value)
        self.code = code
        self.fields = fields

    @property
    def status(self) -> int:
        """The HTTP status for this error."""
        return ERRORS[self.code].status

    def response(self) -> ErrorResponse:
        """Build the reply body."""
        info = ERRORS[self.code]
        return ErrorResponse(
            error=ErrorBody(
                code=self.code,
                message=info.message,
                next_step=info.next_step,
                retry=info.retry,
                fields=self.fields,
            )
        )


def not_in_format(problems: Iterable[tuple[tuple[int | str, ...], str]]) -> TillkeeperError:
    """Name each field and its problem. Never repeat the value, which may hold anything."""
    fields = [
        f"{'.'.join(map(str, place)) or 'body'}: {text.removeprefix('Value error, ')}"
        for place, text in problems
    ]
    return TillkeeperError(ErrorCode.INVALID_REQUEST, *fields)
