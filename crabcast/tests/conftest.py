import json
import os
import sys
from pathlib import Path

import pytest

# Tests import the app package directly from the crabcast project root.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixture_text():
    def load(name: str) -> str:
        return (FIXTURES / name).read_text()

    return load


@pytest.fixture
def fixture_json():
    def load(name: str):
        return json.loads((FIXTURES / name).read_text())

    return load


@pytest.fixture
def demo_env(monkeypatch):
    """Run a test with the offline data sources active."""
    monkeypatch.setenv("CRABCAST_DEMO", "1")
    yield
    monkeypatch.delenv("CRABCAST_DEMO", raising=False)
