"""Standard logging setup and structured, sanitised event helper."""

from __future__ import annotations

import logging
from typing import Any

from app.core.privacy import sanitise_details, sanitise_text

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
    """Emit a consistent, privacy-safe structured browser log line."""
    parts = [
        f"session_id={session_id or 'none'}",
        f"action={action}",
        f"status={status}",
    ]

    for key, value in sanitise_details(details).items():
        parts.append(f"{key}={value!r}")

    if error:
        parts.append(f"error={sanitise_text(error)}")

    logger.log(level, " | ".join(parts))
