"""Tender-document ingestion (Phase 2, Increment 2).

Fetch a tender's document once, extract its text, and cache it in
``tender_document``. The pipeline can then re-run without re-downloading.
Per-tender failures are isolated (never crash the run) exactly like the
discovery agent isolates per-connector failures, and every outcome is recorded
as an ``extraction_status``: ``ok`` / ``no_document`` / ``failed``.

Phase 1 never populates ``tender.document_url``, so the source is resolved per
portal (see engineering_docs/08_PHASE2_PLAN.md §4, §5.1 and DECISIONS D19, D20):

- **GeM** — ``tender_url`` (``…/showbidDocument/<id>``) *is* the bid PDF; fetch
  and extract it directly.
- **CPPP** — ``tender_url`` is an HTML detail page; extract its visible text and,
  if it links a downloadable document, follow and extract that too. eprocure serves
  attachments through a servlet (links that do not end in ``.pdf``), so candidate
  links are recognised by href shape *or* anchor text and content-sniffed after
  fetch. An expired ``$DirectLink`` session returns a "Stale Session" interstitial;
  with nothing attached that is recorded ``failed`` (retryable), never cached as an
  ``ok`` document of error text.

Resolution is by content sniffing rather than a hard-coded per-source branch: we
fetch the resolved URL and dispatch on whether the bytes are a PDF or HTML, which
is correct for both portals and robust if either serves the other type. The
resolved URL is persisted back onto the ``tender_document`` row.

Fetching sits behind an injectable ``DocumentFetcher`` (default httpx), so the
pipeline stays offline-testable against saved fixtures.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import urljoin, urlparse

from app.core.config import Settings
from app.core.logging import get_logger
from app.database.models import Tender, TenderDocument
from app.database.qualification_repository import QualificationRepository

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

# Extraction status values (also the stored column vocabulary).
STATUS_OK = "ok"
STATUS_NO_DOCUMENT = "no_document"
STATUS_FAILED = "failed"

_MAX_PDF_LINKS = 3


class DocumentFetcher(Protocol):
    """Fetches raw document bytes for a URL. Raises on any failure."""

    def fetch(self, url: str, *, source: str) -> bytes: ...


class HttpxDocumentFetcher:
    """Default fetcher: a plain HTTPS GET via httpx.

    The client is created per call so importing this module has no side effects
    and mock/replay tests never open a connection.
    """

    def __init__(self, settings: Settings) -> None:
        self._timeout = settings.default_timeout_seconds

    def fetch(self, url: str, *, source: str) -> bytes:
        import httpx

        with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.content


def extract_pdf_text(data: bytes) -> str:
    """Extract all text from a PDF byte string using pypdf."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(parts).strip()


# Structural chrome (nav bars, headers, footers, sidebars, search boxes) that is
# never part of a tender's substance. Removed before text extraction so portal
# menus like "Software Development" links don't masquerade as tender content
# (see engineering_docs/08_PHASE2_PLAN.md §4, DECISIONS D21).
_CHROME_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "aside"]
_CHROME_ATTR_RE = re.compile(
    r"nav|menu|header|footer|sidebar|side-bar|breadcrumb|banner|"
    r"skip|search|topbar|masthead|megamenu",
    re.IGNORECASE,
)


