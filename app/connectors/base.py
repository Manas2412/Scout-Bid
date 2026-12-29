"""The connector contract shared by every source.

A connector's job is to produce ``StandardTender`` objects from one portal. It
never knows about other connectors, and the rest of the application never learns
which portal produced a record.

Interface (per the engineering harness):

- ``crawl()``     — obtain raw documents (or, in mock mode, raw records).
- ``extract()``   — turn raw documents into raw field dicts via the parser.
- ``normalize()`` — validate raw dicts into ``StandardTender`` (invalid dropped).

``discover()`` is the template method that chains the three and returns a
``ConnectorResult`` with discovered/failed counts. Execution mode
(mock / replay / live) is injected via settings; subclasses implement the
mode-specific fetch and the parser hook.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import ConnectorMode, Settings
from app.core.logging import get_logger
from app.schemas.tender import StandardTender
from app.services.normalizer import NormalizationError, NormalizerService

logger = get_logger(__name__)


@dataclass
class ConnectorResult:
    """Outcome of one connector's discovery run."""

    source: str
    tenders: list[StandardTender] = field(default_factory=list)
    discovered: int = 0
    failed: int = 0


class BaseConnector(ABC):
    """Abstract base for all source connectors."""

    def __init__(self, settings: Settings, normalizer: NormalizerService) -> None:
        self._settings = settings
        self._normalizer = normalizer

    # --- identity (subclasses provide) ----------------------------------- #

    @property
    @abstractmethod
    def source(self) -> str:
        """Portal identifier, e.g. ``"GeM"`` or ``"CPPP"``."""

    @property
    @abstractmethod
    def fixture_subdir(self) -> str:
        """Subdirectory under the fixtures dir holding this source's fixtures."""

    # --- interface: crawl / extract / normalize -------------------------- #

    def crawl(self) -> list[Any]:
        """Return raw inputs for extraction, dispatched by execution mode.

        - ``mock``   → canned raw record dicts (parser bypassed),
        - ``replay`` → saved page documents,
        - ``live``   → freshly fetched page documents.
        """
        mode = self._settings.connector_mode
        if mode is ConnectorMode.MOCK:
            return list(self._mock_records())
        if mode is ConnectorMode.REPLAY:
            return list(self._load_replay_pages())
        return list(self._fetch_live_pages())

    def extract(self, crawled: list[Any]) -> list[dict[str, Any]]:
        """Turn crawl output into raw field dicts.

        In mock mode the crawl output is already raw dicts and is returned
        unchanged; otherwise the documents are handed to the parser.
        """
        if self._settings.connector_mode is ConnectorMode.MOCK:
            return [dict(record) for record in crawled]
        return self.parse(crawled)

    def normalize(self, records: list[dict[str, Any]]) -> list[StandardTender]:
        """Validate raw dicts into tenders, dropping (and logging) invalid ones."""
        tenders: list[StandardTender] = []
        for record in records:
            try:
                tenders.append(self._normalizer.normalize(record))
            except NormalizationError as exc:
                logger.warning(
                    "record skipped",
                    extra={"source": self.source, "reason": str(exc)},
                )
        return tenders

    # --- template orchestration ------------------------------------------ #

    def discover(self) -> ConnectorResult:
        """Run crawl → extract → normalize and report counts."""
        crawled = self.crawl()
        records = self.extract(crawled)
        tenders = self.normalize(records)
        return ConnectorResult(
            source=self.source,
            tenders=tenders,
            discovered=len(records),
            failed=len(records) - len(tenders),
        )

    # --- mode-specific hooks (subclasses provide) ------------------------ #

    @abstractmethod
    def _mock_records(self) -> list[dict[str, Any]]:
        """Return canned raw records for mock mode."""

    @abstractmethod
    def _fetch_live_pages(self) -> list[Any]:
        """Fetch live page documents (Playwright)."""

    @abstractmethod
    def parse(self, documents: list[Any]) -> list[dict[str, Any]]:
        """Parse page documents into raw field dicts."""

    def _load_replay_pages(self) -> list[str]:
        """Read saved HTML pages from ``<fixtures>/<subdir>/pages/*.html``."""
        pages_dir = self._fixture_dir() / "pages"
        if not pages_dir.exists():
            logger.warning(
                "no replay fixtures",
                extra={"source": self.source, "dir": str(pages_dir)},
            )
            return []
        return [p.read_text(encoding="utf-8") for p in sorted(pages_dir.glob("*.html"))]

    # --- fixture helpers -------------------------------------------------- #

    def _fixture_dir(self) -> Path:
        return Path(self._settings.fixtures_dir) / self.fixture_subdir

    def _read_fixture_json(self, filename: str) -> Any:
        path = self._fixture_dir() / filename
        return json.loads(path.read_text(encoding="utf-8"))
