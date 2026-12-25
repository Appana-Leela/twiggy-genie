"""Domain exception hierarchy mapped cleanly to HTTP status codes."""


class DomainError(Exception):
    """Base domain error."""

    def __init__(self, message: str, *, code: str = "DOMAIN_ERROR", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class AuthenticationError(DomainError):
    def __init__(self, message: str = "Authentication required.", *, code: str = "UNAUTHORIZED") -> None:
        super().__init__(message, code=code, status_code=401)


class ForbiddenError(DomainError):
    def __init__(self, message: str = "Access denied.", *, code: str = "FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(DomainError):
    def __init__(self, message: str = "Resource not found.", *, code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=404)


class ConflictError(DomainError):
    def __init__(self, message: str = "Conflict.", *, code: str = "CONFLICT") -> None:
        super().__init__(message, code=code, status_code=409)


class GoneError(DomainError):
    def __init__(self, message: str = "Resource expired.", *, code: str = "EXPIRED") -> None:
        super().__init__(message, code=code, status_code=410)


class SafetyViolationError(DomainError):
    def __init__(
        self, message: str, *, code: str = "SAFETY_VIOLATION", status_code: int = 422
    ) -> None:
        super().__init__(message, code=code, status_code=status_code)


class RateLimitError(DomainError):
    def __init__(self, message: str = "Too many requests.", *, code: str = "RATE_LIMITED") -> None:
        super().__init__(message, code=code, status_code=429)
