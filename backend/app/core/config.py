"""Environment-backed configuration for the TestMate browser engine."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_ALLOWED_ORIGINS = ("http://127.0.0.1", "http://localhost")


class ConfigurationError(ValueError):
    """Raised when a required environment configuration value is invalid."""


@dataclass(frozen=True)
class BrowserSettings:
    """Immutable settings controlling Chromium, timeouts, and safety rules."""

    headless: bool = True
    browser_timeout: int = 10_000
    navigation_timeout: int = 30_000
    viewport_width: int = 1280
    viewport_height: int = 720
    screenshot_directory: Path = BACKEND_DIR / "screenshots"
    allowed_test_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    log_level: str = "INFO"


def _parse_bool(name: str, raw_value: str | None, default: bool) -> bool:
    if raw_value is None or raw_value.strip() == "":
        return default

    normalised = raw_value.strip().lower()
    if normalised in {"true", "1", "yes", "on"}:
        return True
    if normalised in {"false", "0", "no", "off"}:
        return False

    raise ConfigurationError(
        f"Invalid boolean value for {name}: {raw_value!r}. "
        "Expected true/false, 1/0, yes/no, or on/off."
    )


def _parse_positive_int(name: str, raw_value: str | None, default: int) -> int:
    if raw_value is None or raw_value.strip() == "":
        return default

    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(
            f"Invalid integer value for {name}: {raw_value!r}."
        ) from exc

    if parsed <= 0:
        raise ConfigurationError(
            f"{name} must be a positive integer, got {parsed}."
        )

    return parsed


def _validate_and_normalise_origin(raw_origin: str) -> str:
    cleaned = raw_origin.strip().rstrip("/")
    parsed = urlparse(cleaned)

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError(
            f"Invalid origin in ALLOWED_TEST_ORIGINS: {cleaned!r}. "
            "Origins must be in scheme://host[:port] format using http or https."
        )

    if parsed.username is not None or parsed.password is not None:
        raise ConfigurationError(
            "Origins in ALLOWED_TEST_ORIGINS must not include credentials."
        )

    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        raise ConfigurationError(
            f"Invalid origin in ALLOWED_TEST_ORIGINS: {cleaned!r}. "
            "Do not include paths, query parameters, or fragments."
        )

    try:
        port = parsed.port
    except ValueError as exc:
        raise ConfigurationError(
            f"Invalid port in ALLOWED_TEST_ORIGINS origin: {cleaned!r}."
        ) from exc

    if port is not None and not (1 <= port <= 65535):
        raise ConfigurationError(
            f"Port out of range in ALLOWED_TEST_ORIGINS origin: {cleaned!r}."
        )

    hostname = parsed.hostname.lower()
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"

    return f"{scheme}://{hostname}:{port}" if port is not None else f"{scheme}://{hostname}"


def _parse_origins(raw_value: str | None) -> tuple[str, ...]:
    if raw_value is None or raw_value.strip() == "":
        return DEFAULT_ALLOWED_ORIGINS

    origins: list[str] = []
    for item in raw_value.split(","):
        if item.strip():
            origins.append(_validate_and_normalise_origin(item))

    if not origins:
        raise ConfigurationError(
            "ALLOWED_TEST_ORIGINS must contain at least one valid origin."
        )

    return tuple(origins)


def _resolve_screenshot_dir(raw_value: str | None) -> Path:
    if raw_value is None or raw_value.strip() == "":
        return BACKEND_DIR / "screenshots"

    path = Path(raw_value.strip())
    if path.is_absolute():
        return path
    return (BACKEND_DIR / path).resolve()


def load_settings(env_file: Path | None = None) -> BrowserSettings:
    """Load browser settings from environment variables and an optional .env file.

    Existing OS environment variables take precedence over values in `.env`.
    """
    target_env = env_file if env_file is not None else BACKEND_DIR / ".env"
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    headless = _parse_bool("HEADLESS", os.getenv("HEADLESS"), default=True)
    browser_timeout = _parse_positive_int(
        "BROWSER_TIMEOUT", os.getenv("BROWSER_TIMEOUT"), default=10_000
    )
    navigation_timeout = _parse_positive_int(
        "NAVIGATION_TIMEOUT", os.getenv("NAVIGATION_TIMEOUT"), default=30_000
    )
    viewport_width = _parse_positive_int(
        "VIEWPORT_WIDTH", os.getenv("VIEWPORT_WIDTH"), default=1280
    )
    viewport_height = _parse_positive_int(
        "VIEWPORT_HEIGHT", os.getenv("VIEWPORT_HEIGHT"), default=720
    )
    screenshot_directory = _resolve_screenshot_dir(
        os.getenv("SCREENSHOT_DIRECTORY")
    )
    allowed_test_origins = _parse_origins(os.getenv("ALLOWED_TEST_ORIGINS"))
    log_level = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()

    return BrowserSettings(
        headless=headless,
        browser_timeout=browser_timeout,
        navigation_timeout=navigation_timeout,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        screenshot_directory=screenshot_directory,
        allowed_test_origins=allowed_test_origins,
        log_level=log_level,
    )
