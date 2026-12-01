"""ADR 0031 (task #0261): in a team project `new` and `new-batch` are a create transaction: ids are allocated on the
freshly pulled state, a lost race re-runs the create (no renumbering, no leftover dir or reservation), a create
offline creates nothing, `new` in progress sets `owner`. Two machines A and B share one bare remote on disk
(tests/team_fixture.py)."""
import json
import platform

import pytest

from angon.tasks import ops, team_git
from angon.tasks.store import SUBDIRS, TaskError
from angon.tasks.team import TeamOffline

HOST = platform.node().split(".")[0]


def race(t, monkeypatch, *a_args):
    """A runs `tasks.py <a_args>` between B's (in-process) pull and B's first publish."""
    publish, fired = team_git.GitBackend.publish, []

    def racing_publish(self, what):
        if not fired:
            fired.append(1)
            t.run("A", *a_args)
        return publish(self, what)

    monkeypatch.setattr(team_git.GitBackend, "publish", racing_publish)


def remote_meta(t, rel):
    from conftest import run
    return json.loads(run(["git", "--git-dir", str(t.remote), "show", f"main:{rel}/task.json"]).stdout)


def remote_dirs(t):
    return sorted({f.split("/")[1] for f in t.remote_files() if f.startswith("tasks/") and f.count("/") >= 2})


def ids_of(t, machine):
    ids = t.dir(machine) / "tasks/.ids"
    return sorted(p.name for p in ids.iterdir()) if ids.exists() else []


def local_dirs(t, machine):
    return sorted(p.name for p in (t.dir(machine) / "tasks").iterdir() if p.is_dir() and p.name[0].isdigit())


def base_task(t):
    """Task 0001 created on A, both machines synced."""
    t.run("A", "new", "--slug", "base", "--type", "feature", "--status", "planned")
    t.run("B", "sync")


def test_new_publishes_at_once(two_machines):
    t = two_machines
    t.run("A", "new", "--slug", "x", "--type", "feature", "--status", "planned")
    assert t.remote_log()[0] == f"sync: a@{HOST} new x"
    assert {"tasks/0001_x/task.json", "tasks/0001_x/memo.md"} <= set(t.remote_files())
    assert "owner" not in remote_meta(t, "tasks/0001_x")
    t.run("B", "sync")
    assert all((t.dir("B") / "tasks/0001_x" / sub).is_dir() for sub in SUBDIRS)


def test_new_in_progress_sets_owner(two_machines):
    t = two_machines
    t.run("A", "new", "--slug", "m", "--type", "milestone", "--status", "planned")
    out = json.loads(t.run("A", "new", "--slug", "y", "--type", "feature", "--parent", "1").stdout)
    assert out["owner"] == "a@x" and out["containers_started"] == ["0001"]
    assert remote_meta(t, "tasks/0002_y")["owner"] == "a@x"
    milestone = remote_meta(t, "tasks/0001_m")
    assert milestone["status"] == "in_progress" and "owner" not in milestone


def test_create_race_gets_distinct_ids(two_machines, monkeypatch):
    t = two_machines
    base_task(t)
    race(t, monkeypatch, "new", "--slug", "a", "--type", "feature", "--status", "planned")
    out = ops.new_task(t.dir("B") / "tasks", t.dir("B"), slug="b", type="feature", status="planned")
    assert out["id"] == "0003"
    assert remote_dirs(t) == ["0001_base", "0002_a", "0003_b"]
    assert [s for s in t.remote_log() if s.endswith((" new a", " new b"))] == [f"sync: b@{HOST} new b",
                                                                               f"sync: a@{HOST} new a"]
    assert local_dirs(t, "B") == ["0001_base", "0002_a", "0003_b"]
    assert "0002" not in ids_of(t, "B")
    assert all((t.dir("B") / "tasks/0003_b" / sub).is_dir() for sub in SUBDIRS)
    memo = (t.dir("B") / "tasks/0003_b/memo.md").read_text()
    assert "0003" in memo and "0002" not in memo
    monkeypatch.undo()
    t.run("A", "sync")
    assert all((t.dir("A") / "tasks/0003_b" / sub).is_dir() for sub in SUBDIRS)


def batch_plan(prefix):
    return {"tasks": [{"ref": k, "slug": f"{prefix}{k}", "type": "feature", "description": f"after #{k - 1}",
                       **({"depends_on": [k - 1]} if k > 1 else {})} for k in range(1, 6)]}


