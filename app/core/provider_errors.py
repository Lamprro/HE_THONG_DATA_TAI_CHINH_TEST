"""Upstream failure -> HTTP status and a reason that never repeats transport text (URLs, tokens, bodies)."""
import json

import httpx


def upstream_status(exc: Exception) -> int:
    return 504 if isinstance(exc, (httpx.TimeoutException, TimeoutError)) else 502


def upstream_reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP_{exc.response.status_code}"
    if isinstance(exc, json.JSONDecodeError):
        return "INVALID_JSON"
    # ValueError is raised by this service's own source validation and names the rejected row.
    return str(exc) if isinstance(exc, ValueError) else type(exc).__name__
