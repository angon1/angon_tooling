"""ADR 0031 (task #0260): in a team project starting a task is a claim transaction that sets `owner`; one owner wins a
race, a claim offline changes nothing, `release` is the owner's, `claim --take-over` is logged in the memo. Two
machines A and B share one bare remote on disk (tests/team_fixture.py)."""
import json
import platform

import pytest

from angon.tasks import ops, team_git
from angon.tasks.store import TaskError

HOST = platform.node().split(".")[0]
TASK = "tasks/0001_x"


def planned_task(t, parent=False):
    """Planned task 0001 (under planned milestone 0002 when `parent`) created on A and synced to B."""
    t.run("A", "new", "--slug", "x", "--type", "feature", "--status", "planned")
    if parent:
        t.run("A", "new", "--slug", "m", "--type", "milestone", "--status", "planned")
        t.run("A", "update", "1", "--parent", "2")
    t.run("A", "sync")
    t.run("B", "sync")


def meta(t, machine, rel=TASK):
    return json.loads((t.dir(machine) / rel / "task.json").read_text())


def remote_meta(t, rel=TASK):
    from conftest import run
    return json.loads(run(["git", "--git-dir", str(t.remote), "show", f"main:{rel}/task.json"]).stdout)


def edit_meta(t, machine, **fields):
    path = t.dir(machine) / TASK / "task.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}, indent=2) + "\n")


def test_claim_sets_owner_and_publishes(two_machines):
    t = two_machines
    planned_task(t, parent=True)
    out = json.loads(t.run("A", "update", "1", "--status", "in_progress").stdout)
    assert out["owner"] == "a@x" and out["containers_started"] == ["0002"]
    assert t.remote_log()[0] == f"sync: a@{HOST} claim 0001"
    remote = remote_meta(t)
    assert remote["owner"] == "a@x" and remote["status"] == "in_progress"
    milestone = remote_meta(t, "tasks/0002_m")
    assert milestone["status"] == "in_progress" and "owner" not in milestone


def test_claim_race_one_owner_wins_loser_sets_aside_its_edits(two_machines, monkeypatch):
    t = two_machines
    planned_task(t)
    memo_b = t.dir("B") / TASK / "memo.md"
    memo_b.write_text(memo_b.read_text() + "B's local note\n")
    (t.dir("B") / TASK / "plan_b.md").write_text("B's plan\n")
    publish, fired = team_git.GitBackend.publish, []

    def racing_publish(self, what):
        if not fired:  # A claims between B's pull and B's publish
            fired.append(1)
            t.run("A", "update", "1", "--status", "in_progress")
        return publish(self, what)

    monkeypatch.setattr(team_git.GitBackend, "publish", racing_publish)
    with pytest.raises(TaskError, match="claimed by a"):
        ops.update_task(t.dir("B") / "tasks", t.dir("B"), "1", status="in_progress")
    assert [s for s in t.remote_log() if "claim 0001" in s] == [f"sync: a@{HOST} claim 0001"]
    assert remote_meta(t)["owner"] == "a@x"
    assert meta(t, "B")["owner"] == "a@x"
    memo_a = (t.dir("A") / TASK / "memo.md").read_text()
    assert memo_b.read_text() == memo_a
    kept = list((t.dir("B") / TASK / ".conflicts").glob(f"*-{HOST}/memo.md"))
    assert len(kept) == 1 and "B's local note" in kept[0].read_text()
    assert (kept[0].parent / "plan_b.md").read_text() == "B's plan\n"
    assert not (t.dir("B") / TASK / "plan_b.md").exists()
    monkeypatch.undo()
    t.run("B", "sync")
    assert not [f for f in t.remote_files() if ".conflicts" in f]
    t.run("A", "sync")
    assert (t.dir("A") / TASK / "memo.md").read_text() == memo_a


def test_claim_of_another_owners_task_exits_1(two_machines):
    t = two_machines
    planned_task(t)
    t.run("A", "update", "1", "--status", "in_progress")
    t.run("B", "sync")
    log = t.remote_log()
    proc = t.run("B", "update", "1", "--status", "in_progress", check=False)
    assert proc.returncode == 1
    assert "claimed by a" in proc.stderr and "--take-over" in proc.stderr
    assert t.remote_log() == log
    assert meta(t, "B")["owner"] == "a@x"


