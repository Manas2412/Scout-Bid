"""CPPP connector — Central Public Procurement Portal (eprocure.gov.in).

Live strategy: load the homepage, read the real "Latest Tenders" box, follow
each tender's detail link (within one Playwright session), and parse the detail
page for full metadata. The dojo-rendered full-list page is not reliably
scrapable, so this homepage→detail route is used.

Documents flow as ``{"html": ..., "url": ...}`` mappings so the tender's detail
URL becomes its ``tender_url``. Mock mode returns inline canned records; replay
mode reads saved detail pages under ``tests/fixtures/cppp/detail/``.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from app.connectors.base import BaseConnector
from app.connectors.registry import ConnectorRegistry
from app.core.logging import get_logger
from app.parsers.cppp_parser import parse_cppp_pages, stable_detail_url

logger = get_logger(__name__)

# Homepage tender links: DirectLink components carrying an encrypted "sp=" token.
_TENDER_LINK_MARKER = "%24DirectLink&"
_TENDER_LINK_TOKEN = "sp="


@ConnectorRegistry.register("CPPP")
class CpppConnector(BaseConnector):
    """Discovers tenders from the Central Public Procurement Portal."""

    @property
    def source(self) -> str:
        return self._settings.cppp_source_name

    @property
    def fixture_subdir(self) -> str:
        return "cppp"

    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:
        return parse_cppp_pages(
            documents,
            source=self.source,
            base_url=self._settings.cppp_base_url,
            detail_url_template=self._settings.cppp_tender_detail_url_template,
        )

    def _fetch_live_pages(self) -> list[Any]:
        """Homepage → collect tender detail links → fetch each detail page."""
        limit = max(1, self._settings.cppp_max_pages) * 10
        return _crawl_detail_pages(
            base_url=self._settings.cppp_base_url,
            home_url=self._settings.cppp_tenders_url,
            limit=limit,
            timeout_ms=self._settings.default_timeout_seconds * 1000,
            headless=self._settings.playwright_headless,
        )

    def _load_replay_pages(self) -> list[dict[str, Any]]:
        """Read saved detail pages from ``<fixtures>/cppp/detail/*.html``."""
        detail_dir = self._fixture_dir() / "detail"
        if not detail_dir.exists():
            logger.warning("cppp: no replay fixtures", extra={"dir": str(detail_dir)})
            return []
        base = self._settings.cppp_base_url
        return [
            {"html": path.read_text(encoding="utf-8"), "url": f"{base}/{path.name}"}
            for path in sorted(detail_dir.glob("*.html"))
        ]

    def _detail_url(self, tender_id: str) -> str:
        """The stable, identifier-based detail URL for a tender (D31)."""
        return stable_detail_url(
            tender_id,
            template=self._settings.cppp_tender_detail_url_template,
            fallback=self._settings.cppp_base_url,
        )

    def _mock_records(self) -> list[dict[str, Any]]:
        return [
            {
                "source": self.source,
                "tender_id": "2026_MoD_678901_1",
                "title": "Supply of Office Furniture for Ordnance Factory",
                "department": "Ordnance Factory Board",
                "organisation": "Ministry of Defence",
                "estimated_value": "4500000",
                "published_date": "25-Jul-2026 03:00 PM",
                "closing_date": "10-Aug-2026 05:00 PM",
                "last_updated": "",
                "tender_url": self._detail_url("2026_MoD_678901_1"),
                "document_url": "",
            },
            {
                "source": self.source,
                "tender_id": "2026_MoRTH_112233_1",
                "title": "Construction of Highway Section NH-44",
                "department": "National Highways Authority of India",
                "organisation": "Ministry of Road Transport and Highways",
                "estimated_value": "125000000",
                "published_date": "20-Jul-2026 11:00 AM",
                "closing_date": "05-Aug-2026 04:00 PM",
                "last_updated": "",
                "tender_url": self._detail_url("2026_MoRTH_112233_1"),
                "document_url": "",
            },
        ]


def _crawl_detail_pages(
    *, base_url: str, home_url: str, limit: int, timeout_ms: int, headless: bool
) -> list[dict[str, str]]:
    """Load the homepage, gather tender detail links, and fetch each page."""
    from bs4 import BeautifulSoup
    from playwright.sync_api import sync_playwright

    documents: list[dict[str, str]] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        try:
            page = browser.new_page()
            page.goto(home_url, timeout=timeout_ms, wait_until="networkidle")
            soup = BeautifulSoup(page.content(), "lxml")
            urls = _tender_detail_urls(soup, base_url, limit)
            logger.info("cppp: detail links found", extra={"count": len(urls)})
            for url in urls:
                try:
                    page.goto(url, timeout=timeout_ms, wait_until="networkidle")
                    documents.append({"html": page.content(), "url": url})
                except Exception as exc:  # noqa: BLE001 - skip a bad detail page
                    logger.warning(
                        "cppp: detail fetch failed", extra={"error": str(exc)}
                    )
        finally:
            browser.close()
    return documents


def _tender_detail_urls(soup: Any, base_url: str, limit: int) -> list[str]:
    """Extract numbered 'Latest Tenders' detail links from the homepage."""
    urls: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if _TENDER_LINK_MARKER not in href or _TENDER_LINK_TOKEN not in href:
            continue
        label = anchor.get_text(strip=True)[:2].strip().rstrip(".")
        if not label.isdigit():  # numbered rows are the tender list items
            continue
        urls.append(urljoin(base_url, href))
        if len(urls) >= limit:
            break
    return urls
