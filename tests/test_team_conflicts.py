"""ADR 0031 (task #0263): sync loses no data — a conflict with the remote is resolved by the rules of decision 8:
task.json through the merge driver, other files keep the remote's version with the local one under `.conflicts/`,
deleted vs changed keeps the changed one; the unresolved ones flag the task (`conflict: true`), `sync --resolve`
clears it, `sync --repair` is idempotent. Two machines A and B share one bare remote on disk (S8 T8-T13, T17)."""
import json
import shutil

from test_team_claim import TASK, meta, planned_task, remote_meta


def edit_meta(t, machine, rel=TASK, **fields):
    path = t.dir(machine) / rel / "task.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}, indent=2) + "\n")


def sync(t, machine, *args):
    return json.loads(t.run(machine, "sync", *args).stdout)


def append(t, machine, rel, line):
    path = t.dir(machine) / rel
    path.write_text(path.read_text() + line)


def remote_file(t, rel):
    from conftest import run
    return run(["git", "--git-dir", str(t.remote), "show", f"main:{rel}"], check=False)


def log(t, machine):
    return (t.dir(machine) / "tasks/conflicts.log").read_text()


def test_unowned_milestone_started_by_both(two_machines):  # T8
    t = two_machines
    planned_task(t, parent=True)  # 0001 under milestone 0002
    t.run("A", "new", "--slug", "y", "--type", "feature", "--status", "planned", "--parent", "2")  # 0003
    t.run("A", "sync")
    t.run("B", "sync")
    edit_meta(t, "B", rel="tasks/0002_m", status="in_progress", updated="2026-12-01T23:59:00")
    t.run("A", "update", "1", "--status", "in_progress")
    t.run("B", "update", "3", "--status", "in_progress")  # B's milestone edit meets A's in the pull
    milestone = remote_meta(t, "tasks/0002_m")
    assert milestone["status"] == "in_progress" and "owner" not in milestone and "conflict" not in milestone
    assert remote_meta(t)["owner"] == "a@x" and remote_meta(t, "tasks/0003_y")["owner"] == "b@x"


def test_same_owner_field_merge(two_machines):  # T9
    t = two_machines
    t.git("B", "config", "user.email", "a@x")  # one owner on two machines
    planned_task(t)
    t.run("A", "update", "1", "--status", "in_progress")
    t.run("B", "sync")
    edit_meta(t, "A", title="A", touched=["pa"], status="blocked")
    edit_meta(t, "B", title="B", touched=["pb"], status="done")
    t.run("A", "sync")
    out = sync(t, "B")
    assert out["conflicts"] == []
    remote = remote_meta(t)
    assert remote["touched"] == ["pa", "pb"] and remote["status"] == "done" and remote["title"] == "A"  # task #0274
    assert "conflict" not in remote
    assert f"{TASK}/task.json: title changed on both sides; kept A, lost B" in log(t, "B")
    t.run("A", "sync")
    assert meta(t, "A") == remote


def test_memo_conflict_keeps_both_and_flags_until_resolved(two_machines):  # T10
    t = two_machines
    planned_task(t)
    append(t, "A", f"{TASK}/memo.md", "from a\n")
    append(t, "B", f"{TASK}/memo.md", "from b\n")
    t.run("A", "sync")
    out = sync(t, "B")
    assert [(c["path"], c["kept"]) for c in out["conflicts"]] == [(f"{TASK}/memo.md", "remote")]
    assert remote_file(t, f"{TASK}/memo.md").stdout.endswith("from a\n")
    copies = list((t.dir("B") / TASK / ".conflicts").glob("*/memo.md"))
    assert len(copies) == 1 and copies[0].read_text().endswith("from b\n")
    assert out["conflicts"][0]["copy"] == f"{TASK}/.conflicts/{copies[0].parent.name}/memo.md"
    assert remote_meta(t)["conflict"] is True
    assert not (t.dir("B") / "team/.git/rebase-merge").exists()
    assert "memo.md: changed on both sides; kept remote" in log(t, "B")
    t.run("A", "sync")
    assert meta(t, "A")["conflict"] is True
    held = json.loads(t.run("B", "next").stdout)  # a flagged task is held until resolved (task #0264)
    assert held["next"] is None and held["held"] == {"0001": "conflict (tasks.py sync --resolve)"}
    assert sync(t, "B", "--resolve", "1") == {"resolved": "0001", "removed": f"{TASK}/.conflicts/"}
    assert json.loads(t.run("B", "next").stdout)["next"]["id"] == "0001"
    assert "conflict" not in remote_meta(t) and not (t.dir("B") / TASK / ".conflicts").exists()
    again = t.run("B", "sync", "--resolve", "1", check=False)
    assert again.returncode == 1 and "no conflict flag" in again.stderr


