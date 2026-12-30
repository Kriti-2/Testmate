"""Tests for BrowserActions against the local synthetic demo application."""

from __future__ import annotations

import logging

import pytest
from playwright.async_api import Page

from app.browser import (
    BrowserActions,
    BrowserEngine,
    DisallowedOriginError,
    ElementNotFoundError,
    SessionClosedError,
)
from app.core import BrowserSettings


async def _login_demo_app(
    session_page: Page, actions: BrowserActions, demo_server_url: str
) -> None:
    await actions.navigate(f"{demo_server_url}/index.html")
    await actions.fill(session_page.get_by_label("Email"), "tester@example.com")
    await actions.fill(
        session_page.get_by_label("Password"), "demo-pass-123", sensitive=True
    )
    await actions.click('role=button[name="Login"]')
    await actions.wait_for_element('[data-testid="welcome-text"]')


async def test_disallowed_origin_is_blocked(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
) -> None:
    session = await browser_engine.create_session()
    actions = BrowserActions(session, browser_settings)

    with pytest.raises(DisallowedOriginError):
        await actions.navigate("https://example.com")


async def test_login_validation_and_secret_free_logging(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = await browser_engine.create_session()
    actions = BrowserActions(session, browser_settings)
    caplog.set_level(logging.INFO)

    await actions.navigate(f"{demo_server_url}/index.html")
    await actions.click('role=button[name="Login"]')
    error_text = await actions.get_text('[role="alert"]')
    assert "required" in error_text.lower()

    secret_password = "wrong-secret-password-999"
    await actions.fill(session.page.get_by_label("Email"), "tester@example.com")
    await actions.fill(
        session.page.get_by_label("Password"), secret_password, sensitive=True
    )
    await actions.click('role=button[name="Login"]')
    invalid_text = await actions.get_text('[role="alert"]')
    assert "invalid" in invalid_text.lower()

    assert secret_password not in caplog.text
    assert session.session_id in caplog.text
    assert "action=fill" in caplog.text


async def test_dashboard_interactions_dropdown_checkbox_form_and_dynamic(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    actions = BrowserActions(session, browser_settings)
    await _login_demo_app(session.page, actions, demo_server_url)

    assert await actions.get_title() == "TestMate Demo Dashboard"
    assert demo_server_url in await actions.get_url()

    # Dropdown selection.
    selected = await actions.select_option(
        '[data-testid="environment-select"]', label="Staging"
    )
    assert selected == ["staging"]

    # Checkbox check and uncheck.
    checkbox = session.page.get_by_label("Enable failure alerts")
    await actions.check(checkbox)
    assert await checkbox.is_checked() is True
    await actions.uncheck(checkbox)
    assert await checkbox.is_checked() is False
    await actions.check(checkbox)

    # Fill, clear, and fill search field, then submit form via button click.
    search = session.page.get_by_label("Search Scenarios")
    await actions.fill(search, "temporary text")
    await actions.clear(search)
    await actions.fill(search, "checkout flow")
    await actions.press_key("Tab", target=search)
    await actions.click('role=button[name="Submit Preferences"]')

    result_text = await actions.get_text('[data-testid="form-result"]')
    assert "env=staging" in result_text
    assert "alerts=enabled" in result_text
    assert "search=checkout flow" in result_text

    # Dynamic element appears asynchronously after clicking Load Status.
    assert await actions.is_visible('[data-testid="dynamic-status"]') is False
    await actions.click('role=button[name="Load Status"]')
    await actions.wait_for_element('[data-testid="dynamic-status"]')
    status_text = await actions.get_text('[data-testid="dynamic-status"]')
    assert "Dynamic check completed" in status_text

    # Hover shows tooltip; scroll works cleanly.
    await actions.hover('[data-testid="hover-target"]')
    assert await actions.is_visible('[role="tooltip"]') is True
    await actions.scroll(delta_y=400)


async def test_navigation_history_and_screenshot(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    actions = BrowserActions(session, browser_settings)

    await actions.navigate(f"{demo_server_url}/index.html")
    await actions.click('role=link[name="Testing Help"]')
    await actions.wait_for_element('role=heading[name="Testing Help"]')
    assert (await actions.get_url()).endswith("/help.html")

    await actions.go_back()
    assert (await actions.get_url()).endswith("/index.html")

    await actions.go_forward()
    assert (await actions.get_url()).endswith("/help.html")

    screenshot_path = await actions.take_screenshot("help-page.png")
    assert screenshot_path.is_file()
    assert screenshot_path.stat().st_size > 0
    assert screenshot_path.parent == browser_settings.screenshot_directory.resolve()

    with pytest.raises(ValueError, match="directory traversal"):
        await actions.take_screenshot("../escape.png")


async def test_timeout_and_closed_session_errors(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    actions = BrowserActions(session, browser_settings)
    await actions.navigate(f"{demo_server_url}/index.html")

    with pytest.raises(ElementNotFoundError):
        await actions.click("#element-that-does-not-exist", timeout=300)

    await browser_engine.close_session(session.session_id)
    with pytest.raises(SessionClosedError):
        await actions.get_title()
