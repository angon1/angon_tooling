"""The PR cache (angon.prs): fake gh on PATH with a call log; detached refreshers are waited for."""
import json
import os
import stat
import time

import pytest

from angon import prs

GH_JSON = [
    {"number": 1, "title": "a draft", "url": "https://x/1", "isDraft": True, "mergeable": "MERGEABLE", "headRefName": "b1"},
    {"number": 2, "title": "clash", "url": "https://x/2", "isDraft": False, "mergeable": "CONFLICTING", "headRefName": "b2"},
    {"number": 3, "title": "fine", "url": "https://x/3", "isDraft": False, "mergeable": "MERGEABLE", "headRefName": "b3"},
    {"number": 4, "title": "unknown", "url": "https://x/4", "isDraft": False, "mergeable": "UNKNOWN", "headRefName": "b4"},
]


def fake_gh(tmp_path, monkeypatch, body, name="gh"):
    """A gh script on PATH; every call is appended to calls.log as `<cwd> <args>`."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "calls.log"
    script = bin_dir / name
    script.write_text(f'#!/bin/sh\necho "$PWD $*" >> "{log}"\n{body}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return log


def gh_prints(data):
    return f"cat <<'EOF'\n{json.dumps(data)}\nEOF"


def project(tmp_path, repos=("r1",)):
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": r} for r in repos]}))
    for r in repos:
        (root / r).mkdir()
    return root


def wait_for(path, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


def test_pr_status_mapping():
    assert [prs.pr_status(p) for p in GH_JSON] == ["draft", "conflicts", "mergeable", "open"]
    assert prs.pr_status({}) == "open"


def test_fetch_repo_maps_fields_and_calls_gh_in_repo(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON))
    root = project(tmp_path)
    got = prs.fetch_repo(root / "r1")
    assert got[0] == {"number": 1, "title": "a draft", "url": "https://x/1", "status": "draft", "branch": "b1"}
    assert [p["status"] for p in got] == ["draft", "conflicts", "mergeable", "open"]
    call = log.read_text()
    assert str(root / "r1") in call and "pr list --state open" in call


def test_fetch_repo_gh_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert prs.fetch_repo(tmp_path) == []


@pytest.mark.parametrize("body", ["exit 1", "echo not json", "echo '{\"a\": 1}'", "echo '[{\"number\": 1}]'", "echo 'null'"])
def test_fetch_repo_failing_or_bad_json(tmp_path, monkeypatch, body):
    fake_gh(tmp_path, monkeypatch, body)
    assert prs.fetch_repo(tmp_path) == []


def test_refresh_writes_atomically_and_skips_missing_dirs(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path, ["r1", "r2"])
    (root / "r2").rmdir()
    prs.refresh(root, now=1000.0)
    data = json.loads(prs.state_path(root).read_text())
    assert data["written_at"] == 1000.0 and list(data["repos"]) == ["r1"] and data["repos"]["r1"][0]["number"] == 3
    assert [p.name for p in prs.state_path(root).parent.iterdir()] == ["prs.json"]  # no temp file left


def test_read_fresh_stale_and_too_old(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    assert prs.read(root, now=1000) == {}  # missing
    prs.refresh(root, now=1000)
    assert prs.read(root, now=1010)["r1"][0]["number"] == 3
    assert prs.read(root, now=1000 + prs.SHOW_MAX_AGE)["r1"]  # stale (> TTL) but still shown
    assert prs.read(root, now=1000 + prs.SHOW_MAX_AGE + 1) == {}
    assert prs.read(root, now=900) == {}  # written in the future


def test_read_broken_files(tmp_path):
    root = project(tmp_path)
    path = prs.state_path(root)
    path.parent.mkdir(parents=True)
    for text in ["", "nope", "[1]", '{"written_at": "x", "repos": {}}', '{"written_at": 1}', '{"written_at": true, "repos": {}}']:
        path.write_text(text)
        assert prs.read(root, now=2) == {}


def test_ensure_fresh_spawns_once_per_guard_and_never_waits(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, "sleep 1\n" + gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    t0 = time.time()
    assert prs.ensure_fresh(root) is True
    assert time.time() - t0 < 0.9  # the 1 s gh is not awaited
    assert prs.marker_path(root).exists()
    assert prs.ensure_fresh(root) is False  # inside GUARD
    assert prs.ensure_fresh(root, now=time.time() + 5) is False
    assert wait_for(prs.state_path(root))
    assert log.read_text().count("pr list") == 1
    assert prs.ensure_fresh(root) is False  # fresh now, no marker needed


def test_ensure_fresh_respawns_when_stale_and_guard_over(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    prs.refresh(root, now=1000)
    assert prs.ensure_fresh(root, now=1000 + prs.TTL - 1) is False  # fresh
    later = time.time() + prs.TTL + 1
    assert prs.ensure_fresh(root, now=later) is True  # no marker yet, written_at is old
    assert wait_for(tmp_path / "proj/.claude/angon/state/prs.json") and wait_for_written(root, 1000)
    assert prs.ensure_fresh(root) is False  # fresh again


def test_ensure_fresh_marker_older_than_guard_allows_spawn(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints([]))
    root = project(tmp_path)
    marker = prs.marker_path(root)
    marker.parent.mkdir(parents=True)
    marker.touch()
    os.utime(marker, (time.time() - prs.GUARD - 5,) * 2)
    assert prs.ensure_fresh(root) is True
    assert wait_for(prs.state_path(root))


def wait_for_written(root, old, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if prs.load(root).get("written_at", old) != old:
            return True
        time.sleep(0.05)
    return False


def test_module_entry_refreshes(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[:1]))
    root = project(tmp_path)
    assert prs.main([str(root)]) == 0
    assert prs.read(root)["r1"][0]["status"] == "draft"
    assert prs.main([]) == 2