def test_done_vs_abandoned_is_flagged(two_machines):  # T11
    t = two_machines
    planned_task(t)
    edit_meta(t, "A", status="done")
    edit_meta(t, "B", status="abandoned")
    t.run("A", "sync")
    t.run("B", "sync")
    remote = remote_meta(t)
    assert remote["status"] == "done" and remote["conflict"] is True
    assert "status changed on both sides; kept done, lost abandoned" in log(t, "B")


def test_deleted_vs_modified_keeps_the_modified(two_machines):  # T12
    t = two_machines
    planned_task(t)
    t.write("A", f"{TASK}/decisions.md", "d\n")
    t.write("A", f"{TASK}/plan.md", "p\n")
    t.run("A", "sync")
    t.run("B", "sync")
    (t.dir("A") / TASK / "decisions.md").unlink()  # deleted on the remote, changed locally
    t.write("A", f"{TASK}/plan.md", "p by a\n")  # changed on the remote, deleted locally
    t.write("B", f"{TASK}/decisions.md", "d by b\n")
    (t.dir("B") / TASK / "plan.md").unlink()
    t.run("A", "sync")
    out = sync(t, "B")
    assert {(c["path"], c["kept"]) for c in out["conflicts"]} == {(f"{TASK}/decisions.md", "local"),
                                                                  (f"{TASK}/plan.md", "remote")}
    assert remote_file(t, f"{TASK}/decisions.md").stdout == "d by b\n"
    assert remote_file(t, f"{TASK}/plan.md").stdout == "p by a\n"
    assert remote_meta(t)["conflict"] is True


def test_a_deleted_task_dir_comes_back_with_the_changed_file(two_machines):  # T12
    t = two_machines
    planned_task(t)
    shutil.rmtree(t.dir("A") / TASK)
    t.run("A", "sync")
    append(t, "B", f"{TASK}/memo.md", "from b\n")
    t.run("B", "sync")
    assert remote_file(t, f"{TASK}/memo.md").stdout.endswith("from b\n")
    assert remote_meta(t)["conflict"] is True


