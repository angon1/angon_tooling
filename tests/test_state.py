"""Runtime state under .claude/angon/state/: owners declared in component.json, pruned by render (ADR 0022)."""
import json
import os
from pathlib import Path, PurePosixPath

import pytest

from angon import context, patterns, prs, sessions, usage
from angon.components import load_dir
from angon.contracts import check
from angon.render.state import STATE_MAX_AGE, prune_state
from conftest import TOOLING

STATE = Path(".claude/angon/state")
NOW = 1_800_000_000.0
DAY = 86400


def declared():
    """{component: state patterns} of the upstream components."""
    return {n: c.state for n, c in load_dir(TOOLING / "components").items()}


def owners(rel):
    from fnmatch import fnmatchcase
    return {n for n, patterns in declared().items() if any(fnmatchcase(rel, p) for p in patterns)}


@pytest.mark.parametrize("path, owner", [
    (usage.state_path("P"), {"hud"}),
    (usage.warned_path("P", "s1"), {"hud"}),
    (prs.state_path("P"), {"hud"}),
    (prs.marker_path("P"), {"hud"}),
    (Path("P") / sessions.DIR_REL / "s1", {"hud", "session-status"}),
    (Path(context.state_file("P", "s1")), {"handoff"}),
    (Path("P") / check.STATE_REL, {"tasks"}),
    (Path(patterns.state_path("P")), {"patterns"}),
])
def test_every_state_path_the_library_writes_is_declared_by_its_writer(path, owner):
    rel = PurePosixPath(Path(path).relative_to(Path("P") / STATE)).as_posix()
    assert owners(rel) == owner, rel


def make(state_dir, rel, age_days=0.0):
    p = state_dir / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{}")
    t = NOW - age_days * DAY
    os.utime(p, (t, t))
    return p


def test_undeclared_files_and_temp_files_are_removed(tmp_path):
    make(tmp_path, "usage.json")
    make(tmp_path, "usage.json.4242.tmp")  # a cancelled atomic write
    make(tmp_path, "prs.json")  # declared by no enabled component (hud off)
    removed = prune_state(tmp_path, ["usage.json"], NOW)
    assert removed == ["prs.json", "usage.json.4242.tmp"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["usage.json"]


def test_files_older_than_seven_days_are_pruned(tmp_path):
    make(tmp_path, "handoff_old.json", age_days=8)
    make(tmp_path, "handoff_new.json", age_days=1)
    make(tmp_path, "usage.json", age_days=8)  # every state file is disposable: one age for all
    make(tmp_path, "prs.json", age_days=6)
    removed = prune_state(tmp_path, ["handoff_*.json", "usage.json", "prs.json"], NOW)
    assert removed == ["handoff_old.json", "usage.json"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["handoff_new.json", "prs.json"]
    assert STATE_MAX_AGE == 7 * DAY


def test_empty_subdirs_go_and_the_state_dir_stays(tmp_path):
    make(tmp_path, "sessions/a", age_days=9)
    assert prune_state(tmp_path, ["sessions/*"], NOW) == ["sessions/a"]
    assert tmp_path.is_dir() and not (tmp_path / "sessions").exists()


def test_dry_run_removes_nothing(tmp_path):
    make(tmp_path, "x.json")
    assert prune_state(tmp_path, [], NOW, dry_run=True) == ["x.json"]
    assert (tmp_path / "x.json").exists()


def test_missing_state_dir(tmp_path):
    assert prune_state(tmp_path / "nope", ["a"], NOW) == []


def test_disabling_hud_removes_its_state_and_render_prunes_leftovers(project):
    project.config(packages=["tasks", "statusline"])
    project.angon("render")
    state = project.root / STATE
    for rel in ("usage.json", "prs.json", "prs.started", "usage_warned_s1.json", "sessions/s1", "handoff_s1.json",
                "usage.json.4242.tmp"):
        make(state, rel)
        os.utime(state / rel)  # now: young
    out = project.angon("render").stdout
    assert "state: 1 removed" in out  # only the temp file
    assert not (state / "usage.json.4242.tmp").exists() and (state / "usage.json").exists()
    project.config(packages=["tasks"])
    out = project.angon("render").stdout
    assert "state: 4 removed" in out  # usage.json, prs.json, prs.started, usage_warned_s1.json
    # session-status still declares sessions/*; handoff still declares its file
    assert sorted(p.relative_to(state).as_posix() for p in state.rglob("*") if p.is_file()) == [
        "handoff_s1.json", "sessions/s1"]


def test_dry_run_render_reports_state_without_removing(project):
    project.config(packages=["tasks"])
    project.angon("render")
    make(project.root / STATE, "stray.json")
    out = project.angon("render", "--dry-run").stdout
    assert "[dry-run] state: 1 removed" in out and (project.root / STATE / "stray.json").exists()
    assert json.loads(project.read(".claude/angon/manifest.json"))["components"][0] == "core"


def test_session_id_with_separators_stays_inside_the_state_dir():
    for sid in ("../../evil", "a/b", "/abs", ".."):
        for path in (context.state_file("P", sid), usage.warned_path("P", sid)):
            assert Path(path).parent == Path("P/.claude/angon/state"), path
