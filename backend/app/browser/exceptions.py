"""Explicit exception hierarchy for the browser automation layer."""

from __future__ import annotations


class BrowserEngineError(Exception):
    """Base exception for all browser automation failures."""


class BrowserLaunchError(BrowserEngineError):
    """Raised when Playwright or Chromium fails to start."""


class BrowserNavigationError(BrowserEngineError):
    """Raised when navigating to or reloading a page fails."""


class DisallowedOriginError(BrowserNavigationError):
    """Raised when attempting to navigate to a URL outside approved origins."""


class ElementNotFoundError(BrowserEngineError):
    """Raised when no matching element exists on the page."""


class BrowserActionTimeoutError(BrowserEngineError):
    """Raised when a browser action or navigation exceeds its timeout."""


class InvalidSessionError(BrowserEngineError):
    """Raised when a referenced session ID does not exist."""


class SessionClosedError(BrowserEngineError):
    """Raised when attempting to use a session that has already been closed."""


class StaleElementError(BrowserEngineError):
    """Raised when an observation ID is invalid, expired, or from another page."""
