#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Publish the built dist/ artifacts to the `data-latest` GitHub Release safely.

Background: `gh release upload --clobber` deletes each existing asset *before*
uploading its replacement. If GitHub returns a transient API error (e.g. HTTP 500
in run 53258734989) between those two calls, the release is left with missing or
stale assets. This script replaces that single clobber call with a staged,
retrying, verified publish:

1. Fail-closed local check: all 9 required build artifacts must exist and be
   non-empty *before* the release is touched at all.
2. For each asset, upload the new bytes under a temporary staged name
   (`<name>.pending-<run-id>`). The currently published asset stays in place
   and downloadable while its replacement uploads.
3. Only after the staged upload is confirmed (name + exact byte size) is the
   old asset deleted and the staged one renamed to the final asset name, so the
   public URLs `releases/download/data-latest/<name>` never change. Deleting
   the old asset is idempotent: if it is already gone (HTTP 404 / "not found",
   e.g. a transient HTTP 500 whose response was lost after GitHub did delete
   it), that counts as success and the rename proceeds.
4. Every GitHub call is retried with exponential backoff on transient failures
   (HTTP 5xx / 429 / network timeouts). Permanent 4xx errors fail fast. If an
   upload's or rename's response was lost after the change landed, the retry /
   reconciliation notices the resulting state and continues instead of redoing
   the work or failing on the follow-up error.
5. After publishing, the release asset list is re-read and all 9 required
   assets must be present, non-empty, `uploaded`, and exactly the local byte
   size. Any mismatch fails the job with a clear list of problems.

Needs the `gh` CLI authenticated through GH_TOKEN with contents:write.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

# (path inside --dist, name of the release asset). These 9 assets are the
# published contract of `data-latest`; `feeds/*` files are flattened so their
# URLs stay releases/download/data-latest/active.xml and .../deadlines.ics.
REQUIRED_ASSETS: tuple[tuple[str, str], ...] = (
    ("active_founders.jsonl", "active_founders.jsonl"),
    ("active_operators.jsonl", "active_operators.jsonl"),
    ("upcoming_watchlist.jsonl", "upcoming_watchlist.jsonl"),
    ("tombstones.jsonl", "tombstones.jsonl"),
    ("active.json", "active.json"),
    ("grants_active.sqlite", "grants_active.sqlite"),
    ("manifest.json", "manifest.json"),
    ("feeds/active.xml", "active.xml"),
    ("feeds/deadlines.ics", "deadlines.ics"),
)

STAGED_MARKER = ".pending-"
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (2, 5, 10, 20, 30)
TRANSIENT_RE = re.compile(
    r"(?i)(HTTP 5\d\d|HTTP 429|timeout|timed out|connection (reset|refused|aborted)|"
    r"\bEOF\b|TLS handshake|temporary failure|rate limit|secondary rate)"
)
HTTP_STATUS_RE = re.compile(r"\bHTTP (\d{3})\b")


class PublishError(RuntimeError):
    """Fatal publish error (already retried when it was a transient failure)."""


def _http_status(text: str) -> int | None:
    match = HTTP_STATUS_RE.search(text)
    return int(match.group(1)) if match else None


def _default_run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), capture_output=True, text=True)


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


