"""Confirm the local Playwright installation can launch Chromium.

The page under test is created in memory. This does not exercise the future
browser automation engine and does not call any external website.
"""

from playwright.async_api import async_playwright

LOCAL_PAGE = """
<html>
  <head><title>TestMate smoke</title></head>
  <body><p id="status">ok</p></body>
</html>
"""


async def test_chromium_launches_and_reads_a_local_page() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(LOCAL_PAGE)
            title = await page.title()
            status = await page.text_content("#status")
        finally:
            await browser.close()

    assert title == "TestMate smoke"
    assert status == "ok"
