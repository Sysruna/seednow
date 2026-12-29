from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path

import pytest

from seednow import build as builder
from seednow.adapters import l5_yaml

ROOT = Path(__file__).resolve().parents[1]
ENTITIES = ROOT / "entities"
NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def now() -> datetime:
    return NOW


@pytest.fixture(scope="session")
def entity_records() -> list[dict]:
    records, errors = l5_yaml.load_entities(ENTITIES, now=NOW)
    assert errors == [], errors
    return records


@pytest.fixture(scope="session")
def sample_record(entity_records) -> dict:
    return copy.deepcopy(next(r for r in entity_records if r["canonical_id"] == "global-nvidia-inception"))


@pytest.fixture(scope="session")
def built_dist(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("seednow-dist")
    builder.build(ENTITIES, out, now=NOW)
    return out
