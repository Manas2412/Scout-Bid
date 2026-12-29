"""CPPP parser.

The Central Public Procurement Portal (eprocure.gov.in) lists tenders on its
homepage "Latest Tenders" box, each linking to a **detail page** that carries
full metadata as label/value rows (Tender ID, Organisation Chain, Published
Date, Bid Submission End Date, Tender Value…). This module parses those detail
pages. The full-list page renders via an old dojo framework and is not reliably
scrapable, so the homepage + detail-page route is used instead.

Each "document" handed to the parser is a ``{"html": ..., "url": ...}`` mapping.
The crawl ``url`` is the ephemeral ``$DirectLink…sp=<token>`` session link used to
reach the page; it expires quickly, so the **persisted** ``tender_url`` is instead
a **stable, identifier-based** URL built from the tender's own Tender ID via a
configurable template (DECISIONS D31). The crawl URL is kept only as a fallback
when a page yields no Tender ID.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from bs4 import BeautifulSoup

from app.core.logging import get_logger

logger = get_logger(__name__)

_ORG_SEPARATOR = "||"

# Detail-page field labels → our schema keys. Matched by normalized prefix so
# minor label variations (e.g. "Tender Value in ₹") still resolve.
_LABELS = {
    "tender_id": "Tender ID",
    "title": "Work Description",
    "published_date": "Published Date",
    "closing_date": "Bid Submission End Date",
    "estimated_value": "Tender Value",
    "organisation_chain": "Organisation Chain",
}


def parse_cppp_pages(
    documents: list[dict[str, Any]],
    *,
    source: str,
    base_url: str,
    detail_url_template: str = "",
) -> list[dict[str, Any]]:
    """Parse CPPP detail-page documents into raw tender dicts.

    ``detail_url_template`` (with a ``{tender_id}`` placeholder) yields the stable
    ``tender_url``; when empty, or when a page has no Tender ID, the crawl ``url``
    is used as a fallback.
    """
    records: list[dict[str, Any]] = []
    for doc in documents:
        record = _parse_detail(
            doc.get("html", ""),
            source=source,
            crawl_url=doc.get("url", base_url),
            detail_url_template=detail_url_template,
        )
        if record is not None:
            records.append(record)
    return records


def stable_detail_url(tender_id: str, *, template: str, fallback: str) -> str:
    """Build a stable per-tender detail URL from the Tender ID.

    Returns ``template`` with the URL-encoded ``tender_id`` substituted. Falls back
    to ``fallback`` (the ephemeral crawl URL) when there is no Tender ID or the
    template is unusable — a stable URL is preferred but never fabricated from an
    empty id.
    """
    if not tender_id or not template:
        return fallback
    try:
        return template.format(tender_id=quote(tender_id, safe=""))
    except (KeyError, IndexError, ValueError):
        logger.warning("cppp: bad detail url template", extra={"template": template})
        return fallback


def _parse_detail(
    html: str, *, source: str, crawl_url: str, detail_url_template: str
) -> dict[str, Any] | None:
    soup = BeautifulSoup(html, "lxml")

    def value_for(label: str) -> str:
        return _value_for_label(soup, label)

    tender_id = value_for(_LABELS["tender_id"])
    title = value_for(_LABELS["title"])
    if not tender_id and not title:
        logger.warning("cppp: detail page had no tender fields")
        return None

    organisation, department = _split_org_chain(
        value_for(_LABELS["organisation_chain"])
    )
    return {
        "source": source,
        "tender_id": tender_id,
        "title": title,
        "department": department,
        "organisation": organisation,
        "estimated_value": value_for(_LABELS["estimated_value"]),
        "published_date": value_for(_LABELS["published_date"]),
        "closing_date": value_for(_LABELS["closing_date"]),
        "last_updated": "",
        # Persist the stable, identifier-based URL — never the ephemeral session
        # link (D31). Fall back to the crawl URL only when there is no Tender ID.
        "tender_url": stable_detail_url(
            tender_id, template=detail_url_template, fallback=crawl_url
        ),
        "document_url": "",
    }


def _value_for_label(soup: BeautifulSoup, label: str) -> str:
    """Return the value cell adjacent to the cell whose text starts with label.

    CPPP detail pages lay fields out as ``<td>Label</td><td>Value</td>``.
    """
    for cell in soup.find_all(["td", "th"]):
        text = cell.get_text(" ", strip=True)
        if text.startswith(label):
            sibling = cell.find_next_sibling(["td", "th"])
            if sibling is not None:
                return sibling.get_text(" ", strip=True)
    return ""


def _split_org_chain(chain: str) -> tuple[str, str]:
    """Return (organisation, department) from a ``||``-separated org chain."""
    parts = [p.strip() for p in chain.split(_ORG_SEPARATOR) if p.strip()]
    if not parts:
        return "", ""
    organisation = parts[0]
    department = parts[-1] if len(parts) > 1 else ""
    return organisation, department
