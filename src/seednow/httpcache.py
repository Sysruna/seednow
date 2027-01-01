"""Disk HTTP response cache with TTL + conditional revalidation.

Saves public-API call quota (data.go.kr / bizinfo daily limits) while keeping
the collector's behaviour identical for callers:

  - entries live under ``.cache/http/`` (gitignored; restored/saved by
    ``actions/cache@v5`` in ``collect.yml``)
  - the cache key and file name are a sha256 of the request URL **after secret
    query parameters (serviceKey, crtfcKey, ...) are replaced with REDACTED**,
    so no API key ever lands in a file name, file content, stat or log line
  - a fresh entry (age < TTL) is served with no network call at all
  - a stale entry is revalidated with ``If-None-Match`` / ``If-Modified-Since``
    when the upstream sent validators; HTTP 304 refreshes the entry without
    re-downloading the body
  - only 200 responses with a body are stored; errors leave any previous entry
    untouched so the adapter's own fail-closed path still runs

TTL defaults: list/search endpoints 6 h, detail endpoints 24 h. Override with
``SEEDNOW_CACHE_TTL_LIST`` / ``SEEDNOW_CACHE_TTL_DETAIL`` (seconds),
``SEEDNOW_CACHE_DIR`` and ``SEEDNOW_CACHE_DISABLED=1``.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .adapters.base import default_post_request, default_request

DEFAULT_CACHE_DIR = ".cache/http"
DEFAULT_TTL_LIST_S = 6 * 60 * 60
DEFAULT_TTL_DETAIL_S = 24 * 60 * 60
# Responses larger than this are returned but not persisted (keeps cache files sane).
MAX_ENTRY_BODY_CHARS = 8_000_000
ENTRY_VERSION = 1
REDACTED = "REDACTED"

# Parameter names whose values are credentials. Matching is case-insensitive and
# also catches any name ending in key/token/secret/pwd/password (serviceKey,
# crtfcKey, apiKey, authKey, access_token, ...).
_SECRET_PARAM_NAMES = {
    "key",
    "apikey",
    "api_key",
    "authkey",
    "auth_key",
    "servicekey",
    "service_key",
    "crtfckey",
    "token",
    "secret",
    "password",
    "pwd",
}
_SECRET_PARAM_SUFFIXES = ("key", "token", "secret", "password", "pwd")
_TRUTHY = {"1", "true", "yes", "on"}


def _is_secret_param(name: str) -> bool:
    n = name.strip().lower()
    return n in _SECRET_PARAM_NAMES or n.endswith(_SECRET_PARAM_SUFFIXES)


def sanitize_url(url: str) -> str:
    """Return the URL with secret query parameter values redacted and the query
    sorted, so it is safe to use as a cache identity and to store on disk."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    safe_pairs = [(k, REDACTED if _is_secret_param(k) else v) for k, v in pairs]
    safe_pairs.sort(key=lambda kv: (kv[0], kv[1]))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(safe_pairs), ""))


def cache_key(url: str) -> str:
    """Stable sha256 hex identity of a request URL that never depends on the
    value of a secret query parameter."""
    return hashlib.sha256(sanitize_url(url).encode("utf-8")).hexdigest()


def classify(url: str) -> str:
    """'detail' for per-item detail endpoints, 'list' for everything else.

    SAM.gov's search endpoint also uses the long (24h) TTL: its personal API
    key allows only ~10 requests/day, so a cached response must cover the
    whole 6-hourly collect cycle without another call.
    """
    parts = urlsplit(url)
    if parts.netloc.lower() == "api.sam.gov":
        return "detail"
    path = parts.path.lower()
    return "detail" if ("detail" in path or "fetchopportunity" in path) else "list"


def cache_key_post(url: str, body: str = "") -> str:
    """Cache identity for a POST request: sanitized URL plus a sha256 of the
    request body (never the raw body), so different query bodies on the same
    endpoint get separate entries."""
    safe = sanitize_url(url)
    body_hash = hashlib.sha256((body or "").encode("utf-8")).hexdigest()
    return hashlib.sha256(f"POST\n{safe}\n{body_hash}".encode("utf-8")).hexdigest()


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUTHY


Transport = Callable[[str, int, dict[str, str] | None], tuple[int, str, dict[str, str]]]
PostTransport = Callable[[str, int, dict[str, str] | None, str, str], tuple[int, str, dict[str, str]]]


