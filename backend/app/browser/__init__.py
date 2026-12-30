"""Browser automation package built on asynchronous Playwright."""

from app.browser.actions import BrowserActions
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
from app.browser.navigation import is_url_allowed, validate_navigation_url
from app.browser.observer import BrowserObserver, ElementRef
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
    "ElementRef",
    "InvalidSessionError",
    "SessionClosedError",
    "StaleElementError",
    "is_url_allowed",
    "validate_navigation_url",
]
