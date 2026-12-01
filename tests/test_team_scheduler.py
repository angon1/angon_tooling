"""ADR 0031 (task #0264): in a team `next` counts as running only my (or unowned) tasks; another developer's work is
listed in `also_in_progress` with `overlaps` warnings and never holds a repo or a worktree slot. Two machines A and B
share one bare remote on disk (S8 T5, T6, T15)."""
import json

import pytest

from team_fixture import Team

REPOS = [{"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web", "worktrees": 2}]


@pytest.fixture
def team(tmp_path):
    return Team(tmp_path, repos=REPOS)


def started(t, machine, slug, repo, *touch):
    """A new task on `repo`, claimed (in progress) on `machine` and synced; returns its id."""
    out = json.loads(t.run(machine, "new", "--slug", slug, "--type", "feature", "--status", "planned",
                           "--repos", repo).stdout)
    t.run(machine, "update", out["id"], "--status", "in_progress", *[a for p in touch for a in ("--touch", p)])
    t.run(machine, "sync")
    return out["id"]


def planned(t, machine, slug, repo):
    out = json.loads(t.run(machine, "new", "--slug", slug, "--type", "feature", "--status", "planned",
                           "--repos", repo).stdout)
    t.run(machine, "sync")
    return out["id"]


def edit(t, machine, tid, **fields):
    tasks = t.dir(machine) / "tasks"
    path = next(d for d in tasks.iterdir() if d.name.startswith(tid + "_")) / "task.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}, indent=2) + "\n")


def nxt(t, machine):
    t.run(machine, "sync")
    return json.loads(t.run(machine, "next").stdout)


def test_other_owners_task_does_not_hold_my_repo(team):  # T5
    a = started(team, "A", "a", "svc-api")
    b = planned(team, "B", "b", "svc-api")
    out = nxt(team, "B")
    assert out["next"]["id"] == b and out["held"] == {}
    assert [(x["id"], x["owner"], x["repos"]) for x in out["also_in_progress"]] == [(a, "a", ["svc-api"])]
    assert out["overlaps"] == [f"{b} shares repo api with {a} (a, in progress)"]
    mine = nxt(team, "A")
    assert mine["held"] == {b: f"repo api busy ({a} in progress)"} and mine["also_in_progress"] == []


def test_same_touched_path_warns_on_both_machines(team):  # T6
    a = started(team, "A", "a", "svc-api", "svc-api/src/x.py")
    b = started(team, "B", "b", "svc-api", "svc-api/src/x.py")
    assert f"{a} and {b} (b) both touch svc-api/src/x.py" in nxt(team, "A")["overlaps"]
    assert f"{b} and {a} (a) both touch svc-api/src/x.py" in nxt(team, "B")["overlaps"]


def test_other_owners_worktree_slot_never_counts(team):  # T15
    a1 = started(team, "A", "a1", "svc-web")
    a2 = started(team, "A", "a2", "svc-web")
    edit(team, "A", a1, worktree={"svc-web": "worktrees/svc-web-1"})
    edit(team, "A", a2, status="blocked", worktree={"svc-web": "worktrees/svc-web-2"})
    team.run("A", "sync")
    b = planned(team, "B", "b", "svc-web")
    assert nxt(team, "B")["next"]["id"] == b
    assert nxt(team, "A")["held"] == {b: f"git root svc-web full (2 worktrees: {a1} in progress, "
                                         f"{a2} blocked (holds worktrees/svc-web-2))"}


def test_other_owners_full_root_never_refuses_my_worktree_add(team):  # task #0271
    from conftest import git_repo
    for slug, k in (("a1", 1), ("a2", 2)):
        edit(team, "A", started(team, "A", slug, "svc-web"), worktree={"svc-web": f"worktrees/svc-web-{k}"})
    team.run("A", "sync")
    git_repo(team.dir("B") / "svc-web", {"x.py": "x\n"})
    b = planned(team, "B", "b", "svc-web")
    team.run("B", "update", b, "--status", "in_progress")
    out = json.loads(team.run("B", "worktree", "add", b).stdout)
    assert out["worktree"] == {"svc-web": "worktrees/svc-web-1"}
    assert (team.dir("B") / "worktrees/svc-web-1/x.py").exists()