class CachedFetcher:
    """Callable with the adapter fetcher signature ``(url, timeout) -> (status, body)``.

    ``.post(url, body, timeout, content_type) -> (status, body)`` covers the
    keyless POST-only global APIs with the same TTL/revalidation policy.
    """

    def __init__(
        self,
        *,
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        ttl_list: int = DEFAULT_TTL_LIST_S,
        ttl_detail: int = DEFAULT_TTL_DETAIL_S,
        transport: Transport | None = None,
        post_transport: PostTransport | None = None,
        clock: Callable[[], float] = time.time,
        enabled: bool = True,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.ttl_list = int(ttl_list)
        self.ttl_detail = int(ttl_detail)
        self.transport: Transport = transport or default_request
        self.post_transport: PostTransport = post_transport or default_post_request
        self.clock = clock
        self.enabled = enabled
        self.stats: dict[str, int | bool] = {
            "enabled": enabled,
            "hits": 0,
            "revalidated": 0,
            "misses": 0,
            "errors": 0,
            "network_calls": 0,
            "write_errors": 0,
        }

    @classmethod
    def from_env(
        cls,
        *,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> "CachedFetcher":
        return cls(
            cache_dir=os.environ.get("SEEDNOW_CACHE_DIR", "").strip() or DEFAULT_CACHE_DIR,
            ttl_list=_env_int("SEEDNOW_CACHE_TTL_LIST", DEFAULT_TTL_LIST_S),
            ttl_detail=_env_int("SEEDNOW_CACHE_TTL_DETAIL", DEFAULT_TTL_DETAIL_S),
            transport=transport,
            clock=clock,
            enabled=not _env_flag("SEEDNOW_CACHE_DISABLED"),
        )

    def _entry_path(self, key: str) -> Path:
        return self.cache_dir / key[:2] / f"{key}.json"

    def _load(self, key: str) -> dict[str, Any] | None:
        path = self._entry_path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if data.get("key") != key or not isinstance(data.get("body"), str):
            return None
        try:
            data["fetched_at"] = float(data.get("fetched_at", 0))
        except (TypeError, ValueError):
            return None
        return data

    def _save(self, key: str, entry: dict[str, Any]) -> None:
        if len(entry.get("body", "")) > MAX_ENTRY_BODY_CHARS:
            return
        path = self._entry_path(key)
        tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            self.stats["write_errors"] = int(self.stats["write_errors"]) + 1
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _call_transport(
        self, url: str, timeout: int, headers: dict[str, str] | None
    ) -> tuple[int, str, dict[str, str]]:
        self.stats["network_calls"] = int(self.stats["network_calls"]) + 1
        try:
            status, body, resp_headers = self.transport(url, timeout, headers)
        except Exception:
            return 0, "", {}
        return int(status), body or "", resp_headers or {}

    def _call_post_transport(
        self,
        url: str,
        timeout: int,
        headers: dict[str, str] | None,
        body: str,
        content_type: str,
    ) -> tuple[int, str, dict[str, str]]:
        self.stats["network_calls"] = int(self.stats["network_calls"]) + 1
        try:
            status, text, resp_headers = self.post_transport(url, timeout, headers, body, content_type)
        except Exception:
            return 0, "", {}
        return int(status), text or "", resp_headers or {}

    def __call__(self, url: str, timeout: int = 20) -> tuple[int, str]:
        return self._request("GET", url, timeout)

    def post(
        self, url: str, body: str = "", timeout: int = 20, content_type: str = "application/json"
    ) -> tuple[int, str]:
        return self._request("POST", url, timeout, body=body, content_type=content_type)

    def _request(
        self,
        method: str,
        url: str,
        timeout: int,
        *,
        body: str = "",
        content_type: str = "application/json",
    ) -> tuple[int, str]:
        is_post = method == "POST"
        if not self.enabled:
            if is_post:
                status, text, _ = self._call_post_transport(url, timeout, None, body, content_type)
                return status, text
            status, text, _ = self._call_transport(url, timeout, None)
            return status, text

        safe_url = sanitize_url(url)
        key = cache_key_post(safe_url, body) if is_post else cache_key(safe_url)
        kind = classify(safe_url)
        ttl = self.ttl_detail if kind == "detail" else self.ttl_list
        now = self.clock()
        entry = self._load(key)

        if entry is not None:
            age = now - entry["fetched_at"]
            if 0 <= age < ttl:
                self.stats["hits"] = int(self.stats["hits"]) + 1
                return 200, entry["body"]

        headers: dict[str, str] = {}
        if entry is not None:
            if entry.get("etag"):
                headers["If-None-Match"] = str(entry["etag"])
            if entry.get("last_modified"):
                headers["If-Modified-Since"] = str(entry["last_modified"])

        if is_post:
            status, resp_body, resp_headers = self._call_post_transport(
                url, timeout, headers or None, body, content_type
            )
        else:
            status, resp_body, resp_headers = self._call_transport(url, timeout, headers or None)

        if status == 304 and entry is not None:
            self.stats["revalidated"] = int(self.stats["revalidated"]) + 1
            entry["fetched_at"] = now
            if resp_headers.get("etag"):
                entry["etag"] = resp_headers["etag"]
            if resp_headers.get("last_modified"):
                entry["last_modified"] = resp_headers["last_modified"]
            self._save(key, entry)
            return 200, entry["body"]

        if status == 200 and resp_body:
            self.stats["misses"] = int(self.stats["misses"]) + 1
            fresh = {
                "version": ENTRY_VERSION,
                "key": key,
                "url": safe_url,
                "method": method,
                "kind": kind,
                "status": 200,
                "etag": resp_headers.get("etag"),
                "last_modified": resp_headers.get("last_modified"),
                "fetched_at": now,
                "body": resp_body,
            }
            if is_post:
                fresh["body_sha256"] = hashlib.sha256((body or "").encode("utf-8")).hexdigest()
            self._save(key, fresh)
            return 200, resp_body

        self.stats["errors"] = int(self.stats["errors"]) + 1
        return status, resp_body