class Publisher:
    def __init__(
        self,
        *,
        dist: str | Path,
        tag: str = "data-latest",
        repo: str | None = None,
        run_id: str | None = None,
        run: Callable[[Sequence[str]], subprocess.CompletedProcess[str]] = _default_run,
        sleep: Callable[[float], None] = time.sleep,
        retry_delays: Sequence[float] = DEFAULT_RETRY_DELAYS,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.dist = Path(dist)
        self.tag = tag
        self.repo = repo or os.environ.get("GITHUB_REPOSITORY") or ""
        raw_run_id = run_id or os.environ.get("GITHUB_RUN_ID") or "local"
        self.run_id = re.sub(r"[^A-Za-z0-9_.-]", "-", str(raw_run_id)) or "local"
        self.run = run
        self.sleep = sleep
        self.retry_delays = tuple(retry_delays)
        self.log = log or (lambda msg: print(msg, flush=True))
        self.notes = (
            f"Auto-built by collect.yml from {os.environ.get('GITHUB_SHA') or 'manual run'}. "
            "Data: CC BY 4.0 (SeedNow / Sysruna)."
        )

    # ------------------------------------------------------------------ gh calls
    def _gh(self, args: list[str], *, what: str, allow_missing: bool = False) -> str:
        """Run `gh <args>` with retries on transient API / network failures."""
        attempts = len(self.retry_delays) + 1
        last = ""
        for attempt in range(1, attempts + 1):
            proc = self.run(["gh", *args])
            if proc.returncode == 0:
                return proc.stdout or ""
            text = "\n".join(x for x in (proc.stderr, proc.stdout) if x).strip()
            if allow_missing and (
                _http_status(text) == 404 or "not found" in text.lower()
            ):
                return ""
            last = _first_line(text) or f"gh exited {proc.returncode}"
            transient = bool(TRANSIENT_RE.search(text))
            if not transient or attempt == attempts:
                raise PublishError(f"{what} failed (attempt {attempt}/{attempts}): {last}")
            delay = self.retry_delays[min(attempt - 1, len(self.retry_delays) - 1)]
            self.log(f"  retry {what} in {delay}s after transient error: {last}")
            self.sleep(delay)
        raise PublishError(f"{what} failed: {last}")

    def ensure_release(self) -> int:
        body = self._gh(
            ["api", f"repos/{self.repo}/releases/tags/{self.tag}"],
            what=f"look up release {self.tag}",
            allow_missing=True,
        )
        if body.strip():
            return int(json.loads(body)["id"])
        self.log(f"release {self.tag} not found; creating it")
        try:
            self._gh(
                [
                    "release",
                    "create",
                    self.tag,
                    "-R",
                    self.repo,
                    "--title",
                    "SeedNow data (latest)",
                    "--notes",
                    self.notes,
                ],
                what=f"create release {self.tag}",
            )
        except PublishError as exc:
            # Another run may have created the release at the same moment.
            body = self._gh(
                ["api", f"repos/{self.repo}/releases/tags/{self.tag}"],
                what=f"look up release {self.tag}",
                allow_missing=True,
            )
            if not body.strip():
                raise exc
            return int(json.loads(body)["id"])
        body = self._gh(
            ["api", f"repos/{self.repo}/releases/tags/{self.tag}"],
            what=f"look up release {self.tag}",
        )
        return int(json.loads(body)["id"])

    def list_assets(self, release_id: int) -> list[dict[str, Any]]:
        assets: list[dict[str, Any]] = []
        page = 1
        while True:
            body = self._gh(
                [
                    "api",
                    f"repos/{self.repo}/releases/{release_id}/assets?per_page=100&page={page}",
                ],
                what="list release assets",
            )
            chunk = json.loads(body or "[]")
            assets.extend(chunk)
            if len(chunk) < 100:
                return assets
            page += 1

    def delete_asset(self, name: str, *, missing_ok: bool = False) -> None:
        self._gh(
            ["release", "delete-asset", self.tag, name, "-R", self.repo, "--yes"],
            what=f"delete asset {name}",
            allow_missing=missing_ok,
        )

    def rename_asset(self, asset_id: int, new_name: str) -> None:
        self._gh(
            [
                "api",
                "-X",
                "PATCH",
                f"repos/{self.repo}/releases/assets/{asset_id}",
                "-f",
                f"name={new_name}",
            ],
            what=f"rename asset {asset_id} to {new_name}",
        )

    # ------------------------------------------------------------- publish steps
    def prevalidate(self) -> list[tuple[Path, str, int]]:
        """Fail closed before any GitHub call when a build artifact is missing or empty."""
        items: list[tuple[Path, str, int]] = []
        problems: list[str] = []
        for rel, name in REQUIRED_ASSETS:
            path = self.dist / rel
            if not path.is_file():
                problems.append(f"{path}: missing")
                continue
            size = path.stat().st_size
            if size <= 0:
                problems.append(
                    f"{path}: 0 bytes (GitHub rejects empty release assets; build output looks broken)"
                )
                continue
            items.append((path, name, size))
        if problems:
            raise PublishError(
                "refusing to publish before touching the release — "
                "required build artifact problem: " + "; ".join(problems)
            )
        return items

    def _staged_landed(self, release_id: int, staged_name: str, expected_size: int) -> bool:
        try:
            assets = {a["name"]: a for a in self.list_assets(release_id)}
        except PublishError:
            return False
        current = assets.get(staged_name)
        return bool(current) and int(current.get("size") or 0) == expected_size

    def _rename_landed(
        self, release_id: int, staged: dict[str, Any], name: str, expected_size: int
    ) -> bool:
        """True when the staged asset (same id) already carries its final name.

        A PATCH rename keeps the asset id, so if a transient error's response was
        lost after GitHub applied the rename, the release already holds the new
        bytes under `name`. A later retry may then fail (e.g. HTTP 422 already
        exists / 404) even though the desired state is reached.
        """
        try:
            assets = {a["name"]: a for a in self.list_assets(release_id)}
            landed = assets.get(name)
        except PublishError:
            return False
        return (
            bool(landed)
            and int(landed.get("id") or 0) == int(staged.get("id") or 0)
            and int(landed.get("size") or 0) == expected_size
        )

    def upload_staged(
        self, release_id: int, staged_path: Path, staged_name: str, expected_size: int
    ) -> None:
        attempts = len(self.retry_delays) + 1
        last = ""
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                # Confirm the previous attempt did not land before uploading again.
                assets = {a["name"]: a for a in self.list_assets(release_id)}
                current = assets.get(staged_name)
                if current and int(current.get("size") or 0) == expected_size:
                    self.log(
                        f"  staged asset {staged_name} is already uploaded "
                        f"({expected_size} bytes); not re-uploading"
                    )
                    return
                if current:
                    self.delete_asset(staged_name, missing_ok=True)
            proc = self.run(
                ["gh", "release", "upload", self.tag, str(staged_path), "-R", self.repo]
            )
            if proc.returncode == 0:
                return
            text = "\n".join(x for x in (proc.stderr, proc.stdout) if x).strip()
            last = _first_line(text) or f"gh exited {proc.returncode}"
            # A lost response can hide a successful upload: check before retrying/failing.
            if self._staged_landed(release_id, staged_name, expected_size):
                self.log(
                    f"  staged upload for {staged_name} landed despite error: {last}"
                )
                return
            transient = bool(TRANSIENT_RE.search(text))
            if not transient or attempt == attempts:
                raise PublishError(
                    f"upload stage for {staged_name} failed "
                    f"(attempt {attempt}/{attempts}): {last}"
                )
            delay = self.retry_delays[min(attempt - 1, len(self.retry_delays) - 1)]
            self.log(f"  retry upload {staged_name} in {delay}s after transient error: {last}")
            self.sleep(delay)
        raise PublishError(f"upload stage for {staged_name} failed: {last}")

    def publish_one(
        self, release_id: int, local_path: Path, name: str, size: int, workdir: Path
    ) -> None:
        staged_name = f"{name}{STAGED_MARKER}{self.run_id}"
        staged_path = workdir / staged_name
        shutil.copyfile(local_path, staged_path)
        self.upload_staged(release_id, staged_path, staged_name, size)
        assets = {a["name"]: a for a in self.list_assets(release_id)}
        staged = assets.get(staged_name)
        if (
            not staged
            or int(staged.get("size") or 0) != size
            or str(staged.get("state") or "uploaded") != "uploaded"
        ):
            raise PublishError(
                f"staged asset {staged_name} missing, incomplete or wrong size after upload: {staged}"
            )
        if name in assets:
            # Deleting the old asset is idempotent: GitHub may have applied an
            # earlier delete attempt that answered with a transient HTTP 500, so
            # the retry can see 404 / "not found". Treat that as success and go
            # on to rename the staged copy to the final name.
            try:
                self.delete_asset(name, missing_ok=True)
            except PublishError:
                # Roll the staged copy back so the release keeps its previous asset.
                try:
                    self.delete_asset(staged_name, missing_ok=True)
                except PublishError:
                    pass
                raise
        try:
            self.rename_asset(int(staged["id"]), name)
        except PublishError as exc:
            if self._rename_landed(release_id, staged, name, size):
                self.log(
                    f"  rename of {staged_name} to {name} already landed despite error: {exc}"
                )
            else:
                raise PublishError(
                    f"renaming staged asset {staged_name} to {name} failed: {exc} "
                    f"(the new bytes remain in the release as {staged_name})"
                ) from exc
        self.log(f"published {name} ({size} bytes)")

    def verify(
        self, release_id: int, local: list[tuple[Path, str, int]]
    ) -> list[dict[str, Any]]:
        assets = {a["name"]: a for a in self.list_assets(release_id)}
        problems: list[str] = []
        ok_assets: list[dict[str, Any]] = []
        for _path, name, size in local:
            asset = assets.get(name)
            if asset is None:
                problems.append(f"{name}: missing")
                continue
            remote_size = int(asset.get("size") or 0)
            state = str(asset.get("state") or "uploaded")
            if remote_size <= 0:
                problems.append(f"{name}: size is {remote_size} (must be > 0)")
            elif remote_size != size:
                problems.append(f"{name}: size {remote_size} != local {size}")
            elif state != "uploaded":
                problems.append(f"{name}: state is {state}")
            else:
                ok_assets.append(asset)
        leftover = sorted(n for n in assets if STAGED_MARKER in n)
        if leftover:
            problems.append("leftover staged assets: " + ", ".join(leftover))
        if problems:
            raise PublishError(
                "post-upload verification failed: " + "; ".join(problems)
            )
        self.log(
            f"PUBLISH_VERIFIED: {len(ok_assets)}/{len(local)} required assets present "
            f"on release {self.tag} with matching sizes"
        )
        for asset in sorted(ok_assets, key=lambda a: str(a["name"])):
            self.log(f"  ok {asset['name']}: {asset['size']} bytes (id {asset['id']})")
        return ok_assets

    def publish(self) -> list[dict[str, Any]]:
        if not self.repo:
            raise PublishError("repository is not set (use --repo or GITHUB_REPOSITORY)")
        local = self.prevalidate()
        release_id = self.ensure_release()
        stale = [
            a for a in self.list_assets(release_id) if STAGED_MARKER in str(a.get("name", ""))
        ]
        for asset in stale:
            self.log(f"removing stale staged asset from an earlier attempt: {asset['name']}")
            self.delete_asset(str(asset["name"]), missing_ok=True)
        with tempfile.TemporaryDirectory(prefix="seednow-publish-") as tmp:
            for path, name, size in local:
                self.publish_one(release_id, path, name, size, Path(tmp))
        return self.verify(release_id, local)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dist", default="dist", help="build output directory (default: dist)")
    parser.add_argument("--tag", default="data-latest", help="release tag (default: data-latest)")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="owner/name (default: $GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--run-id",
        default=os.environ.get("GITHUB_RUN_ID", "local"),
        help="suffix for temporary staged asset names (default: $GITHUB_RUN_ID)",
    )
    ns = parser.parse_args(argv)
    publisher = Publisher(dist=ns.dist, tag=ns.tag, repo=ns.repo, run_id=ns.run_id)
    try:
        publisher.publish()
    except PublishError as exc:
        print(f"PUBLISH_FAILED: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
