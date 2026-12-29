"""Tests for tender-document ingestion (fetch + extract + cache) and the
rule-based EMD/location parsing, including the no_document and failed paths.

Fetching is injected with a fake fetcher that serves a saved fixture PDF, so the
suite stays offline and deterministic (mirrors the connectors' mock/replay
discipline). See engineering_docs/08_PHASE2_PLAN.md §4, §5.1.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agents.qualification import QualificationAgent
from app.core.config import Settings
from app.database.models import Qualification, Tender, TenderDocument
from app.database.qualification_repository import QualificationRepository
from app.services.document_fields import (
    parse_document_value,
    parse_emd,
    parse_location,
)
from app.services.document_ingest import (
    STATUS_FAILED,
    STATUS_NO_DOCUMENT,
    STATUS_OK,
    DocumentIngestor,
    extract_pdf_text,
)
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 8, 1, 9, 0, tzinfo=IST)

_FIXTURES = Path(__file__).parent / "fixtures" / "documents"
FIXTURE_PDF = _FIXTURES / "sample_tender.pdf"
FIXTURE_CPPP_HTML = _FIXTURES / "cppp_detail.html"


class FakeFetcher:
    """Serves fixed bytes and counts calls (to assert idempotency)."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self.calls = 0

    def fetch(self, url: str, *, source: str) -> bytes:
        self.calls += 1
        return self._data


class MapFetcher:
    """Serves bytes keyed by URL; records fetch order. Unknown URL raises."""

    def __init__(self, mapping: dict[str, bytes]) -> None:
        self._mapping = mapping
        self.fetched: list[str] = []

    def fetch(self, url: str, *, source: str) -> bytes:
        self.fetched.append(url)
        try:
            return self._mapping[url]
        except KeyError as exc:
            raise FileNotFoundError(url) from exc


class FailingFetcher:
    def __init__(self) -> None:
        self.calls = 0

    def fetch(self, url: str, *, source: str) -> bytes:
        self.calls += 1
        raise RuntimeError("connection reset")


def _tender(
    session: Session,
    *,
    document_url: str = "",
    tender_url: str = "https://bidplus.gem.gov.in/bid/G-DOC",
    source: str = "GeM",
) -> Tender:
    t = Tender(
        source=source,
        tender_id="G-DOC",
        title="Selection of Systems Integrator",  # deliberately keyword-free
        department="IT",
        organisation="MeitY",
        estimated_value="12 Crore",
        published_date="2026-07-20",
        last_updated="2026-07-20",
        tender_url=tender_url,
        document_url=document_url,
        content_hash="h",
        last_seen="2026-08-01T08:00:00+05:30",
    )
    session.add(t)
    session.commit()
    return t


def _ingestor(fetcher) -> DocumentIngestor:
    return DocumentIngestor(fetcher=fetcher, clock=lambda: FIXED_NOW)


# --- extraction ---------------------------------------------------------- #


def test_extract_pdf_text_reads_fixture() -> None:
    text = extract_pdf_text(FIXTURE_PDF.read_bytes())
    assert "Earnest Money Deposit" in text
    assert "New Delhi" in text


# --- ingest: ok / no_document / failed ----------------------------------- #


def test_ingest_ok_caches_text(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)
    fetcher = FakeFetcher(FIXTURE_PDF.read_bytes())

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert doc.char_count > 0
    assert "software platform" in doc.extracted_text.lower()
    assert doc.fetched_at == FIXED_NOW.isoformat()


def test_ingest_no_document_only_when_no_url(session: Session) -> None:
    # Genuinely no usable URL: neither document_url nor tender_url.
    tender = _tender(session, document_url="", tender_url="")
    repo = QualificationRepository(session)
    fetcher = FakeFetcher(b"unused")

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_NO_DOCUMENT
    assert doc.char_count == 0
    assert fetcher.calls == 0  # no fetch attempted


def test_ingest_failed_on_fetch_error(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)

    doc = _ingestor(FailingFetcher()).ingest(tender, repo)

    assert doc.extraction_status == STATUS_FAILED
    assert doc.extracted_text == ""
    assert doc.char_count == 0


