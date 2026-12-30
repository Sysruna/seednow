"""Basic secret / private-host leak scanner used by CI (stdlib only)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}")),
    ("github_fine_grained_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("service_key_value", re.compile(r"(?:serviceKey|crtfcKey)=[A-Za-z0-9%_\-]{16,}")),
    ("service_key_json", re.compile(r'"(?:serviceKey|crtfcKey)"\s*:\s*"[A-Za-z0-9%_\-]{16,}"')),
    (
        "private_ip",
        re.compile(
            r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
        ),
    ),
]

SKIP_DIRS = {".git", "dist", "__pycache__", ".pytest_cache", "node_modules", ".venv", "build", ".mypy_cache", ".cache"}
TEXT_SUFFIXES = {
    ".md", ".txt", ".py", ".yml", ".yaml", ".json", ".jsonl", ".toml", ".cfg", ".ini",
    ".sh", ".xml", ".ics", ".html", ".css", ".js", ".example", ".gitignore", ".dockerignore",
}


def _iter_files(paths: Iterable[str | Path]):
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            yield p
            continue
        if not p.is_dir():
            continue
        for f in sorted(p.rglob("*")):
            if not f.is_file():
                continue
            if any(part in SKIP_DIRS for part in f.parts):
                continue
            if f.name == ".env" or (f.name.startswith(".env.") and f.name != ".env.example"):
                yield f
                continue
            if f.suffix.lower() in TEXT_SUFFIXES or f.name in ("Dockerfile", "Makefile", ".gitignore", ".dockerignore"):
                yield f


def scan(paths: Iterable[str | Path] | None = None) -> list[dict[str, object]]:
    roots = list(paths) if paths else [Path(".")]
    findings: list[dict[str, object]] = []
    for f in _iter_files(roots):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule, rx in PATTERNS:
                if rx.search(line):
                    # never echo the matched value
                    findings.append({"file": str(f), "line": lineno, "rule": rule})
    return findings
