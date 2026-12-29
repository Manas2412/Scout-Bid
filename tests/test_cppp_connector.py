"""Tests for the CPPP parser and connector (mock + replay), and schema validity.

Replay/parse tests run against real CPPP detail pages saved under
``tests/fixtures/cppp/detail/`` — never against the live site.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.connectors.cppp import CpppConnector
from app.core.config import ConnectorMode, Settings
from app.parsers.cppp_parser import parse_cppp_pages
from app.schemas.tender import StandardTender
from app.services.normalizer import NormalizerService

FIXTURES = Path(__file__).parent / "fixtures"
DETAIL_DIR = FIXTURES / "cppp" / "detail"


@pytest.fixture
def normalizer() -> NormalizerService:
    return NormalizerService()


def _settings(mode: ConnectorMode) -> Settings:
    return Settings(connector_mode=mode, fixtures_dir=FIXTURES)


def _documents() -> list[dict[str, str]]:
    return [
        {
            "html": p.read_text(encoding="utf-8"),
            "url": f"https://eprocure.gov.in/{p.name}",
        }
        for p in sorted(DETAIL_DIR.glob("*.html"))
    ]


# --- parser (against real saved detail pages) ---------------------------- #


def test_parser_extracts_a_record_per_detail_page() -> None:
    records = parse_cppp_pages(
        _documents(), source="CPPP", base_url="https://eprocure.gov.in"
    )
    assert len(records) == len(_documents()) >= 1


def test_parser_pulls_core_fields() -> None:
    record = parse_cppp_pages(
        _documents(), source="CPPP", base_url="https://eprocure.gov.in"
    )[0]
    assert record["source"] == "CPPP"
    # Real CPPP tender ids look like 2026_ABC_123456_1.
    assert record["tender_id"] and record["tender_id"][:4].isdigit()
    assert record["title"]  # Work Description
    assert record["published_date"]
    assert record["organisation"]
    assert record["tender_url"].startswith("https://eprocure.gov.in/")


def test_parser_ignores_pages_without_fields() -> None:
    docs = [{"html": "<html><body>nothing here</body></html>", "url": "u"}]
    assert parse_cppp_pages(docs, source="CPPP", base_url="x") == []


def test_parser_persists_stable_url_not_session_link() -> None:
    # The persisted tender_url must be the stable, Tender-ID-based URL — never the
    # ephemeral $DirectLink session token that reached the page (D31).
    template = (
        "https://eprocure.gov.in/epublish/app"
        "?page=FrontEndTenderDetails&tenderId={tender_id}"
    )
    docs = [
        {
            "html": (
                "<table>"
                "<tr><td>Tender ID</td><td>2026_ABC_123456_1</td></tr>"
                "<tr><td>Work Description</td><td>Cloud services</td></tr>"
                "</table>"
            ),
            "url": "https://eprocure.gov.in/epublish/app?component=%24DirectLink&sp=XYZ",
        }
    ]
    record = parse_cppp_pages(
        docs,
        source="CPPP",
        base_url="https://eprocure.gov.in",
        detail_url_template=template,
    )[0]
    assert record["tender_url"] == (
        "https://eprocure.gov.in/epublish/app"
        "?page=FrontEndTenderDetails&tenderId=2026_ABC_123456_1"
    )
    assert "sp=" not in record["tender_url"]  # no session token persisted
    assert "DirectLink" not in record["tender_url"]


def test_parser_falls_back_to_crawl_url_without_tender_id() -> None:
    # A page with a title but no Tender ID keeps the crawl URL (never fabricated).
    template = "https://eprocure.gov.in/t?tenderId={tender_id}"
    docs = [
        {
            "html": "<table><tr><td>Work Description</td><td>X</td></tr></table>",
            "url": "https://eprocure.gov.in/crawl-link",
        }
    ]
    record = parse_cppp_pages(
        docs, source="CPPP", base_url="x", detail_url_template=template
    )[0]
    assert record["tender_url"] == "https://eprocure.gov.in/crawl-link"


# --- connector: mock mode ------------------------------------------------ #


def test_mock_mode_discovers_valid_tenders(normalizer: NormalizerService) -> None:
    result = CpppConnector(_settings(ConnectorMode.MOCK), normalizer).discover()
    assert result.source == "CPPP"
    assert result.discovered == 2
    assert result.failed == 0


# --- connector: replay mode (real fixtures through the real parser) ------- #


def test_replay_mode_parses_real_detail_fixtures(
    normalizer: NormalizerService,
) -> None:
    result = CpppConnector(_settings(ConnectorMode.REPLAY), normalizer).discover()
    assert result.discovered == len(list(DETAIL_DIR.glob("*.html")))
    assert result.failed == 0
    # Dates normalized to ISO 8601 by the shared normalizer.
    assert result.tenders[0].published_date[:4].isdigit()


def test_connector_output_validates_against_schema(
    normalizer: NormalizerService,
) -> None:
    result = CpppConnector(_settings(ConnectorMode.REPLAY), normalizer).discover()
    for tender in result.tenders:
        StandardTender(**tender.model_dump())
