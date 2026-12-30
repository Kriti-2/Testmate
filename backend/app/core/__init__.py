"""Core configuration, logging, and privacy helpers for TestMate."""

from app.core.config import (
    BACKEND_DIR,
    DEFAULT_ALLOWED_ORIGINS,
    BrowserSettings,
    ConfigurationError,
    load_settings,
)
from app.core.logging_config import configure_logging, log_browser_event
from app.core.privacy import sanitise_details, sanitise_text, sanitise_url

__all__ = [
    "BACKEND_DIR",
    "BrowserSettings",
    "ConfigurationError",
    "DEFAULT_ALLOWED_ORIGINS",
    "configure_logging",
    "load_settings",
    "log_browser_event",
    "sanitise_details",
    "sanitise_text",
    "sanitise_url",
]
