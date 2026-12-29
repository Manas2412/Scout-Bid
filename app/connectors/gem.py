"""GeM connector — Government e-Marketplace (bidplus.gem.gov.in).

GeM server-renders bid cards into the ``/all-bids`` HTML, so live mode loads the
page with Playwright (waiting for the cards) and parses the HTML with
``gem_parser`` — no JSON/XHR interception needed. Replay mode reads a saved
all-bids page; mock mode returns inline canned records. The connector knows
nothing about any other source.
"""

from __future__ import annotations

from typing import Any

from app.connectors.base import BaseConnector
from app.connectors.registry import ConnectorRegistry
from app.core.logging import get_logger
from app.parsers.gem_parser import parse_gem_pages

logger = get_logger(__name__)

_CARD_SELECTOR = "div.card"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@ConnectorRegistry.register("GeM")
class GemConnector(BaseConnector):
    """Discovers tenders (bids) from the Government e-Marketplace."""

    @property
    def source(self) -> str:
        return self._settings.gem_source_name

    @property
    def fixture_subdir(self) -> str:
        return "gem"

    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:
        return parse_gem_pages(
            documents, source=self.source, base_url=self._settings.gem_base_url
        )

    def _fetch_live_pages(self) -> list[Any]:
        """Load the all-bids page and return its rendered HTML."""
        return _fetch_all_bids(
            url=self._settings.gem_bids_url,
            timeout_ms=self._settings.default_timeout_seconds * 1000,
            headless=self._settings.playwright_headless,
        )

    def _tender_url(self, doc_id: str) -> str:
        return f"{self._settings.gem_base_url}/showbidDocument/{doc_id}"

    def _mock_records(self) -> list[dict[str, Any]]:
        return [
            {
                "source": self.source,
                "tender_id": "GEM/2026/B/7654321",
                "title": "Laptop (Q3)",
                "department": "Department of School Education and Literacy",
                "organisation": "Ministry of Education",
                "estimated_value": "",
                "published_date": "22-07-2026 3:00 PM",
                "closing_date": "05-08-2026 5:00 PM",
                "last_updated": "",
                "tender_url": self._tender_url("7654321"),
                "document_url": "",
            },
            {
                "source": self.source,
                "tender_id": "GEM/2026/B/7654999",
                "title": "Desktop Computer (Q2)",
                "department": "Central Board of Direct Taxes",
                "organisation": "Ministry of Finance",
                "estimated_value": "",
                "published_date": "24-07-2026 10:30 AM",
                "closing_date": "08-08-2026 4:00 PM",
                "last_updated": "",
                "tender_url": self._tender_url("7654999"),
                "document_url": "",
            },
        ]


def _fetch_all_bids(*, url: str, timeout_ms: int, headless: bool) -> list[str]:
    """Render the GeM all-bids page and return its HTML (bid cards included)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        try:
            page = browser.new_page(user_agent=_USER_AGENT)
            page.goto(url, timeout=timeout_ms, wait_until="networkidle")
            try:
                page.wait_for_selector(_CARD_SELECTOR, timeout=timeout_ms)
            except Exception as exc:  # noqa: BLE001 - return whatever rendered
                logger.warning("gem: bid cards not found", extra={"error": str(exc)})
            return [page.content()]
        finally:
            browser.close()