def test_batch_race_keeps_refs_in_their_batch(two_machines, monkeypatch):
    t = two_machines
    plan_a = t.write("A", "notes/plan_a.json", json.dumps(batch_plan("a")))
    race(t, monkeypatch, "new-batch", str(plan_a))
    out = ops.new_batch(t.dir("B") / "tasks", t.dir("B"), batch_plan("b"))
    dirs = remote_dirs(t)
    assert len(dirs) == 10 and len({d.split("_")[0] for d in dirs}) == 10
    b_ids = [r["id"] for r in out["tasks"]]
    assert [f"{i}_b{k}" for k, i in enumerate(b_ids, 1)] == [d for d in dirs if "_b" in d]
    for prefix in ("a", "b"):
        ids = {int(d.split("_")[1][1:]): d.split("_")[0] for d in dirs if d.split("_")[1][0] == prefix}
        for k in range(2, 6):
            meta = remote_meta(t, f"tasks/{ids[k]}_{prefix}{k}")
            assert meta["depends_on"] == [ids[k - 1]] and f"#{ids[k - 1]}" in meta["description"]
    assert local_dirs(t, "B") == dirs
    assert all((t.dir("B") / "tasks" / d / "task.json").exists() for d in dirs)
    assert set(ids_of(t, "B")) == set(b_ids)


def test_duplicate_ticket_lost_race_creates_nothing(two_machines, monkeypatch):
    t = two_machines
    race(t, monkeypatch, "new", "--ticket", "42", "--slug", "a", "--type", "feature", "--status", "planned")
    with pytest.raises(TaskError, match="already used"):
        ops.new_task(t.dir("B") / "tasks", t.dir("B"), slug="b", type="feature", status="planned", ticket="42")
    assert local_dirs(t, "B") == ["0042_a"]
    assert remote_dirs(t) == ["0042_a"]


def test_create_offline_creates_nothing(two_machines):
    t = two_machines
    base_task(t)
    plan = t.write("B", "notes/plan.json", json.dumps(batch_plan("b")))
    log, dirs, ids = t.remote_log(), local_dirs(t, "B"), ids_of(t, "B")
    with t.offline():
        for args in (("new", "--slug", "y", "--type", "feature"), ("new-batch", str(plan))):
            proc = t.run("B", *args, check=False)
            assert proc.returncode == 1 and "team:" in proc.stderr
    assert local_dirs(t, "B") == dirs and ids_of(t, "B") == ids and t.remote_log() == log


def test_create_failing_at_publish_creates_nothing(two_machines, monkeypatch):
    t = two_machines
    base_task(t)
    dirs, ids = local_dirs(t, "B"), ids_of(t, "B")

    def offline_publish(self, what):
        raise TeamOffline("team: cannot reach the team remote: test")

    monkeypatch.setattr(team_git.GitBackend, "publish", offline_publish)
    with pytest.raises(TeamOffline):
        ops.new_task(t.dir("B") / "tasks", t.dir("B"), slug="y", type="feature", status="planned")
    assert local_dirs(t, "B") == dirs and ids_of(t, "B") == ids
    assert t.git("B", "rev-parse", "HEAD").stdout == t.git("B", "rev-parse", "origin/main").stdout
    assert t.git("B", "status", "--porcelain").stdout == ""


def test_new_materials_moves_only_after_publish(two_machines):
    t = two_machines
    src = t.root / "inbox" / "mat"
    src.mkdir(parents=True)
    (src / "spec.txt").write_text("spec\n")
    with t.offline():
        proc = t.run("A", "new", "--slug", "m", "--type", "feature", "--materials", str(src), check=False)
        assert proc.returncode == 1
    assert (src / "spec.txt").exists() and local_dirs(t, "A") == []
    t.run("A", "new", "--slug", "m", "--type", "feature", "--materials", str(src))
    assert not src.exists()
    assert (t.dir("A") / "tasks/0001_m/materials/spec.txt").read_text() == "spec\n"
    assert "tasks/0001_m/materials/spec.txt" in t.remote_files()


def test_solo_new_writes_no_owner(project):
    project.config(components=["core", "tasks"], repos=[])
    project.angon("render")
    out = json.loads(project.tasks("new", "--slug", "x", "--type", "feature").stdout)
    assert out["status"] == "in_progress" and "owner" not in out
    assert "owner" not in json.loads((project.root / "tasks/0001_x/task.json").read_text())