def extract_html_text(html: str) -> str:
    """Extract the *detail* text from an HTML page, dropping portal chrome.

    Removes scripts/styles and structural navigation (``nav``/``header``/
    ``footer``/``aside`` and any element whose id/class looks like chrome), then
    returns the remaining visible text one node per line so downstream
    boilerplate filtering can work line-by-line.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(_CHROME_TAGS):
        tag.decompose()
    for tag in soup.find_all(class_=_CHROME_ATTR_RE):
        tag.decompose()
    for tag in soup.find_all(id=_CHROME_ATTR_RE):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


# Residual line-level boilerplate (help/legal/portal identifiers) that may remain
# inside the main content region after structural chrome removal, or appear in a
# PDF's header/footer. Matched per line; a line is dropped if any pattern hits.
_BOILERPLATE_RES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^(home|about\s*us|contact\s*us|site\s*map|sitemap|help|faq|"
        r"login|log\s*in|register|sign\s*in|search|menu|feedback|"
        r"disclaimer|accessibility)$",
        r"skip to (main )?content",
        r"screen reader",
        r"terms (of use|and conditions)",
        r"privacy policy",
        r"all rights reserved",
        r"copyright",
        r"last updated",
        r"powered by",
        r"national informatics",
        r"best viewed",
        r"toll[- ]?free",
        r"help\s?desk",
        r"e-?procurement (system|portal)",
        r"latest (active )?tenders",
        r"tenders by (location|organisation|organization|classification)",
        r"downloaded on",
        r"click here",
    )
]


def clean_classification_text(text: str) -> str:
    """Drop residual boilerplate lines, keeping substantive content for tagging.

    Applied to the extracted body before classification so navigation/help/legal
    lines never contribute domain tags. Whitespace-only lines are dropped.
    """
    if not text:
        return ""
    kept: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(rx.search(line) for rx in _BOILERPLATE_RES):
            continue
        kept.append(line)
    return "\n".join(kept)


def looks_like_pdf(data: bytes) -> bool:
    """True if the bytes begin with the PDF magic marker."""
    return data[:1024].lstrip()[:5] == b"%PDF-"


# A tender portal serves its attachments through links that frequently do NOT end
# in ``.pdf`` — CPPP/eprocure downloads go via a servlet (``…/writereaddata/…``,
# ``…?…download…``, ``…docId=…``, or a ``$DirectLink`` document component). We
# recognise a link as a candidate document from either its href shape or its
# visible text, then **content-sniff** the fetched bytes (``looks_like_pdf``) so a
# non-PDF false positive is discarded — the sniff, not the URL, is authoritative.
_DOC_HREF_RE = re.compile(
    r"\.pdf(?:$|\?)"
    r"|showbiddocument"
    r"|writereaddata"
    r"|download"
    r"|doc(?:ument)?id="
    r"|attach"
    r"|/resources/"
    r"|directlink.*(?:doc|download|attach)",
    re.IGNORECASE,
)
_DOC_TEXT_RE = re.compile(
    r"download|tender\s+document|bid\s+document|\.pdf\b|\brfp\b|\bnit\b",
    re.IGNORECASE,
)

# Error / interstitial pages a portal returns instead of the real detail page
# (chiefly eprocure's expired ``$DirectLink`` session). Treated as unusable so the
# fetch is recorded ``failed`` (retryable) rather than an ``ok`` document of junk.
_ERROR_PAGE_RE = re.compile(
    r"stale\s+session"
    r"|session\s+has\s+timed\s+out"
    r"|session\s+timed\s+out"
    r"|your\s+session\s+(?:has\s+)?expired"
    r"|access\s+denied"
    r"|service\s+(?:temporarily\s+)?unavailable"
    r"|page\s+(?:not\s+found|cannot\s+be\s+displayed)",
    re.IGNORECASE,
)


def is_error_page(text: str) -> bool:
    """True when extracted HTML text is a portal error/expired-session page."""
    return bool(_ERROR_PAGE_RE.search(text))


def _document_links(html: str, *, base_url: str) -> list[str]:
    """Return absolute http(s) links that plausibly point at a document.

    Matches on href shape OR anchor text (portals label the link "Download Tender
    Document" even when the href is an opaque servlet). Candidates are content-
    sniffed after fetch, so over-matching only costs a fetch, never bad text.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        text = anchor.get_text(" ", strip=True)
        if not (_DOC_HREF_RE.search(href) or _DOC_TEXT_RE.search(text)):
            continue
        absolute = urljoin(base_url, href)
        if urlparse(absolute).scheme not in ("http", "https"):
            continue
        if absolute not in seen:
            seen.add(absolute)
            links.append(absolute)
    return links


class DocumentIngestor:
    """Fetch + extract + cache a tender's document. Idempotent per tender."""

    def __init__(
        self,
        *,
        fetcher: DocumentFetcher,
        extractor: Callable[[bytes], str] = extract_pdf_text,
        clock: Callable[[], datetime] | None = None,
        max_chars: int = 200_000,
        max_pdf_links: int = _MAX_PDF_LINKS,
    ) -> None:
        self._fetcher = fetcher
        self._extractor = extractor
        self._clock = clock or (lambda: datetime.now(IST))
        self._max_chars = max_chars
        self._max_pdf_links = max_pdf_links

    def ingest(self, tender: Tender, repo: QualificationRepository) -> TenderDocument:
        """Return the cached document for a tender, fetching it if needed.

        Idempotent and content-hash aware: an existing ``ok`` extraction is
        returned untouched (no refetch) **only while the tender's
        ``content_hash`` is unchanged** — a re-crawl that changes the tender
        (e.g. a new document) invalidates the cache and triggers a refetch.
        ``no_document`` / ``failed`` are retried on a later run so a document
        that appears later can still be picked up.
        """
        existing = repo.get_tender_document(tender.id)
        if (
            existing is not None
            and existing.extraction_status == STATUS_OK
            and existing.source_content_hash == tender.content_hash
            # A previously-cached error/expired-session page is never trusted as a
            # document — re-fetch so a now-valid link (or a clean ``failed``) wins.
            and not is_error_page(existing.extracted_text)
        ):
            return existing

        now = self._clock().isoformat()
        resolved_url = _resolve_source_url(tender)

        # ``no_document`` only when there is genuinely no usable URL to try.
        if not resolved_url:
            return repo.upsert_tender_document(
                tender.id,
                document_url="",
                extracted_text="",
                extraction_status=STATUS_NO_DOCUMENT,
                char_count=0,
                fetched_at=now,
                source_content_hash=tender.content_hash,
            )

        try:
            text = self._fetch_and_extract(resolved_url, source=tender.source)
        except Exception as exc:  # noqa: BLE001 - isolate per-tender failure
            logger.warning(
                "document ingest failed",
                extra={
                    "tender_id": tender.tender_id,
                    "url": resolved_url,
                    "error": str(exc),
                },
            )
            return repo.upsert_tender_document(
                tender.id,
                document_url=resolved_url,
                extracted_text="",
                extraction_status=STATUS_FAILED,
                char_count=0,
                fetched_at=now,
                source_content_hash=tender.content_hash,
            )

        text = text[: self._max_chars]
        # Fetched a URL but recovered no text (e.g. a scanned image PDF): that is
        # an extraction failure, not "no document" (a URL existed).
        status = STATUS_OK if text else STATUS_FAILED
        return repo.upsert_tender_document(
            tender.id,
            document_url=resolved_url,
            extracted_text=text,
            extraction_status=status,
            char_count=len(text),
            fetched_at=now,
            source_content_hash=tender.content_hash,
        )

    def _fetch_and_extract(self, url: str, *, source: str) -> str:
        """Fetch ``url`` and extract text, dispatching on PDF vs HTML content.

        For an HTML detail page, the page's own visible text is combined with the
        text of any linked document it references (the CPPP/eprocure RFP PDF). If
        the page is a portal error/expired-session interstitial and no attached
        document could be recovered, returns ``""`` so the caller records a
        retryable ``failed`` rather than caching the error text as the document.
        """
        data = self._fetcher.fetch(url, source=source)
        if looks_like_pdf(data):
            return self._extractor(data)

        # HTML detail page: its visible text, plus any linked document (CPPP).
        html = data.decode("utf-8", errors="ignore")
        html_text = extract_html_text(html)
        pdf_texts: list[str] = []
        for link in _document_links(html, base_url=url)[: self._max_pdf_links]:
            try:
                blob = self._fetcher.fetch(link, source=source)
                if looks_like_pdf(blob):
                    pdf_texts.append(self._extractor(blob))
            except Exception as exc:  # noqa: BLE001 - isolate a bad linked doc
                logger.warning(
                    "linked document fetch failed",
                    extra={"url": link, "error": str(exc)},
                )

        # An expired-session / error interstitial with nothing attached is not a
        # usable document — signal failure so a later run retries with a fresh URL.
        if not pdf_texts and is_error_page(html_text):
            logger.warning(
                "document ingest hit an error/expired-session page",
                extra={"url": url},
            )
            return ""

        return "\n".join(p for p in [html_text, *pdf_texts] if p).strip()


def _resolve_source_url(tender: Tender) -> str:
    """Resolve where a tender's document lives.

    Prefers an explicit ``document_url``; otherwise falls back to the portal's
    ``tender_url`` (the GeM bid PDF / the CPPP detail page). Empty only when the
    tender has neither.
    """
    return (tender.document_url or tender.tender_url or "").strip()
