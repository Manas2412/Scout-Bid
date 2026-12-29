"""Application configuration.

All settings come from environment variables (``.env`` locally), loaded via
``pydantic-settings``. There are no hardcoded portal URLs anywhere in the code
base — connectors read their endpoints from here. Required values fail fast at
startup if missing.
"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConnectorMode(str, Enum):
    """How connectors obtain their data.

    - ``mock``   — return canned raw records; no HTML, no network (default; CI).
    - ``replay`` — load saved pages and run them through the real parser.
    - ``live``   — Playwright fetches the real portal.
    """

    MOCK = "mock"
    REPLAY = "replay"
    LIVE = "live"


class Settings(BaseSettings):
    """Typed application settings, sourced from the environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # --- Application ---
    app_name: str = "bid-discovery"
    log_level: str = "INFO"
    log_json: bool = True
    # Comma-separated origins allowed by CORS (the Vite dev server by default).
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return CORS origins as a list."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # --- Database ---
    database_url: str = "sqlite:///./bid_discovery.db"

    # --- Connector execution ---
    connector_mode: ConnectorMode = ConnectorMode.MOCK
    default_timeout_seconds: int = 30
    playwright_headless: bool = True
    request_delay_seconds: float = 1.0
    fixtures_dir: Path = Path("./tests/fixtures")

    # --- GeM ---
    gem_source_name: str = "GeM"
    gem_base_url: str = "https://bidplus.gem.gov.in"
    gem_bids_url: str = "https://bidplus.gem.gov.in/all-bids"
    gem_max_pages: int = 3

    # --- CPPP ---
    cppp_source_name: str = "CPPP"
    cppp_base_url: str = "https://eprocure.gov.in"
    cppp_tenders_url: str = "https://eprocure.gov.in/epublish/app"
    cppp_max_pages: int = 3
    # Stable, identifier-based detail URL persisted as ``tender_url`` — built from
    # the tender's own Tender ID at crawl time instead of the homepage's ephemeral
    # ``$DirectLink…sp=<token>`` session link, which expires before ingestion runs
    # (see DECISIONS D30/D31). ``{tender_id}`` is substituted (URL-encoded).
    # Externalised so the exact eprocure permalink scheme can be corrected without
    # a code change.
    cppp_tender_detail_url_template: str = (
        "https://eprocure.gov.in/epublish/app"
        "?page=FrontEndTenderDetails&service=direct&tenderId={tender_id}"
    )

    # --- Qualification (Phase 2, Increment 1) ---
    # Minimum opportunity value in whole rupees (problem statement: > ₹1 Cr).
    min_opportunity_value_inr: int = 10_000_000
    # Versions stamped on qualification output for reproducibility.
    tagging_model_version: str = "rules-v1"
    scoring_model_version: str = "provisional-v1"

    # --- Phase 2 document ingestion (Increment 2) ---
    # Fetch each tender's PDF once, extract text, cache it. Additive and behind a
    # flag so it can be disabled (e.g. offline/CI). When off, emd/location stay
    # empty and classification uses title/department/organisation only.
    document_ingest_enabled: bool = True
    # Sanity cap on stored/used extracted text (characters).
    document_max_chars: int = 200_000

    # --- Phase 2 LLM (Bedrock — Increment 2 part B) ---
    llm_enabled: bool = False
    llm_provider: str = "bedrock"
    llm_temperature: float = 0.0
    # Accepts LLM_MAX_TOKENS or BEDROCK_MAX_TOKENS.
    llm_max_tokens: int = Field(
        default=800,
        validation_alias=AliasChoices("llm_max_tokens", "bedrock_max_tokens"),
    )

    # --- AWS Bedrock credentials + model ---
    # Passed explicitly to boto3 so a `.env` (loaded into Settings, not the
    # process env) still authenticates. Empty falls back to boto3's default
    # credential chain (shared config / IAM role).
    aws_region: str = "us-east-1"
    aws_access_key_id: str = Field(default="", description="AWS access key ID.")
    aws_secret_access_key: str = Field(default="", description="AWS secret key.")
    # Accepts BEDROCK_MODEL_ID or BEDROCK_LLM_MODEL.
    bedrock_model_id: str = Field(
        default="",
        validation_alias=AliasChoices("bedrock_model_id", "bedrock_llm_model"),
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached, process-wide settings instance."""
    return Settings()
