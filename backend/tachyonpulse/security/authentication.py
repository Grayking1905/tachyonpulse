"""Optional shared-secret auth. The default posture is localhost binding with no token;
set TACHYONPULSE_TOKEN to require one for REST (Bearer header) and WebSocket (first message).
Tokens are never accepted in URLs and never logged."""
from __future__ import annotations

import hmac

from ..config import Settings
from ..errors import AppError


def token_valid(settings: Settings, supplied: str | None) -> bool:
    if not settings.token:
        return True
    return supplied is not None and hmac.compare_digest(supplied.encode(), settings.token.encode())


def check_authorization_header(settings: Settings, header: str | None) -> None:
    supplied = header[7:] if header and header.lower().startswith("bearer ") else None
    if not token_valid(settings, supplied):
        raise AppError("UNAUTHORIZED", "Missing or invalid token", 401)
