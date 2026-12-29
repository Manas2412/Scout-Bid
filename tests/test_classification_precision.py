"""Precision tests for the Increment 2 classifier/eligibility fix (DECISIONS D21).

The document body must not create false tags or rescue an excluded tender: the
title is authoritative for exclusions and for the strong-in-scope override, and
portal chrome/boilerplate is stripped before matching.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.agents.qualification import QualificationAgent
from app.core.config import Settings
from app.database.models import Tender
from app.database.qualification_repository import QualificationRepository
from app.services.classifier import Classifier
from app.services.document_ingest import clean_classification_text, extract_html_text
from app.services.eligibility import EligibilityGate, GateReason
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 8, 1, 9, 0, tzinfo=IST)

clf = Classifier()
gate = EligibilityGate()


# --- classifier: title authority + tag source tracking ------------------- #


def test_document_consulting_does_not_rescue_civil_title() -> None:
    result = clf.classify(
        title="Construction of Highway Section NH-44",
        document_text="This engagement includes consulting and advisory services.",
    )
    assert "civil_works" in [c.value for c in result.excluded_categories]
    assert result.title_tags == []  # nothing in-scope from the title
    assert "Consulting" in result.tag_values  # document tag shows for display …
    assert result.has_strong_inscope_tag is False  # … but cannot trigger override


def test_civil_tender_stays_gated(session: Session) -> None:
    result = clf.classify(
        title="Construction of Highway Section NH-44",
        document_text="consulting and advisory services",
    )
    verdict = gate.evaluate(result, 500_000_000)  # value well above ₹1 Cr
    assert verdict.passed is False
    assert verdict.reason == GateReason.EXCLUDED_CATEGORY


def test_premises_title_is_excluded() -> None:
    result = clf.classify(title="Premises required for Muhana branch at Jaipur")
    assert "civil_works" in [c.value for c in result.excluded_categories]
    assert gate.evaluate(result, None).reason == GateReason.EXCLUDED_CATEGORY


def test_genuine_ai_ml_title_passes() -> None:
    result = clf.classify(title="Selection of PMU for AI/ML platform")
    assert result.has_strong_inscope_tag is True
    verdict = gate.evaluate(result, 120_000_000)
    assert verdict.passed is True
    assert verdict.reason == GateReason.PASSED


def test_pmu_consultant_ai_ml_platform_passes() -> None:
    # The canonical genuine opportunity from the problem statement.
    result = clf.classify(
        title="Selection of PMU consultant for AI/ML platform",
        document_text="generic bid boilerplate mentioning nothing in particular",
    )
    assert "PMU" in result.title_tag_values and "AI/ML" in result.title_tag_values
    assert gate.evaluate(result, 120_000_000).reason == GateReason.PASSED


def test_civil_rehabilitation_retrofitting_is_gated() -> None:
    result = clf.classify(
        title="E-TENDER FOR CIVIL, REHABILITATION AND RETROFITTING WORKS",
        document_text="the vendor shall also provide consulting and advisory support",
    )
    assert result.title_tags == []
    assert "civil_works" in [c.value for c in result.excluded_categories]
    assert gate.evaluate(result, 500_000_000).reason == GateReason.EXCLUDED_CATEGORY


def test_anhydrous_ammonia_is_gated() -> None:
    result = clf.classify(
        title="SUPPLY OF ANHYDROUS AMMONIA",
        document_text="portal detail text with data analytics and consulting words",
    )
    assert result.title_tags == []
    assert "goods_commodities" in [c.value for c in result.excluded_categories]
    verdict = gate.evaluate(result, 500_000_000)
    assert verdict.passed is False


def test_body_only_tags_never_pass_the_gate() -> None:
    # A keyword-free title with a body full of in-scope terms → gated.
    result = clf.classify(
        title="Selection of Systems Integrator",
        document_text="integrated software platform, cloud, data analytics, consulting",
    )
    assert result.title_tags == []
    assert result.body_tags  # tags exist for display …
    verdict = gate.evaluate(result, 500_000_000)
    assert verdict.passed is False  # … but never clear the gate
    assert verdict.reason == GateReason.OUT_OF_SCOPE_DOMAIN


def test_strong_override_still_works_from_title() -> None:
    # A strong in-scope TITLE tag rescues a weak hardware exclusion in the title.
    result = clf.classify(
        title="Digital Transformation programme including supply of hardware"
    )
    assert result.excluded_categories  # hardware_only present
    assert result.has_strong_inscope_tag is True  # from the title
    assert gate.evaluate(result, 200_000_000).passed is True


# --- chrome / boilerplate stripping -------------------------------------- #


def test_html_chrome_is_stripped_before_tagging() -> None:
    html = """
    <html><body>
      <nav><a href="#">Home</a><a href="#">Software Development Services</a></nav>
      <aside class="sidebar"><a href="#">Cloud Migration</a></aside>
      <div id="content">
        <h2>Supply of office stationery items</h2>
        <p>Annual rate contract for paper and pens.</p>
      </div>
      <footer>Powered by NIC. All rights reserved.</footer>
    </body></html>
    """
    body = clean_classification_text(extract_html_text(html))
    # The nav/sidebar IT menu items are gone; only the stationery detail remains.
    assert "software development" not in body.lower()
    assert "cloud" not in body.lower()
    result = clf.classify(title="Supply of office stationery", document_text=body)
    assert result.tag_values == []  # boilerplate produced no tags


def test_clean_classification_text_drops_boilerplate_lines() -> None:
    raw = "Home\nHelp\nPrivacy Policy\nConsulting services for cloud data platform"
    cleaned = clean_classification_text(raw)
    assert "Home" not in cleaned and "Privacy Policy" not in cleaned
    assert "Consulting services" in cleaned


# --- agent end-to-end ---------------------------------------------------- #


class _Fetcher:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def fetch(self, url: str, *, source: str) -> bytes:
        return self._data


def _run_agent(session: Session, fetcher) -> None:
    from app.services.document_ingest import DocumentIngestor

    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    QualificationAgent(
        Settings(),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(fetcher=fetcher, clock=lambda: FIXED_NOW),
    ).run()


def _add(session: Session, *, title: str, source: str = "CPPP") -> Tender:
    t = Tender(
        source=source,
        tender_id="T-1",
        title=title,
        department="",
        organisation="",
        estimated_value="50 Crore",
        published_date="2026-07-20",
        last_updated="2026-07-20",
        tender_url="https://eprocure.gov.in/detail/1",
        content_hash="h",
        last_seen="2026-08-01T08:00:00+05:30",
    )
    session.add(t)
    session.commit()
    return t


def test_agent_gates_civil_tender_despite_consulting_body(session: Session) -> None:
    tender = _add(session, title="Construction of Highway Section NH-44")
    html = (
        b"<html><body><div id='content'>"
        b"<p>Scope includes consulting and advisory services for the project.</p>"
        b"</div></body></html>"
    )
    _run_agent(session, _Fetcher(html))

    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.eligibility_pass is False
    assert qual.gate_reason == GateReason.EXCLUDED_CATEGORY.value
    # Consulting still shows for display context, but did not flip the gate.
    assert "Consulting" in qual.tags


def test_agent_boilerplate_only_page_yields_no_tags(session: Session) -> None:
    tender = _add(session, title="Supply of office stationery items")
    html = (
        b"<html><body>"
        b"<nav><a href='#'>Software Development</a><a href='#'>Cloud</a></nav>"
        b"<div id='content'><p>Annual rate contract for paper and pens.</p></div>"
        b"<footer>Powered by NIC</footer>"
        b"</body></html>"
    )
    _run_agent(session, _Fetcher(html))

    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.tags == []
    assert qual.eligibility_pass is False
    assert qual.gate_reason == GateReason.OUT_OF_SCOPE_DOMAIN.value