def test_claim_offline_changes_nothing(two_machines):
    t = two_machines
    planned_task(t)
    before, log = (t.dir("B") / TASK / "task.json").read_text(), t.remote_log()
    with t.offline():
        proc = t.run("B", "update", "1", "--status", "in_progress", check=False)
    assert proc.returncode == 1 and "team:" in proc.stderr
    assert (t.dir("B") / TASK / "task.json").read_text() == before
    assert t.remote_log() == log


def test_release_by_owner_replans_and_frees(two_machines):
    t = two_machines
    planned_task(t)
    t.run("A", "claim", "1")
    out = json.loads(t.run("A", "release", "1").stdout)
    assert "owner" not in out and out["status"] == "planned"
    assert t.remote_log()[0] == f"sync: a@{HOST} release 0001"
    remote = remote_meta(t)
    assert "owner" not in remote and remote["status"] == "planned"
    t.run("B", "update", "1", "--status", "in_progress")
    assert remote_meta(t)["owner"] == "b@x"


def test_release_by_non_owner_is_refused(two_machines):
    t = two_machines
    planned_task(t)
    proc = t.run("B", "release", "1", check=False)
    assert proc.returncode == 1 and "not claimed" in proc.stderr
    t.run("A", "claim", "1")
    log = t.remote_log()
    proc = t.run("B", "release", "1", check=False)
    assert proc.returncode == 1 and "owned by a" in proc.stderr
    assert t.remote_log() == log and remote_meta(t)["owner"] == "a@x"


def test_release_with_a_worktree_slot_is_refused(two_machines):
    t = two_machines
    planned_task(t)
    t.run("A", "claim", "1")
    edit_meta(t, "A", worktree={"svc": "worktrees/svc-1"})
    proc = t.run("A", "release", "1", check=False)
    assert proc.returncode == 1 and "worktree remove" in proc.stderr
    assert meta(t, "A")["owner"] == "a@x"


def test_take_over_logs_the_reason(two_machines):
    t = two_machines
    planned_task(t)
    t.run("A", "claim", "1")
    edit_meta(t, "A", worktree={"svc": "worktrees/svc-1"})
    t.run("A", "sync")
    proc = t.run("B", "claim", "1", "--take-over", check=False)
    assert proc.returncode == 1 and "--reason" in proc.stderr
    out = json.loads(t.run("B", "claim", "1", "--take-over", "--reason", "a is away").stdout)
    assert out["owner"] == "b@x" and "worktree" not in out
    assert t.remote_log()[0] == f"sync: b@{HOST} claim 0001"
    remote = remote_meta(t)
    assert remote["owner"] == "b@x" and "worktree" not in remote
    t.run("A", "sync")
    memo = (t.dir("A") / TASK / "memo.md").read_text()
    log = memo.split("## Progress log", 1)[1]
    assert "taken over from a by b: a is away" in log


def test_claim_of_a_task_not_pulled_yet(two_machines):
    """A task created and claimed on A, not pulled on B yet: B's claim pulls it before resolving it (task #0271)."""
    t = two_machines
    t.run("A", "new", "--slug", "x", "--type", "feature", "--status", "planned")
    t.run("A", "claim", "1")
    assert not (t.dir("B") / TASK).exists()
    out = json.loads(t.run("B", "claim", "1", "--take-over", "--reason", "a is away").stdout)
    assert out["owner"] == "b@x" and remote_meta(t)["owner"] == "b@x"


def test_claim_needs_user_email(two_machines):
    t = two_machines
    planned_task(t)
    t.git("B", "config", "user.email", "")  # empty overrides a global one
    log = t.remote_log()
    proc = t.run("B", "claim", "1", check=False)
    assert proc.returncode == 1 and "user.email" in proc.stderr
    assert t.remote_log() == log and "owner" not in meta(t, "B")


def test_solo_update_writes_no_owner_and_claim_release_are_refused(project):
    project.config(components=["core", "tasks"], repos=[])
    project.angon("render")
    project.tasks("new", "--slug", "x", "--type", "feature", "--status", "planned")
    project.tasks("update", "1", "--status", "in_progress")
    assert "owner" not in json.loads((project.root / TASK / "task.json").read_text())
    for cmd in ("claim", "release"):
        proc = project.tasks(cmd, "1", check=False)
        assert proc.returncode == 1 and "team config key" in proc.stderr