def test_ingest_failed_on_corrupt_pdf(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)

    doc = _ingestor(FakeFetcher(b"%PDF-not-really")).ingest(tender, repo)

    assert doc.extraction_status == STATUS_FAILED


def test_ingest_is_idempotent_after_ok(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)
    fetcher = FakeFetcher(FIXTURE_PDF.read_bytes())
    ingestor = _ingestor(fetcher)

    ingestor.ingest(tender, repo)
    ingestor.ingest(tender, repo)  # second run must not refetch

    assert fetcher.calls == 1
    assert session.query(TenderDocument).count() == 1


def test_ingest_refetches_when_content_hash_changes(session: Session) -> None:
    # A re-crawl that changes the tender (new content_hash) must invalidate the
    # cached ``ok`` extraction and refetch — idempotency hardening (D28).
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)
    fetcher = FakeFetcher(FIXTURE_PDF.read_bytes())
    ingestor = _ingestor(fetcher)

    doc1 = ingestor.ingest(tender, repo)
    assert doc1.source_content_hash == "h"

    tender.content_hash = "h2"  # tender changed upstream
    session.commit()
    ingestor.ingest(tender, repo)  # must refetch under the new hash

    assert fetcher.calls == 2
    assert session.query(TenderDocument).count() == 1  # still 1:1, updated in place
    assert repo.get_tender_document(tender.id).source_content_hash == "h2"


def test_ingest_retries_after_failure(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)

    _ingestor(FailingFetcher()).ingest(tender, repo)  # -> failed
    doc = _ingestor(FakeFetcher(FIXTURE_PDF.read_bytes())).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK  # a later run can recover


# --- field parsing ------------------------------------------------------- #


def test_parse_emd_and_location_from_fixture() -> None:
    text = extract_pdf_text(FIXTURE_PDF.read_bytes())
    assert parse_emd(text) == "Rs. 5,00,000"
    assert parse_location(text) == "New Delhi"


def test_parse_emd_variants() -> None:
    assert parse_emd("EMD amount is Rs. 2,00,000 and more") == "Rs. 2,00,000"
    assert parse_emd("Tender fee Rs 500. EMD: Nil for MSME.") == "Nil"
    assert parse_emd("no monetary field here") == ""


def test_parse_location_variants() -> None:
    assert parse_location("Place of Supply: Mumbai, Maharashtra").startswith("Mumbai")
    assert parse_location("nothing relevant") == ""


def test_parse_document_value_hits() -> None:
    assert parse_document_value("Estimated Value of the work: Rs. 2,50,00,000.") == (
        25_000_000,
        "Rs. 2,50,00,000",
    )
    assert parse_document_value("Tender Value: ₹ 5 Crore")[0] == 50_000_000
    assert parse_document_value("Estimated cost of work: 45 Lakh")[0] == 4_500_000
    assert parse_document_value("Contract Value ₹75,00,000")[0] == 7_500_000


def test_parse_document_value_gem_estimated_bid_value() -> None:
    # GeM linearizes the label and its amount onto separate lines; the value is a
    # bare number. This is the dominant real-world case (D29 follow-up).
    assert parse_document_value("/ Estimated Bid Value\n124235.1\nEvaluation")[0] == (
        124235
    )
    assert (
        parse_document_value(
            "Estimated Bid Value in INR (Inclusive of all\ntaxes)\n100000\n"
        )[0]
        == 100000
    )
    # The real field wins over later boilerplate ("3% of the estimated value…").
    assert (
        parse_document_value(
            "Estimated Bid Value\n7723731.99\n... 3% OF THE ESTIMATED TENDER VALUE"
        )[0]
        == 7723732
    )
    # A bare count/percent next to a value label is not treated as a rupee value.
    assert parse_document_value("contract value up to 25 percent with consent")[0] is (
        None
    )


def test_parse_document_value_misses_and_avoids_emd() -> None:
    # No labelled value → None (the caller then tries the LLM, else stays unknown).
    assert parse_document_value("Bid via the portal. General terms apply.") == (
        None,
        "",
    )
    # A nearby EMD figure must NOT be picked up as the contract value.
    assert parse_document_value("EMD amount is Rs. 2,00,000. Submit online.") == (
        None,
        "",
    )
    # Bare quantities/dates (no currency, no crore/lakh) are ignored.
    assert parse_document_value("Quantity 500 units, delivery in 30 days.") == (
        None,
        "",
    )


