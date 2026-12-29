"""GeM parser.

The Government e-Marketplace bids page (``bidplus.gem.gov.in/all-bids``) is a
JavaScript app, but it **server-renders the bid cards into the initial HTML**
(``div.card`` blocks). Each card carries the bid number (with a detail link),
items, department/ministry, and start/end dates as label/value rows. This module
parses those cards. If GeM changes its card markup, only this file changes.

Title robustness (Phase 1 fix): GeM clips the visible "Items" text ("Cyber
Security Audit - Securit…"), which starves title-based classification. We capture
the **full** item title — preferring an untruncated ``title`` / ``aria-label`` /
``data-*`` attribute over the clipped text node — and parse UTF-8 correctly so
Unicode item names are not mojibaked. If the listing HTML genuinely lacks the
full title, an optional ``document_resolver`` lets the caller supply the tender's
already-ingested bid-document text, from which we extract *only* the item /
work-description field (never the whole PDF or its boilerplate).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.core.logging import get_logger

logger = get_logger(__name__)

_CARD_SELECTOR = "div.card"
_BID_LINK_MARKER = "showbidDocument"

# Labels rendered inside each card (each on its own line, value follows).
_LABELS = (
    "Bid No.:",
    "RA NO:",
    "View Corrigendum/Representation",
    "Items:",
    "Quantity:",
    "Department Name And Address:",
    "Start Date:",
    "End Date:",
)

# Attributes that commonly hold the full (untruncated) item title on GeM cards.
_TITLE_ATTRS = (
    "title",
    "aria-label",
    "data-original-title",
    "data-content",
    "data-title",
)

# Resolver: given a tender_id, return the tender's ingested bid-document text
# (or "" if unavailable). Supplied by a caller that has the document.
DocumentResolver = Callable[[str], str]

_WHITESPACE_RE = re.compile(r"\s+")
_ELLIPSIS = ("…", "...", "..")
_MOJIBAKE_RE = re.compile(r"�|\?\s*\?\s*\?")

# Labels inside a GeM bid document that carry the item / work description.
_DOC_ITEM_LABELS = r"item category|boq title|bid title|work description|items?|title"
_DOC_ITEM_LABEL_RE = re.compile(
    rf"^\s*(?:{_DOC_ITEM_LABELS})\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_DOC_ITEM_BARE_LABEL_RE = re.compile(
    rf"^\s*(?:{_DOC_ITEM_LABELS})\s*[:\-]?\s*$",
    re.IGNORECASE,
)
_MAX_TITLE_CHARS = 512


def parse_gem_pages(
    pages: list[Any],
    *,
    source: str,
    base_url: str,
    document_resolver: DocumentResolver | None = None,
) -> list[dict[str, Any]]:
    """Parse GeM all-bids HTML pages into raw tender dicts.

    ``pages`` may be ``str`` or ``bytes``; bytes are decoded as UTF-8 so Unicode
    item names survive. ``document_resolver`` is an optional per-tender fallback
    for full titles (see module docstring).
    """
    records: list[dict[str, Any]] = []
    for page in pages:
        soup = _to_soup(page)
        for card in soup.select(_CARD_SELECTOR):
            record = _parse_card(
                card,
                source=source,
                base_url=base_url,
                document_resolver=document_resolver,
            )
            if record is not None:
                records.append(record)
    return records


def _to_soup(page: Any) -> BeautifulSoup:
    """Build a UTF-8-correct soup from ``str`` or ``bytes`` markup."""
    if isinstance(page, bytes):
        # Force UTF-8 so lxml does not mis-sniff the encoding and mojibake text.
        return BeautifulSoup(page, "lxml", from_encoding="utf-8")
    return BeautifulSoup(page, "lxml")


def _parse_card(
    card: Tag,
    *,
    source: str,
    base_url: str,
    document_resolver: DocumentResolver | None,
) -> dict[str, Any] | None:
    fields = _label_values(card)

    bid_link = card.find("a", href=lambda h: bool(h) and _BID_LINK_MARKER in h)
    tender_id = (
        bid_link.get_text(strip=True) if bid_link else _joined(fields.get("Bid No.:"))
    )
    if not tender_id:
        return None
    tender_url = (
        urljoin(f"{base_url}/", bid_link["href"].lstrip("/")) if bid_link else ""
    )

    organisation, department = _split_department(
        fields.get("Department Name And Address:", [])
    )
    return {
        "source": source,
        "tender_id": tender_id,
        "title": _extract_title(
            card, fields, tender_id=tender_id, document_resolver=document_resolver
        ),
        "department": department,
        "organisation": organisation,
        "estimated_value": "",
        "published_date": _joined(fields.get("Start Date:")),
        "closing_date": _joined(fields.get("End Date:")),
        "last_updated": "",
        "tender_url": tender_url,
        "document_url": "",
    }


def _extract_title(
    card: Tag,
    fields: dict[str, list[str]],
    *,
    tender_id: str,
    document_resolver: DocumentResolver | None,
) -> str:
    """Return the full item title, preferring an untruncated attribute value.

    Falls back to the bid document's item field (via ``document_resolver``) only
    when the listing HTML yields no usable (non-truncated, non-mojibaked) title.
    """
    candidates: list[str] = []
    container = _items_container(card)
    if container is not None:
        text = _strip_label(container.get_text(" ", strip=True), "items")
        if text:
            candidates.append(text)
        for element in [container, *container.find_all(True)]:
            for attr in _TITLE_ATTRS:
                value = element.get(attr)
                if isinstance(value, str) and value.strip():
                    candidates.append(value)
    # Label/value text is the last-resort HTML candidate.
    label_value = _joined(fields.get("Items:"))
    if label_value:
        candidates.append(label_value)

    best = _choose_title(candidates)
    if best and not _looks_truncated(best) and not _looks_mojibaked(best):
        return best[:_MAX_TITLE_CHARS]

    # HTML title is missing / clipped / mojibaked → try the ingested document.
    if document_resolver is not None:
        from_doc = extract_gem_item_field(document_resolver(tender_id) or "")
        if from_doc:
            return from_doc[:_MAX_TITLE_CHARS]

    return best[:_MAX_TITLE_CHARS]


def extract_gem_item_field(document_text: str) -> str:
    """Extract *only* the item / work-description field from GeM bid-doc text.

    Deterministic and boilerplate-free: matches a small set of GeM labels and
    returns the value that follows (same line, else the next non-empty line).
    Returns ``""`` when no such field is present.
    """
    if not document_text:
        return ""
    lines = [ln.strip() for ln in document_text.splitlines()]
    for index, line in enumerate(lines):
        inline = _DOC_ITEM_LABEL_RE.match(line)
        if inline:
            value = _collapse(inline.group(1))
            if value:
                return value[:_MAX_TITLE_CHARS]
        if _DOC_ITEM_BARE_LABEL_RE.match(line):
            for nxt in lines[index + 1 :]:
                if nxt:
                    return _collapse(nxt)[:_MAX_TITLE_CHARS]
    return ""


def _items_container(card: Tag) -> Tag | None:
    """Return the DOM element wrapping the Items label + value, if present."""
    for label in card.find_all(["strong", "b", "span", "label"]):
        text = label.get_text(strip=True).rstrip(":").strip().lower()
        if text == "items":
            return label.parent
    return None


def _choose_title(candidates: list[str]) -> str:
    """Pick the best title: the longest untruncated candidate, else the longest."""
    cleaned = [_collapse(c) for c in candidates]
    cleaned = [c for c in cleaned if c]
    if not cleaned:
        return ""
    usable = [c for c in cleaned if not _looks_truncated(c) and not _looks_mojibaked(c)]
    pool = usable or cleaned
    return max(pool, key=len)


def _looks_truncated(text: str) -> bool:
    return text.endswith(_ELLIPSIS)


def _looks_mojibaked(text: str) -> bool:
    return bool(_MOJIBAKE_RE.search(text))


def _strip_label(text: str, label: str) -> str:
    return re.sub(rf"^\s*{label}\s*:?\s*", "", text, flags=re.IGNORECASE).strip()


def _collapse(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _label_values(card: Tag) -> dict[str, list[str]]:
    """Map each known label to the list of text lines that follow it."""
    lines = [ln.strip() for ln in card.get_text("\n").split("\n") if ln.strip()]
    values: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        label = _match_label(line)
        if label is not None:
            current = label
            values.setdefault(current, [])
            remainder = line[len(label) :].strip()
            if remainder:
                values[current].append(remainder)
        elif current is not None:
            values[current].append(line)
    return values


def _match_label(line: str) -> str | None:
    for label in _LABELS:
        if line == label or line.startswith(label):
            return label
    return None


def _joined(lines: list[str] | None) -> str:
    return " ".join(lines).strip() if lines else ""


def _split_department(lines: list[str]) -> tuple[str, str]:
    """Return (organisation, department) from the department/address lines.

    GeM lists the ministry first, then the department; deeper address lines are
    folded into the department field.
    """
    cleaned = [ln for ln in lines if ln]
    if not cleaned:
        return "", ""
    organisation = cleaned[0]
    department = " ".join(cleaned[1:]) if len(cleaned) > 1 else ""
    return organisation, department
