"""Centralised privacy and sanitisation utilities for URLs, logs, and observations."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

_URL_PATTERN = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|session[_-]?id|cookie|set-cookie|authorization)\b"
    r"(\s*[:=]\s*)([^\s,;'\"]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-+/=]+")

_SENSITIVE_DETAIL_KEYS = {
    "password",
    "passwd",
    "secret",
    "secret_key",
    "access_key",
    "private_key",
    "api_key",
    "token",
    "access_token",
    "refresh_token",
    "cookie",
    "cookies",
    "authorization",
    "credential",
    "credentials",
    "email",
    "value",
}

_SAFE_DETAIL_KEYS = {"value_length", "session_id", "observation_id"}


def sanitise_url(url: str) -> str:
    """Return a URL with userinfo, query parameters, params, and fragments removed.

    HTTP(S) URLs retain only `scheme://host[:port]/path` so debugging remains
    useful without exposing tokens, personal data, or session identifiers.
    """
    if not url:
        return ""

    stripped = url.strip()
    if stripped.lower() == "about:blank":
        return "about:blank"

    try:
        parsed = urlparse(stripped)
    except ValueError:
        return "<invalid-url>"

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return f"<{scheme or 'unknown'}-url>"

    hostname = parsed.hostname.lower()
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"

    try:
        port = parsed.port
    except ValueError:
        return f"{scheme}://{hostname}{parsed.path or ''}"

    host_part = f"{hostname}:{port}" if port is not None else hostname
    path = parsed.path or ""
    return f"{scheme}://{host_part}{path}"


def sanitise_text(text: str) -> str:
    """Redact URL queries/fragments, secrets, tokens, and email addresses."""
    if not text:
        return ""

    cleaned = _URL_PATTERN.sub(lambda match: sanitise_url(match.group(0)), text)
    cleaned = _BEARER_PATTERN.sub(r"\1 <redacted>", cleaned)
    cleaned = _SECRET_ASSIGNMENT_PATTERN.sub(r"\1\2<redacted>", cleaned)
    cleaned = _EMAIL_PATTERN.sub("<redacted-email>", cleaned)
    return cleaned


def sanitise_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Sanitise structured log detail dictionaries recursively."""
    if not details:
        return {}

    safe: dict[str, Any] = {}
    for raw_key, raw_value in details.items():
        key = str(raw_key)
        lower_key = key.lower()

        if lower_key in _SENSITIVE_DETAIL_KEYS and lower_key not in _SAFE_DETAIL_KEYS:
            safe[key] = "<redacted>"
            continue

        if lower_key == "url" or lower_key.endswith("_url"):
            safe[key] = (
                sanitise_url(raw_value)
                if isinstance(raw_value, str)
                else "<redacted>"
            )
            continue

        safe[key] = _sanitise_value(raw_value)

    return safe


def _sanitise_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return sanitise_text(value)
    if isinstance(value, dict):
        return sanitise_details({str(k): v for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return [_sanitise_value(item) for item in value]
    return sanitise_text(str(value))
