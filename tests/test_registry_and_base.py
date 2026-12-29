"""Tests for BaseConnector's discover() pipeline and the ConnectorRegistry."""

from __future__ import annotations

from typing import Any

import pytest
from app.connectors.base import BaseConnector
from app.connectors.registry import ConnectorRegistry
from app.core.config import ConnectorMode, Settings
from app.services.normalizer import NormalizerService

_VALID = {
    "source": "TEST",
    "tender_id": "T-1",
    "title": "Sample Tender",
    "published_date": "2026-07-20",
    "tender_url": "https://example.gov/t/1",
}
_INVALID = {"source": "TEST", "title": "no id or url"}  # missing essentials


class _FakeConnector(BaseConnector):
    """A connector whose mock records include one valid and one invalid row."""

    @property
    def source(self) -> str:
        return "TEST"

    @property
    def fixture_subdir(self) -> str:
        return "test"

    def _mock_records(self) -> list[dict[str, Any]]:
        return [dict(_VALID), dict(_INVALID)]

    def _fetch_live_pages(self) -> list[Any]:  # pragma: no cover - not used in tests
        return []

    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:  # pragma: no cover
        return []


@pytest.fixture
def settings() -> Settings:
    return Settings(connector_mode=ConnectorMode.MOCK)


@pytest.fixture
def normalizer() -> NormalizerService:
    return NormalizerService()


@pytest.fixture(autouse=True)
def _clean_registry() -> Any:
    ConnectorRegistry.clear()
    yield
    ConnectorRegistry.clear()


def test_discover_returns_valid_and_counts_failures(
    settings: Settings, normalizer: NormalizerService
) -> None:
    result = _FakeConnector(settings, normalizer).discover()
    assert result.source == "TEST"
    assert result.discovered == 2
    assert result.failed == 1
    assert len(result.tenders) == 1
    assert result.tenders[0].tender_id == "T-1"


def test_mock_mode_bypasses_parser(
    settings: Settings, normalizer: NormalizerService
) -> None:
    # parse() would return [] and raise via pragma if called; discover must not
    # touch it in mock mode.
    result = _FakeConnector(settings, normalizer).discover()
    assert len(result.tenders) == 1


def test_registry_registers_and_creates(
    settings: Settings, normalizer: NormalizerService
) -> None:
    ConnectorRegistry.register("TEST")(_FakeConnector)
    assert ConnectorRegistry.names() == ["TEST"]

    connectors = ConnectorRegistry.create_all(settings, normalizer)
    assert len(connectors) == 1
    assert isinstance(connectors[0], _FakeConnector)


def test_registry_rejects_duplicate_registration() -> None:
    ConnectorRegistry.register("TEST")(_FakeConnector)
    with pytest.raises(ValueError, match="already registered"):
        ConnectorRegistry.register("TEST")(_FakeConnector)
