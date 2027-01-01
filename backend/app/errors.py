"""Domain exceptions. Routers translate these into HTTP responses in one place (main.py)."""


class VerityError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(VerityError):
    status_code = 404
    code = "not_found"


class ConflictError(VerityError):
    status_code = 409
    code = "conflict"


class ValidationFailed(VerityError):
    status_code = 422
    code = "validation_error"


class PayloadTooLarge(VerityError):
    status_code = 413
    code = "payload_too_large"


class ParsingError(VerityError):
    """A document could not be parsed into text (corrupt, encrypted, scanned, empty)."""
    status_code = 422
    code = "parsing_error"


class LLMError(VerityError):
    """The upstream language model failed (network, quota, auth, bad request)."""
    status_code = 502
    code = "llm_error"


class AuthError(VerityError):
    """Missing, invalid or expired credentials."""
    status_code = 401
    code = "unauthorized"


class ForbiddenError(VerityError):
    """Authenticated, but the role is not allowed to do this."""
    status_code = 403
    code = "forbidden"


class RateLimited(VerityError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))
