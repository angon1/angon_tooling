"""ADR 0031 (task #0265): the sync points. Session start pulls and publishes and shows the team lines, `next` pulls
(non-fatal, `stale_since`), close publishes (offline it stands, shown unpublished), every pull rebuilds the derived
files, which never reach the remote. Two machines A and B share one bare remote on disk (S8 T14, T16)."""
import json
import re

import pytest

from team_fixture import Team
from test_team_claim import TASK, remote_meta

REPOS = [{"name": "svc-api", "alias": "api"}]


@pytest.fixture
def team(tmp_path):
    return Team(tmp_path, repos=REPOS, components=("core", "tasks", "session-status"))


def new(t, machine, slug, *args):
    return json.loads(t.run(machine, "new", "--slug", slug, "--type", "feature", *args).stdout)["id"]


def edit(t, machine, tid, **fields):
    path = next(d for d in (t.dir(machine) / "tasks").iterdir() if d.name.startswith(tid + "_")) / "task.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}, indent=2) + "\n")


def team_line(out):
    return next(line for line in out.splitlines() if line.startswith("Team:"))


def test_session_start_publishes_pulls_and_rebuilds_derived_files(team):  # T14
    t = team
    new(t, "A", "x", "--status", "planned")
    t.write("A", "notes/a.md", "from a\n")
    out = t.hook("A")
    assert team_line(out) == "Team: synced just now (0 unpublished)"
    assert {"notes/a.md", f"{TASK}/task.json"} <= set(t.remote_files())
    assert not (t.dir("B") / TASK).exists()
    t.hook("B")
    assert "0001_x" in json.loads((t.dir("B") / "tasks/tasks_map.json").read_text())
    assert "0001" in (t.dir("B") / "tasks/STATUS.md").read_text()
    assert not [f for f in t.remote_files() if f.endswith(("tasks_map.json", "STATUS.md", "ROADMAP.html"))]


def test_session_start_offline_is_reported_not_fatal(team):
    t = team
    t.run("A", "sync")
    t.write("A", "notes/a.md", "from a\n")
    with t.offline():
        out = t.hook("A")
    assert out.startswith("[angon status]") and "Tasks in progress" in out
    assert re.fullmatch(r"Team: offline — last sync (just now|\d+ min ago), 1 unpublished; nothing lost, the next "
                        r"sync publishes them", team_line(out))
    assert "notes/a.md" not in t.remote_files()


def test_no_sync_after_compact(team):
    t = team
    t.run("A", "sync")
    t.write("A", "notes/a.md", "from a\n")
    t.run("A", "next")  # pulls only: commits the note locally, publishes nothing
    before = t.remote_log()
    out = t.hook("A", event={"source": "compact"})
    assert t.remote_log() == before
    assert re.fullmatch(r"Team: synced (just now|\d+ min ago) \(1 unpublished\)", team_line(out))


def test_close_offline_stands_and_next_sync_publishes(team):  # T16
    t = team
    tid = new(t, "A", "x", "--status", "in_progress", "--type", "analysis")
    with t.offline():
        out = json.loads(t.run("A", "close", tid).stdout)
        assert out["status"] == "done" and out["published"] is False and out["unpublished"] >= 1
        assert ", 1 unpublished;" in team_line(t.hook("A"))
    assert remote_meta(t)["status"] == "in_progress"
    assert team_line(t.hook("A")) == "Team: synced just now (0 unpublished)"
    assert remote_meta(t)["status"] == "done"


def test_close_online_publishes(team):
    t = team
    tid = new(t, "A", "x", "--status", "in_progress", "--type", "analysis")
    out = json.loads(t.run("A", "close", tid).stdout)
    assert out["published"] is True and remote_meta(t)["status"] == "done"


def test_next_pulls_and_offline_reports_stale_since(team):
    t = team
    t.run("B", "sync")
    tid = new(t, "A", "x", "--status", "planned")
    t.run("A", "sync")
    out = json.loads(t.run("B", "next").stdout)
    assert [r["id"] for r in out["ready"]] == [tid] and "stale_since" not in out
    with t.offline():
        out = json.loads(t.run("B", "next").stdout)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", out["stale_since"])
    assert "remote" in out["sync_error"] and [r["id"] for r in out["ready"]] == [tid]


def test_status_shows_only_my_tasks_and_others_as_also_in_progress(team):
    t = team
    a = new(t, "A", "a", "--status", "in_progress", "--repos", "svc-api")
    t.run("A", "update", a, "--touch", "p")
    edit(t, "A", a, worktree={"svc-api": "worktrees/svc-api-1"})
    t.run("A", "sync")
    b = new(t, "B", "b", "--status", "in_progress", "--repos", "svc-api")
    t.run("B", "update", b, "--touch", "p")
    out = t.hook("B")
    assert f"{b}_b [in_progress]" in out and f"{a}_a [in_progress]" not in out
    assert f"Also in progress: {a} (a; api)" in out
    assert f"{b} and {a} (a) both touch p" in out
    assert f"task {a}_a" not in out and "feature/0001-a" not in out


def test_status_conflict_and_set_aside_lines(team):
    t = team
    mine = new(t, "B", "m", "--status", "planned")
    theirs = new(t, "A", "o", "--status", "in_progress")
    t.run("A", "sync")
    t.run("B", "sync")
    edit(t, "B", mine, conflict=True)
    t.run("B", "sync")
    edit(t, "A", theirs, conflict=True)
    t.run("A", "sync")
    stray = next(d for d in (t.dir("B") / "tasks").iterdir() if d.name.startswith(theirs + "_"))
    (stray / "stray.md").write_text("b writes into a's task\n")
    out = t.hook("B")
    assert f"Conflicts: {mine} — tasks.py sync --resolve <id|notes>" in out
    assert (f"Set aside (local copies, never published; compare, then delete by hand): "
            f"tasks/{stray.name}/.conflicts/") in out


def test_solo_has_no_team_lines(tmp_path):
    from conftest import Project
    p = Project(tmp_path)
    p.config(components=["core", "tasks", "session-status"])
    p.angon("render")
    out = p.hook("session_status.py", {"source": "startup"}).stdout
    assert out.startswith("[angon status]")
    assert not [line for line in out.splitlines() if line.startswith(("Team:", "Also in progress", "Conflicts",
                                                                      "Set aside"))]