# --- per-portal resolution (document_url empty) -------------------------- #


def test_gem_pdf_resolved_from_tender_url(session: Session) -> None:
    # GeM: tender_url IS the bid PDF; document_url is empty.
    gem_pdf_url = "https://bidplus.gem.gov.in/showbidDocument/123"
    tender = _tender(session, source="GeM", document_url="", tender_url=gem_pdf_url)
    repo = QualificationRepository(session)
    fetcher = MapFetcher({gem_pdf_url: FIXTURE_PDF.read_bytes()})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert doc.char_count > 0
    assert "software platform" in doc.extracted_text.lower()
    # Resolved URL is persisted back onto the row.
    assert doc.document_url == gem_pdf_url
    assert fetcher.fetched == [gem_pdf_url]


def test_cppp_html_and_linked_pdf_resolved_from_tender_url(session: Session) -> None:
    # CPPP: tender_url is an HTML detail page that links a downloadable PDF.
    detail_url = "https://eprocure.gov.in/detail/456"
    pdf_url = "https://eprocure.gov.in/nicgep/writereaddata/tender_doc.pdf"
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    fetcher = MapFetcher(
        {
            detail_url: FIXTURE_CPPP_HTML.read_bytes(),
            pdf_url: FIXTURE_PDF.read_bytes(),
        }
    )

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    text = doc.extracted_text.lower()
    # HTML visible text …
    assert "cloud migration" in text and "data analytics" in text
    # … plus the followed PDF's text.
    assert "software platform" in text and "5,00,000" in text
    assert doc.document_url == detail_url
    assert fetcher.fetched == [detail_url, pdf_url]  # detail first, then the PDF


def test_cppp_html_without_pdf_link_is_ok(session: Session) -> None:
    detail_url = "https://eprocure.gov.in/detail/789"
    html = b"<html><body><h1>Advisory and consulting services</h1></body></html>"
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    fetcher = MapFetcher({detail_url: html})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert "consulting" in doc.extracted_text.lower()
    assert fetcher.fetched == [detail_url]  # no link to follow


def test_cppp_stale_session_page_is_failed(session: Session) -> None:
    # eprocure's expired $DirectLink returns a "Stale Session" interstitial. With
    # nothing attached it must be recorded ``failed`` (retryable), not a junk ``ok``.
    detail_url = (
        "https://eprocure.gov.in/epublish/app?component=%24DirectLink&page=Home"
    )
    stale = (
        b"<html><body><h2>Stale Session</h2>"
        b"<p>Your session has timed out.</p></body></html>"
    )
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)

    doc = _ingestor(MapFetcher({detail_url: stale})).ingest(tender, repo)

    assert doc.extraction_status == STATUS_FAILED
    assert doc.extracted_text == ""
    assert doc.char_count == 0


def test_cppp_servlet_attachment_link_is_followed(session: Session) -> None:
    # eprocure serves the RFP through a servlet whose href does NOT end in .pdf;
    # it is recognised (href/text) and content-sniffed, so its text is extracted.
    detail_url = "https://eprocure.gov.in/detail/999"
    servlet_url = (
        "https://eprocure.gov.in/epublish/app?"
        "component=%24DirectLink&page=Doc&docId=55&service=direct"
    )
    html = (
        "<html><body><h1>RFP: Selection of System Integrator</h1>"
        f'<a href="{servlet_url}">Download Tender Document</a></body></html>'
    ).encode()
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    fetcher = MapFetcher({detail_url: html, servlet_url: FIXTURE_PDF.read_bytes()})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    text = doc.extracted_text.lower()
    assert "system integrator" in text  # the detail page's own text
    assert "software platform" in text  # the followed servlet PDF's text
    assert fetcher.fetched == [detail_url, servlet_url]


def test_error_page_with_attached_pdf_still_ok(session: Session) -> None:
    # A page that trips an error phrase but DOES yield an attached PDF is usable.
    detail_url = "https://eprocure.gov.in/detail/1000"
    pdf_url = "https://eprocure.gov.in/nicgep/writereaddata/doc.pdf"
    html = (
        "<html><body><p>Access denied to preview.</p>"
        f'<a href="{pdf_url}">Tender Document</a></body></html>'
    ).encode()
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    fetcher = MapFetcher({detail_url: html, pdf_url: FIXTURE_PDF.read_bytes()})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert "software platform" in doc.extracted_text.lower()