def test_notes_conflict_keeps_the_remote_and_a_local_copy(two_machines):  # T13
    t = two_machines
    t.write("A", "notes/x.md", "base\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("A", "notes/x.md", "from a\n")
    t.run("A", "sync")
    t.write("B", "notes/x.md", "from b\n")
    out = sync(t, "B")
    assert [c["path"] for c in out["conflicts"]] == ["notes/x.md"]
    assert (t.dir("B") / "notes/x.md").read_text() == "from a\n"
    copies = list((t.dir("B") / "notes/.conflicts").glob("*/x.md"))
    assert len(copies) == 1 and copies[0].read_text() == "from b\n"
    assert not (t.dir("B") / "team/.git/rebase-merge").exists()
    assert t.git("B", "rev-parse", "HEAD").stdout == t.git("B", "rev-parse", "origin/main").stdout  # left empty
    assert "Conflicts: notes — tasks.py sync --resolve <id|notes>" in t.hook("B")  # task #0265
    assert sync(t, "B", "--resolve", "notes") == {"resolved": "notes", "removed": "notes/.conflicts/"}
    assert not (t.dir("B") / "notes/.conflicts").exists()
    assert "Conflicts:" not in t.hook("B")


def test_repair_twice_changes_nothing_the_second_time(two_machines):  # T17
    t = two_machines
    planned_task(t)
    t.write("A", "notes/x.md", "base\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("B", "notes/x.md", "from b\n")
    t.run("B", "sync")
    t.write("A", "notes/x.md", "from a\n")
    append(t, "A", f"{TASK}/memo.md", "<<<<<<< left by hand\n")
    t.git("A", "add", "-A")
    t.git("A", "commit", "-qm", "local")
    t.git("A", "fetch", "-q", "origin")
    assert t.git("A", "rebase", "origin/main", check=False).returncode != 0  # a stopped rebase
    t.git("A", "config", "--unset", "merge.angon-task.driver")
    shutil.rmtree(t.dir("A") / TASK / "logs")
    first = sync(t, "A", "--repair")
    assert first["repaired"] == ["aborted a stopped rebase", "registered the task.json merge driver (angon-task)",
                                 f"created {TASK}/logs/", f"flagged {TASK}: conflict markers in {TASK}/memo.md"]
    assert first["synced"] is True and remote_meta(t)["conflict"] is True
    state = (t.remote_log(), t.git("A", "rev-parse", "HEAD").stdout, t.git("A", "status", "--porcelain").stdout)
    second = sync(t, "A", "--repair")
    assert second["repaired"] == [] and second["published"] == 0
    assert (t.remote_log(), t.git("A", "rev-parse", "HEAD").stdout,
            t.git("A", "status", "--porcelain").stdout) == state


def test_different_lines_of_one_memo_merge_cleanly(two_machines):  # C4
    t = two_machines
    planned_task(t)
    t.write("A", f"{TASK}/memo.md", "one\ntwo\nthree\nfour\nfive\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("A", f"{TASK}/memo.md", "one by a\ntwo\nthree\nfour\nfive\n")
    t.write("B", f"{TASK}/memo.md", "one\ntwo\nthree\nfour\nfive by b\n")
    t.run("A", "sync")
    out = sync(t, "B")
    assert out["conflicts"] == []
    assert remote_file(t, f"{TASK}/memo.md").stdout == "one by a\ntwo\nthree\nfour\nfive by b\n"
    assert "conflict" not in remote_meta(t)
    assert not (t.dir("B") / TASK / ".conflicts").exists()


def test_binary_file_changed_on_both_sides_keeps_both(two_machines):  # F1 (task #0274)
    t = two_machines
    path = t.dir("A") / "notes/x.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00base\xff")
    t.run("A", "sync")
    t.run("B", "sync")
    path.write_bytes(b"\x00from a\xff\xfe")
    t.run("A", "sync")
    mine = b"\x00from b\xfe\xff\r\n"
    (t.dir("B") / "notes/x.bin").write_bytes(mine)
    out = sync(t, "B")
    assert [(c["path"], c["kept"]) for c in out["conflicts"]] == [("notes/x.bin", "remote")]
    assert (t.dir("B") / "notes/x.bin").read_bytes() == b"\x00from a\xff\xfe"
    copies = list((t.dir("B") / "notes/.conflicts").glob("*/x.bin"))
    assert len(copies) == 1 and copies[0].read_bytes() == mine
    assert not t.backend("B").rebasing()


def test_a_failure_while_resolving_aborts_the_rebase(two_machines, monkeypatch):  # F1 (task #0274)
    import pytest
    from angon.tasks import team, team_git
    t = two_machines
    t.write("A", "notes/x.md", "base\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("A", "notes/x.md", "from a\n")
    t.run("A", "sync")
    t.write("B", "notes/x.md", "from b\n")

    def boom(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(team_git, "log_conflict", boom)
    backend = t.backend("B")
    with pytest.raises(team.TeamConflict, match="disk full"):
        backend.pull()
    assert not backend.rebasing()
    assert t.git("B", "log", "-1", "--format=%s").stdout.startswith("sync: b@")  # the local commit is kept


def test_a_killed_sync_loses_no_edit_made_after_it(two_machines):  # F2 (task #0274)
    t = two_machines
    planned_task(t)
    t.write("A", "notes/x.md", "base\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("B", "notes/x.md", "from b\n")
    t.run("B", "sync")
    t.write("A", "notes/x.md", "from a\n")
    t.git("A", "add", "-A")
    t.git("A", "commit", "-qm", "local")
    t.git("A", "fetch", "-q", "origin")
    assert t.git("A", "rebase", "origin/main", check=False).returncode != 0  # the sync was killed here
    append(t, "A", f"{TASK}/memo.md", "written after the kill\n")
    sync(t, "A")
    copies = [p for p in (t.dir("A") / TASK / ".conflicts").glob("*/memo.md")
              if p.read_text().endswith("written after the kill\n")]
    assert len(copies) == 1
    assert f"{TASK}/memo.md: changed during a stopped rebase" in log(t, "A")
    assert not t.backend("A").rebasing()


def test_repair_keeps_the_edits_of_a_stopped_rebase(two_machines):  # F2 (task #0274)
    t = two_machines
    planned_task(t)
    t.write("A", "notes/x.md", "base\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("B", "notes/x.md", "from b\n")
    t.run("B", "sync")
    t.write("A", "notes/x.md", "from a\n")
    t.git("A", "add", "-A")
    t.git("A", "commit", "-qm", "local")
    t.git("A", "fetch", "-q", "origin")
    assert t.git("A", "rebase", "origin/main", check=False).returncode != 0
    append(t, "A", f"{TASK}/memo.md", "written after the kill\n")
    assert "aborted a stopped rebase" in t.backend("A").repair()
    assert any(p.read_text().endswith("written after the kill\n")
               for p in (t.dir("A") / TASK / ".conflicts").glob("*/memo.md"))
