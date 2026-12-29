"""Playwright fetch helper (live mode only).

A thin wrapper around Playwright's sync API for fetching rendered HTML. Used by
connectors in ``live`` mode; ``mock`` and ``replay`` modes never call it, so
tests run without a browser. Portal-specific pagination and XHR interception
live in the individual connectors — this helper just renders a URL to HTML.
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def fetch_pages(*, url: str, max_pages: int, settings: Settings) -> list[str]:
    """Return rendered HTML for ``url``.

    Phase 1 live mode fetches the first listing page only; multi-page pagination
    is portal-specific and deferred (``max_pages`` is accepted for forward
    compatibility and logged when it exceeds what is fetched).
    """
    if max_pages > 1:
        logger.info(
            "live pagination not implemented; fetching first page only",
            extra={"url": url, "requested_pages": max_pages},
        )
    html = _render(url, settings)
    return [html] if html else []


def _render(url: str, settings: Settings) -> str:
    """Render a single URL to HTML using Playwright's sync API."""
    # Imported lazily so mock/replay modes need no Playwright runtime.
    from playwright.sync_api import sync_playwright

    timeout_ms = settings.default_timeout_seconds * 1000
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=settings.playwright_headless)
        try:
            page = browser.new_page()
            page.goto(url, timeout=timeout_ms, wait_until="networkidle")
            return page.content()
        finally:
            browser.close()