def test_cached_error_page_is_not_trusted_and_refetches(session: Session) -> None:
    # An existing ``ok`` row that is actually a stale-session page must NOT be
    # served from cache — it is re-fetched so a now-valid link can win (D30).
    detail_url = "https://eprocure.gov.in/epublish/app?component=%24DirectLink"
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    # Seed a poisoned ``ok`` row (as older runs cached the 388-char interstitial).
    repo.upsert_tender_document(
        tender.id,
        document_url=detail_url,
        extracted_text="Stale Session. Your session has timed out.",
        extraction_status=STATUS_OK,
        char_count=42,
        fetched_at=FIXED_NOW.isoformat(),
        source_content_hash=tender.content_hash,
    )
    # A later run with a healthy detail page + PDF recovers the real document.
    pdf_url = "https://eprocure.gov.in/nicgep/writereaddata/doc.pdf"
    html = (
        "<html><body><h1>Selection of System Integrator</h1>"
        f'<a href="{pdf_url}">Download Tender Document</a></body></html>'
    ).encode()
    fetcher = MapFetcher({detail_url: html, pdf_url: FIXTURE_PDF.read_bytes()})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert "software platform" in doc.extracted_text.lower()  # real PDF, not junk
    assert fetcher.fetched == [detail_url, pdf_url]  # it actually re-fetched


def test_cppp_linked_pdf_failure_is_isolated(session: Session) -> None:
    # A broken linked PDF must not fail the whole ingest; HTML text still counts.
    detail_url = "https://eprocure.gov.in/detail/456"
    tender = _tender(session, source="CPPP", document_url="", tender_url=detail_url)
    repo = QualificationRepository(session)
    # Map only the HTML; the linked PDF URL is absent → its fetch raises.
    fetcher = MapFetcher({detail_url: FIXTURE_CPPP_HTML.read_bytes()})

    doc = _ingestor(fetcher).ingest(tender, repo)

    assert doc.extraction_status == STATUS_OK
    assert "data analytics" in doc.extracted_text.lower()


# --- agent integration: under-tagging fix + emd/location populated ------- #


def _agent_with_ingestor(session: Session, fetcher) -> QualificationAgent:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    return QualificationAgent(
        Settings(),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=_ingestor(fetcher),
    )


def test_agent_body_only_tags_are_shown_but_gated(session: Session) -> None:
    # Title has no in-scope keyword; the document supplies tags. Per DECISIONS
    # D22 those body tags surface for display (and EMD/location extract), but a
    # body-only tag must NOT pass the tender through the gate.
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)

    # Sanity: the bare title earns no tag.
    from app.services.classifier import Classifier

    assert Classifier().classify(title=tender.title).title_tags == []

    _agent_with_ingestor(session, FakeFetcher(FIXTURE_PDF.read_bytes())).run()

    qual = repo.get_qualification(tender.id)
    assert qual is not None
    # Body tags surface for display …
    assert "App/Platform Development" in qual.tags
    assert "App/Platform Development" in qual.body_tags
    assert qual.title_tags == []
    # … but the tender is gated (no title tag).
    assert qual.eligibility_pass is False
    assert qual.gate_reason == "out_of_scope_domain"
    # EMD and location are still parsed from the document.
    assert qual.emd == "Rs. 5,00,000"
    assert qual.location == "New Delhi"


def test_agent_skips_ingestion_when_disabled(session: Session) -> None:
    tender = _tender(session, document_url="https://example.gov/doc.pdf")
    repo = QualificationRepository(session)
    fetcher = FakeFetcher(FIXTURE_PDF.read_bytes())

    settings = Settings(document_ingest_enabled=False)

    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    QualificationAgent(
        settings,
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=_ingestor(fetcher),
    ).run()

    assert fetcher.calls == 0  # ingestion never ran
    qual = repo.get_qualification(tender.id)
    assert qual is not None and qual.emd == "" and qual.location == ""
    assert session.query(Qualification).count() == 1
