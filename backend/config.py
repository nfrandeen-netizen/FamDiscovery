"""Environment-backed configuration for FamDiscovery."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    claude_model: str
    max_parallel_extractions: int
    chunk_page_size: int
    chunk_threshold_pages: int
    api_max_retries: int
    api_initial_backoff_seconds: float
    samples_dir: Path
    # Zero-retention mode: delete source client documents once the deliverable
    # is produced. Off by default; set PURGE_SOURCES_AFTER_RUN=1 to enable.
    purge_sources_after_run: bool = False

    @classmethod
    def load(cls) -> "Settings":
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Add it to .env or your shell environment."
            )
        return cls(
            anthropic_api_key=api_key,
            claude_model=os.getenv("CLAUDE_MODEL", "claude-haiku-4-5-20251001"),
            max_parallel_extractions=int(os.getenv("MAX_PARALLEL_EXTRACTIONS", "5")),
            chunk_page_size=int(os.getenv("CHUNK_PAGE_SIZE", "50")),
            chunk_threshold_pages=int(os.getenv("CHUNK_THRESHOLD_PAGES", "100")),
            api_max_retries=int(os.getenv("API_MAX_RETRIES", "3")),
            api_initial_backoff_seconds=float(os.getenv("API_INITIAL_BACKOFF_SECONDS", "2.0")),
            samples_dir=PROJECT_ROOT / "samples",
            purge_sources_after_run=os.getenv("PURGE_SOURCES_AFTER_RUN", "").strip() in {"1", "true", "True"},
        )
