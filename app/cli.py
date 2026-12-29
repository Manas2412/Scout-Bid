"""Command-line entrypoint for running a discovery pipeline out-of-process.

Run directly::

    python -m app.cli discover --out report.json [--run-id <id>]

The trigger service launches this in a **separate process** so Playwright's sync
API executes on that process's main thread — required on Windows, where
launching the browser subprocess from a server worker thread raises
``NotImplementedError`` in asyncio. The resulting ``RunReport`` is written to the
``--out`` path as JSON for the parent process to read.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.agents.discovery import DiscoveryAgent
from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.session import init_db

logger = get_logger(__name__)


def run_discovery(run_id: str | None, out_path: str) -> None:
    """Run the discovery pipeline and write its report to ``out_path``."""
    init_db()  # idempotent; ensures the schema exists when run standalone
    report = DiscoveryAgent(get_settings()).run(run_id=run_id or None)
    Path(out_path).write_text(report.model_dump_json(), encoding="utf-8")
    logger.info("discovery report written", extra={"out": out_path})


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover = subparsers.add_parser("discover", help="Run one discovery pipeline")
    discover.add_argument("--run-id", default=None)
    discover.add_argument("--out", required=True)

    args = parser.parse_args()
    if args.command == "discover":
        run_discovery(args.run_id, args.out)


if __name__ == "__main__":
    main()
