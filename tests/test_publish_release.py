# SPDX-License-Identifier: Apache-2.0
"""Offline tests for scripts/publish_release.py — the staged, retrying,
verified replacement for `gh release upload --clobber` in collect.yml.

A fake `gh` stands in for the GitHub CLI so the whole publish flow (asset swap
order, retry/backoff, rollback, post-upload verification) can be exercised
without network access.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/collect.yml").read_text(encoding="utf-8")


def _load_script():
    path = ROOT / "scripts" / "publish_release.py"
    spec = importlib.util.spec_from_file_location("seednow_publish_release", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


PUBLISH = _load_script()
REPO = "Sysruna/seednow"
TAG = "data-latest"
RELEASE_ID = 503199509
EXPECTED_NAMES = [
    "active_founders.jsonl",
    "active_operators.jsonl",
    "upcoming_watchlist.jsonl",
    "tombstones.jsonl",
    "active.json",
    "grants_active.sqlite",
    "manifest.json",
    "active.xml",
    "deadlines.ics",
]
# Distinct byte lengths so a size mismatch between assets is always detectable.
DIST_FILES = {
    "active_founders.jsonl": b'{"canonical_id":"a"}\n',
    "active_operators.jsonl": b'{"canonical_id":"bb"}\n',
    "upcoming_watchlist.jsonl": b'{"canonical_id":"ccc"}\n',
    "tombstones.jsonl": b'{"canonical_id":"dddd"}\n',
    "active.json": b'{"records":[]}',
    "grants_active.sqlite": b"SQLite format 3\x00" + b"\x01" * 40,
    "manifest.json": b'{"counts":{}}\n',
    "feeds/active.xml": b"<rss></rss>\n",
    "feeds/deadlines.ics": b"BEGIN:VCALENDAR\nEND:VCALENDAR\n",
}
NAME_BY_REL = {rel: name for rel, name in PUBLISH.REQUIRED_ASSETS}


class FakeGh:
    """Minimal in-memory GitHub release that speaks the gh CLI commands we use."""

    def __init__(self, *, release_exists: bool = True, old_assets: dict[str, int] | None = None):
        self.release_id = RELEASE_ID if release_exists else None
        self.next_id = 988000000
        self.assets: dict[str, dict] = {}
        self.calls: list[list[str]] = []
        self.queue: list[dict] = []
        for name, size in (old_assets or {}).items():
            self._add(name, size)

    def _add(self, name: str, size: int, *, state: str = "uploaded") -> dict:
        self.next_id += 1
        asset = {"id": self.next_id, "name": name, "size": size, "state": state}
        self.assets[name] = asset
        return asset

    def fail_next(self, contains: str, error: str, *, land: bool = False, times: int = 1) -> None:
        """Make the next matching gh call fail; `land=True` applies it before failing
        (simulates a lost response after the server already stored the asset)."""
        self.queue.append({"contains": contains, "error": error, "land": land, "times": times})

    def __call__(self, argv):
        assert list(argv)[0] == "gh", argv
        cmd = list(argv)[1:]
        self.calls.append(cmd)
        joined = " ".join(cmd)
        for item in self.queue:
            if item["times"] > 0 and item["contains"] in joined:
                item["times"] -= 1
                if item["land"]:
                    self._handle(cmd)
                return SimpleNamespace(returncode=1, stdout="", stderr=item["error"])
        rc, out, err = self._handle(cmd)
        return SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    def _handle(self, cmd: list[str]) -> tuple[int, str, str]:
        if cmd[:2] == ["api", f"repos/{REPO}/releases/tags/{TAG}"]:
            if self.release_id is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            return 0, json.dumps({"id": self.release_id}), ""
        if cmd[:2] == ["release", "create"]:
            if self.release_id is not None:
                return 1, "", "HTTP 422: already_exists"
            self.release_id = RELEASE_ID
            return 0, f"https://github.com/{REPO}/releases/tag/{TAG}", ""
        if cmd[0] == "api" and "/assets?per_page=" in cmd[1]:
            rel_id = int(cmd[1].split("/releases/")[1].split("/")[0])
            if rel_id != self.release_id:
                return 1, "", "gh: Not Found (HTTP 404)"
            return 0, json.dumps(list(self.assets.values())), ""
        if cmd[:3] == ["release", "upload", TAG]:
            src = Path(cmd[3])
            if src.name in self.assets:
                return 1, "", "HTTP 422: Validation Failed (already_exists)"
            self._add(src.name, src.stat().st_size)
            return 0, f"https://github.com/{REPO}/releases/download/{TAG}/{src.name}", ""
        if cmd[:3] == ["release", "delete-asset", TAG]:
            name = cmd[3]
            if name not in self.assets:
                return 1, "", f"asset {name} not found in release {TAG}"
            del self.assets[name]
            return 0, "", ""
        if cmd[0] == "api" and cmd[1:3] == ["-X", "PATCH"] and "/releases/assets/" in cmd[3]:
            asset_id = int(cmd[3].rsplit("/", 1)[1])
            new_name = cmd[5].split("=", 1)[1]
            current = next((a for a in self.assets.values() if a["id"] == asset_id), None)
            if current is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            if new_name in self.assets and self.assets[new_name]["id"] != asset_id:
                return 1, "", "HTTP 422: Validation Failed: already_exists"
            del self.assets[current["name"]]
            current["name"] = new_name
            self.assets[new_name] = current
            return 0, json.dumps(current), ""
        raise AssertionError(f"unexpected gh command: {cmd}")


def _make_dist(tmp_path: Path, *, drops=(), overrides: dict[str, bytes] | None = None) -> Path:
    dist = tmp_path / "dist"
    for rel, data in DIST_FILES.items():
        if rel in drops:
            continue
        p = dist / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for rel, data in (overrides or {}).items():
        p = dist / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return dist


def _publisher(dist: Path, gh, *, sleeps=None, logs=None, **kwargs):
    return PUBLISH.Publisher(
        dist=dist,
        tag=TAG,
        repo=REPO,
        run_id="777",
        run=gh,
        sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
        log=(logs.append if logs is not None else (lambda _m: None)),
        retry_delays=(2, 5),
        **kwargs,
    )


def _index_of(calls: list[list[str]], predicate) -> int:
    hits = [i for i, c in enumerate(calls) if predicate(c)]
    assert len(hits) == 1, hits
    return hits[0]


def test_publish_replaces_all_nine_assets_with_staged_swap(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(
        old_assets={
            "active.json": 111,
            "active_founders.jsonl": 222,
            "active_operators.jsonl": 333,
            "tombstones.jsonl": 444,
            "upcoming_watchlist.jsonl": 555,
            # leftover staged asset from a crashed earlier attempt
            "manifest.json.pending-555": 999,
        }
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    rows = pub.publish()

    assert sleeps == []
    assert len(rows) == 9
    assert sorted(gh.assets) == sorted(EXPECTED_NAMES)
    for rel, name in PUBLISH.REQUIRED_ASSETS:
        assert gh.assets[name]["size"] == (dist / rel).stat().st_size, name
    assert "manifest.json.pending-555" not in gh.assets

    # Nothing in the publish flow uses the destructive clobber upload.
    assert all("--clobber" not in c for c in gh.calls)
    staged_uploads = [c for c in gh.calls if c[:3] == ["release", "upload", TAG]]
    assert len(staged_uploads) == 9
    assert all(".pending-777" in c[3] for c in staged_uploads)

    # Per asset: staged upload completes before the old asset is deleted, and the
    # rename to the final name happens after the delete (new assets skip the delete).
    replaced = {
        "active.json",
        "active_founders.jsonl",
        "active_operators.jsonl",
        "tombstones.jsonl",
        "upcoming_watchlist.jsonl",
    }
    for name in EXPECTED_NAMES:
        upload = _index_of(
            gh.calls,
            lambda c, n=name: c[:3] == ["release", "upload", TAG] and c[3].endswith(f"{n}.pending-777"),
        )
        rename = _index_of(
            gh.calls,
            lambda c, n=name: c[0] == "api" and c[1:3] == ["-X", "PATCH"] and c[5] == f"name={n}",
        )
        assert upload < rename, name
        if name in replaced:
            delete = _index_of(
                gh.calls,
                lambda c, n=name: c[:3] == ["release", "delete-asset", TAG] and c[3] == n,
            )
            assert upload < delete < rename, name
        else:
            assert not any(
                c[:3] == ["release", "delete-asset", TAG] and c[3] == name for c in gh.calls
            ), name

    assert any(m.startswith("PUBLISH_VERIFIED: 9/9") for m in logs)


def test_transient_http_500_on_upload_retries_with_backoff(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={"manifest.json": 5})
    gh.fail_next(
        "manifest.json.pending-777",
        "HTTP 500 (https://api.github.com/repos/Sysruna/seednow/releases/assets/985586608)",
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    pub.publish()

    assert sleeps == [2]
    uploads = [
        c
        for c in gh.calls
        if c[:3] == ["release", "upload", TAG] and c[3].endswith("manifest.json.pending-777")
    ]
    assert len(uploads) == 2
    assert gh.assets["manifest.json"]["size"] == len(DIST_FILES["manifest.json"])
    assert any("retry upload manifest.json.pending-777 in 2s" in m for m in logs)


def test_lost_response_after_upload_landed_does_not_reupload(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={})
    gh.fail_next(
        "manifest.json.pending-777",
        'Post "https://uploads.github.com/...": dial tcp: i/o timeout',
        land=True,
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    pub.publish()

    assert sleeps == []
    uploads = [
        c
        for c in gh.calls
        if c[:3] == ["release", "upload", TAG] and c[3].endswith("manifest.json.pending-777")
    ]
    assert len(uploads) == 1
    assert gh.assets["manifest.json"]["size"] == len(DIST_FILES["manifest.json"])
    assert any("landed despite error" in m for m in logs)


def test_permanent_upload_error_fails_fast_without_retry(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={"manifest.json": 5})
    gh.fail_next(
        "release upload data-latest",
        "HTTP 403: Resource not accessible by integration",
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    with pytest.raises(PUBLISH.PublishError) as exc:
        pub.publish()

    assert sleeps == []
    assert "HTTP 403" in str(exc.value)
    assert len([c for c in gh.calls if c[:2] == ["release", "upload"]]) == 1
    assert gh.assets["manifest.json"]["size"] == 5


def test_delete_http_500_that_actually_deleted_succeeds_on_not_found_retry(tmp_path):
    """Regression for run 53305955399: delete replies HTTP 500 after the server
    already removed the asset; the retry sees 404/"not found" and must count as
    success so the staged copy is renamed to the final name instead of aborting."""
    dist = _make_dist(tmp_path)
    gh = FakeGh(
        old_assets={
            "tombstones.jsonl": len(DIST_FILES["tombstones.jsonl"]),
            "active.json": 111,
        }
    )
    gh.fail_next(
        "delete-asset data-latest tombstones.jsonl",
        "HTTP 500 (https://api.github.com/repos/Sysruna/seednow/releases/assets/988104498)",
        land=True,
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    rows = pub.publish()

    assert sleeps == [2]
    assert len(rows) == 9
    deletes = [
        c
        for c in gh.calls
        if c[:3] == ["release", "delete-asset", TAG] and c[3] == "tombstones.jsonl"
    ]
    assert len(deletes) == 2
    assert sorted(gh.assets) == sorted(EXPECTED_NAMES)
    assert gh.assets["tombstones.jsonl"]["size"] == len(DIST_FILES["tombstones.jsonl"])
    assert not [n for n in gh.assets if ".pending-" in n]
    assert any(m.startswith("PUBLISH_VERIFIED: 9/9") for m in logs)


def test_rename_landed_before_error_is_accepted_despite_followup_conflict(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={})
    # First PATCH applies the rename then loses its response (HTTP 500);
    # the retry then answers a permanent-looking 422 already_exists.
    gh.fail_next("PATCH", "HTTP 500: Internal Server Error", land=True)
    gh.fail_next("PATCH", "HTTP 422: Validation Failed (already_exists)")
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    pub.publish()

    assert sleeps == [2]
    assert sorted(gh.assets) == sorted(EXPECTED_NAMES)
    assert not [n for n in gh.assets if ".pending-" in n]
    assert any("already landed despite error" in m for m in logs)
    assert any(m.startswith("PUBLISH_VERIFIED: 9/9") for m in logs)


def test_transient_rename_error_is_retried(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={})
    gh.fail_next("PATCH", "HTTP 502: Bad Gateway")
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    pub.publish()

    assert 2 in sleeps
    assert sorted(gh.assets) == sorted(EXPECTED_NAMES)
    assert not [n for n in gh.assets if ".pending-" in n]


@pytest.mark.parametrize("case", ["missing", "empty"])
def test_missing_or_empty_artifact_aborts_before_touching_release(tmp_path, case):
    gh = FakeGh(old_assets={"active.json": 10})
    if case == "missing":
        dist = _make_dist(tmp_path, drops=("manifest.json",))
    else:
        dist = _make_dist(tmp_path, overrides={"active_operators.jsonl": b""})
    pub = _publisher(dist, gh)
    with pytest.raises(PUBLISH.PublishError) as exc:
        pub.publish()
    assert "refusing to publish before touching the release" in str(exc.value)
    assert gh.calls == []
    assert list(gh.assets) == ["active.json"]


def test_delete_failure_keeps_old_asset_and_rolls_back_staged(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(old_assets={"active_founders.jsonl": 12345})
    gh.fail_next(
        "delete-asset data-latest active_founders.jsonl",
        "HTTP 403: Resource not accessible by integration",
    )
    sleeps, logs = [], []
    pub = _publisher(dist, gh, sleeps=sleeps, logs=logs)
    with pytest.raises(PUBLISH.PublishError) as exc:
        pub.publish()

    assert "delete asset active_founders.jsonl failed" in str(exc.value)
    assert sleeps == []
    # Previous asset is intact; the staged copy was rolled back.
    assert gh.assets["active_founders.jsonl"]["size"] == 12345
    assert not [n for n in gh.assets if ".pending-" in n]


@pytest.mark.parametrize("corruption", ["missing", "zero", "size", "staged_leftover"])
def test_post_upload_verification_rejects_bad_release(tmp_path, corruption):
    dist = _make_dist(tmp_path)
    items = PUBLISH.Publisher(dist=dist, repo=REPO).prevalidate()
    gh = FakeGh(old_assets={})
    for _path, name, size in items:
        gh._add(name, size)
    if corruption == "missing":
        del gh.assets["deadlines.ics"]
    elif corruption == "zero":
        gh.assets["grants_active.sqlite"]["size"] = 0
    elif corruption == "size":
        gh.assets["manifest.json"]["size"] += 1
    else:
        gh._add("manifest.json.pending-777", 12)

    pub = _publisher(dist, gh)
    with pytest.raises(PUBLISH.PublishError) as exc:
        pub.verify(RELEASE_ID, items)
    msg = str(exc.value)
    assert "post-upload verification failed" in msg
    expected = {
        "missing": "deadlines.ics: missing",
        "zero": "grants_active.sqlite: size is 0",
        "size": "manifest.json: size",
        "staged_leftover": "leftover staged assets: manifest.json.pending-777",
    }[corruption]
    assert expected in msg


def test_creates_missing_release_then_publishes_all_nine(tmp_path):
    dist = _make_dist(tmp_path)
    gh = FakeGh(release_exists=False)
    pub = _publisher(dist, gh)
    pub.publish()

    assert gh.release_id == RELEASE_ID
    assert any(c[:2] == ["release", "create"] for c in gh.calls)
    assert sorted(gh.assets) == sorted(EXPECTED_NAMES)


def test_required_assets_match_build_outputs(built_dist):
    manifest = json.loads((built_dist / "manifest.json").read_text(encoding="utf-8"))
    rels = [rel for rel, _name in PUBLISH.REQUIRED_ASSETS]
    assert sorted(rels) == sorted(list(manifest["files"]) + ["manifest.json"])
    assert [name for _rel, name in PUBLISH.REQUIRED_ASSETS] == EXPECTED_NAMES
    for rel, _name in PUBLISH.REQUIRED_ASSETS:
        assert (built_dist / rel).is_file(), rel


def test_workflow_publishes_through_staged_script_without_clobber():
    publish_step = WORKFLOW.split("Publish data-latest release", 1)[1]
    assert "scripts/publish_release.py" in publish_step
    assert "--clobber" not in publish_step
    assert "gh release upload" not in publish_step
