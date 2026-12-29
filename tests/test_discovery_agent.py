"""Tests for the DiscoveryAgent: orchestration, failure isolation, run report."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from app.agents.discovery import DiscoveryAgent
from app.connectors.base import BaseConnector
from app.core.config import ConnectorMode, Settings
from app.database.repository import TenderRepository
from app.services.normalizer import NormalizerService
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 7, 29, 8, 0, tzinfo=IST)


def _raw(source: str, tender_id: str, **overrides: str) -> dict[str, str]:
    base = {
        "source": source,
        "tender_id": tender_id,
        "title": f"Tender {tender_id}",
        "published_date": "2026-07-20",
        "tender_url": f"https://example.gov/{source}/{tender_id}",
    }
    base.update(overrides)
    return base


class _StubConnector(BaseConnector):
    """A connector returning preset mock records for a given source."""

    def __init__(
        self,
        settings: Settings,
        normalizer: NormalizerService,
        *,
        source: str,
        records: list[dict[str, Any]],
    ) -> None:
        super().__init__(settings, normalizer)
        self._source = source
        self._records = records

    @property
    def source(self) -> str:
        return self._source

    @property
    def fixture_subdir(self) -> str:
        return self._source.lower()

    def _mock_records(self) -> list[dict[str, Any]]:
        return self._records

    def _fetch_live_pages(self) -> list[Any]:  # pragma: no cover
        return []

    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:  # pragma: no cover
        return []


class _ExplodingConnector(BaseConnector):
    """A connector whose crawl raises — must not stop the run."""

    @property
    def source(self) -> str:
        return "BROKEN"

    @property
    def fixture_subdir(self) -> str:
        return "broken"

    def crawl(self) -> list[Any]:
        raise RuntimeError("portal unreachable")

    def _mock_records(self) -> list[dict[str, Any]]:  # pragma: no cover
        return []

    def _fetch_live_pages(self) -> list[Any]:  # pragma: no cover
        return []

    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:  # pragma: no cover
        return []


@pytest.fixture
def settings() -> Settings:
    return Settings(connector_mode=ConnectorMode.MOCK)


@pytest.fixture
def normalizer() -> NormalizerService:
    return NormalizerService()


def _agent(
    session: Session,
    settings: Settings,
    normalizer: NormalizerService,
    connectors: list[BaseConnector],
) -> DiscoveryAgent:
    @contextmanager
    def scope() -> Any:
        yield session  # reuse the test's in-memory session; no commit needed

    return DiscoveryAgent(
        settings,
        normalizer=normalizer,
        connectors=connectors,
        clock=lambda: NOW,
        session_scope_factory=scope,
    )


def test_run_persists_new_tenders_and_reports(
    session: Session, settings: Settings, normalizer: NormalizerService
) -> None:
    connectors = [
        _StubConnector(settings, normalizer, source="GeM", records=[_raw("GeM", "G1")]),
        _StubConnector(
            settings, normalizer, source="CPPP", records=[_raw("CPPP", "C1")]
        ),
    ]
    report = _agent(session, settings, normalizer, connectors).run()

    assert report.status == "completed"
    by_source = {s.source: s for s in report.sources}
    assert by_source["GeM"].new == 1 and by_source["GeM"].discovered == 1
    assert by_source["CPPP"].new == 1

    _, total = TenderRepository(session).list_tenders()
    assert total == 2


def test_connector_failure_is_isolated(
    session: Session, settings: Settings, normalizer: NormalizerService
) -> None:
    connectors = [
        _ExplodingConnector(settings, normalizer),
        _StubConnector(settings, normalizer, source="GeM", records=[_raw("GeM", "G1")]),
    ]
    report = _agent(session, settings, normalizer, connectors).run()

    by_source = {s.source: s for s in report.sources}
    assert by_source["BROKEN"].failed == 1
    assert by_source["BROKEN"].errors  # error recorded
    assert by_source["GeM"].new == 1  # healthy connector still ran

    _, total = TenderRepository(session).list_tenders()
    assert total == 1


def test_second_run_updates_not_duplicates(
    session: Session, settings: Settings, normalizer: NormalizerService
) -> None:
    first = [
        _StubConnector(settings, normalizer, source="GeM", records=[_raw("GeM", "G1")])
    ]
    _agent(session, settings, normalizer, first).run()

    changed = [
        _StubConnector(
            settings,
            normalizer,
            source="GeM",
            records=[_raw("GeM", "G1", title="Tender G1 revised")],
        )
    ]
    report = _agent(session, settings, normalizer, changed).run()

    by_source = {s.source: s for s in report.sources}
    assert by_source["GeM"].updated == 1
    assert by_source["GeM"].new == 0
    _, total = TenderRepository(session).list_tenders()
    assert total == 1  # no duplicate
