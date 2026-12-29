"""Tests for the GeM parser and connector (mock + replay), and schema validity.

Replay/parse tests run against a real saved GeM all-bids page under
``tests/fixtures/gem/pages/`` — never against the live site.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.connectors.gem import GemConnector
from app.core.config import ConnectorMode, Settings
from app.parsers.gem_parser import parse_gem_pages
from app.schemas.tender import StandardTender
from app.services.normalizer import NormalizerService

FIXTURES = Path(__file__).parent / "fixtures"
PAGE = FIXTURES / "gem" / "pages" / "page_1.html"


@pytest.fixture
def normalizer() -> NormalizerService:
    return NormalizerService()


def _settings(mode: ConnectorMode) -> Settings:
    return Settings(connector_mode=mode, fixtures_dir=FIXTURES)


def _html() -> str:
    return PAGE.read_text(encoding="utf-8")


# --- parser (against a real saved all-bids page) ------------------------- #


def test_parser_extracts_bid_cards() -> None:
    records = parse_gem_pages(
        [_html()], source="GeM", base_url="https://bidplus.gem.gov.in"
    )
    assert len(records) >= 1


def test_parser_maps_card_fields() -> None:
    records = parse_gem_pages(
        [_html()], source="GeM", base_url="https://bidplus.gem.gov.in"
    )
    first = records[0]
    assert first["source"] == "GeM"
    assert first["tender_id"].startswith("GEM/")
    assert first["title"]  # Items
    assert first["organisation"]  # Ministry line
    assert first["published_date"]  # Start Date
    assert first["closing_date"]  # End Date
    assert "showbidDocument" in first["tender_url"]


def test_parser_handles_page_without_cards() -> None:
    assert (
        parse_gem_pages(
            ["<html><body>no cards</body></html>"], source="GeM", base_url="x"
        )
        == []
    )


# --- connector ----------------------------------------------------------- #


def test_mock_mode_discovers_valid_tenders(normalizer: NormalizerService) -> None:
    result = GemConnector(_settings(ConnectorMode.MOCK), normalizer).discover()
    assert result.source == "GeM"
    assert result.discovered == 2
    assert result.failed == 0


def test_replay_mode_parses_real_html_fixture(normalizer: NormalizerService) -> None:
    result = GemConnector(_settings(ConnectorMode.REPLAY), normalizer).discover()
    assert result.discovered >= 1
    assert result.failed == 0
    assert result.tenders[0].published_date[:4].isdigit()  # normalized to ISO


def test_connector_output_validates_against_schema(
    normalizer: NormalizerService,
) -> None:
    result = GemConnector(_settings(ConnectorMode.REPLAY), normalizer).discover()
    for tender in result.tenders:
        StandardTender(**tender.model_dump())
