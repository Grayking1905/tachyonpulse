"""Stable application error codes. Raw privileged stderr is never sent to clients."""
from __future__ import annotations


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, *, detail: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        # `detail` is logged server-side only.
        self.detail = detail


class InvalidRequest(AppError):
    def __init__(self, message: str):
        super().__init__("INVALID_REQUEST", message, 422)


class NotFound(AppError):
    def __init__(self, what: str):
        super().__init__("NOT_FOUND", f"{what} not found", 404)


class Conflict(AppError):
    def __init__(self, code: str, message: str):
        super().__init__(code, message, 409)


class CaptureError(AppError):
    """Raised by samplers. Codes: ATTACH_DENIED, TARGET_NOT_FOUND, TARGET_EXITED,
    INCOMPATIBLE_RUNTIME, SAMPLER_UNAVAILABLE, CAPTURE_TIMEOUT, CAPTURE_FAILED,
    EMPTY_CAPTURE, PARSE_ERROR."""

    def __init__(self, code: str, message: str, *, detail: str | None = None):
        super().__init__(code, message, 502, detail=detail)
