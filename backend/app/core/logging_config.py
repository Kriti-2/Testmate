"""Standard logging setup and structured event helper for TestMate."""

from __future__ import annotations

import logging
from typing import Any


LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once with ISO timestamps and readable output."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
        root_logger.addHandler(handler)

    root_logger.setLevel(numeric_level)


def log_browser_event(
    logger: logging.Logger,
    level: int,
    *,
    session_id: str | None,
    action: str,
    status: str,
    error: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Emit a consistent, secret-free structured browser log line.

    Callers must never pass raw passwords, tokens, cookies, or sensitive values
    inside `details` or `error`.
    """
    parts = [
        f"session_id={session_id or 'none'}",
        f"action={action}",
        f"status={status}",
    ]

    if details:
        for key, value in details.items():
            parts.append(f"{key}={value!r}")

    if error:
        parts.append(f"error={error}")

    logger.log(level, " | ".join(parts))
