"""JSON Schema (Draft 2020-12) loading, validation and revision digests."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from jsonschema import Draft202012Validator

from .util import canonical_json, is_iso_utc, sha256_hex

SCHEMA_VERSION = "kr-startup-grants/v1"
SCHEMA_FILENAME = "grant-record.v1.schema.json"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class SchemaError(ValueError):
    """Raised when a grant record fails schema/compliance validation."""


def find_schema_path() -> Path:
    env = os.environ.get("SEEDNOW_SCHEMA_PATH")
    if env and Path(env).is_file():
        return Path(env)
    candidates = [
        PROJECT_ROOT / "schemas" / SCHEMA_FILENAME,
        Path.cwd() / "schemas" / SCHEMA_FILENAME,
        Path("/app/schemas") / SCHEMA_FILENAME,
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        f"cannot locate schemas/{SCHEMA_FILENAME}; set SEEDNOW_SCHEMA_PATH"
    )


_SCHEMA_CACHE: dict[str, Any] | None = None


def load_schema() -> dict[str, Any]:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        _SCHEMA_CACHE = json.loads(find_schema_path().read_text(encoding="utf-8"))
    return deepcopy(_SCHEMA_CACHE)


def compute_revision_digest(record: dict[str, Any]) -> str:
    """sha256 over the canonical JSON of the record excluding revision_digest."""
    payload = {k: v for k, v in record.items() if k != "revision_digest"}
    return "sha256:" + sha256_hex(canonical_json(payload))


def with_revision_digest(record: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(record)
    out["revision_digest"] = compute_revision_digest(out)
    return out


def _walk_utc_fields(node: Any, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_utc_fields(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_utc_fields(v, f"{path}[{i}]")
    elif isinstance(node, str) and path.endswith("_utc"):
        yield path, node


def structural_errors(record: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(load_schema())
    errors: list[str] = []
    for err in sorted(validator.iter_errors(record), key=lambda e: list(e.absolute_path)):
        loc = ".".join(str(p) for p in err.absolute_path) or "$"
        errors.append(f"{loc}: {err.message}")
    return errors


def semantic_errors(record: Any) -> list[str]:
    """Checks jsonschema cannot express: UTC timestamps, https URLs, digest."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["$: record must be an object"]
    for path, value in _walk_utc_fields(record):
        if not is_iso_utc(value):
            errors.append(f"{path}: must be ISO-8601 UTC (e.g. 2026-12-30T00:00:00Z)")

    def _check_url(value: Any, path: str) -> None:
        if not isinstance(value, str):
            return
        p = urlparse(value)
        if p.scheme != "https" or not p.hostname:
            errors.append(f"{path}: must be an https URL with a host")

    comp = record.get("compliance")
    if isinstance(comp, dict):
        _check_url(comp.get("apply_url"), "compliance.apply_url")
        if comp.get("pii_stripped") is not True:
            errors.append("compliance.pii_stripped: must be true")
    for i, s in enumerate(record.get("sources") or []):
        if isinstance(s, dict):
            _check_url(s.get("url"), f"sources[{i}].url")
    for i, a in enumerate(record.get("attachments_meta") or []):
        if isinstance(a, dict):
            _check_url(a.get("url"), f"attachments_meta[{i}].url")
            if a.get("robots_allowed") is False and a.get("parse_status") not in (
                "skipped_robots_disallowed",
                "manual_check_required",
            ):
                errors.append(
                    f"attachments_meta[{i}]: robots_allowed=false requires parse_status "
                    "skipped_robots_disallowed or manual_check_required"
                )

    digest = record.get("revision_digest")
    if isinstance(digest, str) and digest.startswith("sha256:"):
        expected = compute_revision_digest(record)
        if digest != expected:
            errors.append(
                f"revision_digest: mismatch (got {digest[:19]}…, expected {expected[:19]}…)"
            )
    return errors


def validate_record(record: dict[str, Any]) -> list[str]:
    """Return a list of human-readable validation errors (empty = valid)."""
    return structural_errors(record) + semantic_errors(record)


def assert_valid(record: dict[str, Any]) -> None:
    errors = validate_record(record)
    if errors:
        raise SchemaError("; ".join(errors[:10]))
