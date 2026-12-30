"""Browser automation package built on asynchronous Playwright."""

from app.browser.actions import BrowserActions, is_url_allowed
from app.browser.engine import BrowserEngine
from app.browser.exceptions import (
    BrowserActionTimeoutError,
    BrowserEngineError,
    BrowserLaunchError,
    BrowserNavigationError,
    DisallowedOriginError,
    ElementNotFoundError,
    InvalidSessionError,
    SessionClosedError,
    StaleElementError,
)
from app.browser.observer import BrowserObserver
from app.browser.sessions import BrowserSession

__all__ = [
    "BrowserActions",
    "BrowserActionTimeoutError",
    "BrowserEngine",
    "BrowserEngineError",
    "BrowserLaunchError",
    "BrowserNavigationError",
    "BrowserObserver",
    "BrowserSession",
    "DisallowedOriginError",
    "ElementNotFoundError",
    "InvalidSessionError",
    "SessionClosedError",
    "StaleElementError",
    "is_url_allowed",
]
