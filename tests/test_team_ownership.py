"""ADR 0031 (task #0262): a task with an owner is written only by its owner — the tasks library refuses another
owner's task, owner_guard.py blocks file tools in its dir, and publish keeps a stray write out of the remote (copied to
`.conflicts/`, restored). Two machines A and B share one bare remote on disk (S8 T7, C5)."""
import json
import shutil

from test_team_claim import HOST, TASK, meta, remote_meta

from conftest import run


def owned_by_a(t):
    """Task 0001 in progress, owned by a@x, published and synced to B."""
    t.run("A", "new", "--slug", "x", "--type", "feature")
    t.run("B", "sync")


def remote_file(t, rel):
    return run(["git", "--git-dir", str(t.remote), "show", f"main:{rel}"], check=False)


def edit_event(t, machine, rel, tool="Edit"):
    return {"tool_name": tool, "cwd": str(t.dir(machine)),
            "tool_input": {"file_path": str(t.dir(machine) / rel)}}


def test_library_refuses_another_owners_task(two_machines):  # T7 library
    t = two_machines
    owned_by_a(t)
    log = t.remote_log()
    for args in (["update", "1", "--title", "t"], ["update", "1", "--status", "blocked"],
                 ["update", "1", "--touch", "p"], ["close", "1"], ["test", "1"], ["worktree", "add", "1"]):
        proc = t.run("B", *args, check=False)
        assert proc.returncode == 1, (args, proc.stderr)
        assert "owned by a (a@x)" in proc.stderr and "--take-over" in proc.stderr, (args, proc.stderr)
    assert t.git("B", "status", "--porcelain").stdout == ""
    assert t.remote_log() == log and meta(t, "B")["status"] == "in_progress"


def test_insert_before_another_owners_task_is_refused(two_machines):
    t = two_machines
    owned_by_a(t)
    log = t.remote_log()
    proc = t.run("B", "new", "--slug", "y", "--status", "planned", "--insert-before", "1", check=False)
    assert proc.returncode == 1 and "owned by a" in proc.stderr
    assert sorted(p.name for p in (t.dir("B") / "tasks").glob("00*")) == ["0001_x"]
    assert not list((t.dir("B") / "tasks/.ids").glob("*")) or \
        sorted(p.name for p in (t.dir("B") / "tasks/.ids").iterdir()) == ["0001"]
    assert t.remote_log() == log


def test_file_tools_are_blocked_in_another_owners_dir(two_machines):  # T7 guard
    t = two_machines
    owned_by_a(t)
    t.run("B", "new", "--slug", "mine", "--type", "feature")  # 0002, owned by b@x
    proc = t.machines["B"].hook("owner_guard.py", edit_event(t, "B", f"{TASK}/memo.md"))
    assert proc.returncode == 2, proc.stderr
    assert "owner-guard: blocked" in proc.stderr and "a@x" in proc.stderr and "--take-over" in proc.stderr
    assert t.machines["B"].hook("owner_guard.py", edit_event(t, "B", "tasks/0002_mine/memo.md")).returncode == 0
    assert t.machines["A"].hook("owner_guard.py", edit_event(t, "A", f"{TASK}/memo.md")).returncode == 0


def test_raw_write_is_not_published_and_restored(two_machines):  # T7 raw write, C5
    t = two_machines
    owned_by_a(t)
    t.run("B", "new", "--slug", "mine", "--type", "feature")  # 0002, owned by b@x
    memo = (t.dir("B") / TASK / "memo.md")
    memo.write_text(memo.read_text() + "from b\n")
    t.write("B", f"{TASK}/extra.md", "extra\n")
    t.write("B", "tasks/0002_mine/decisions.md", "mine\n")  # B's own change, published
    out = json.loads(t.run("B", "sync").stdout)
    assert not remote_file(t, f"{TASK}/memo.md").stdout.endswith("from b\n")
    assert f"{TASK}/extra.md" not in t.remote_files() and "tasks/0002_mine/decisions.md" in t.remote_files()
    assert memo.read_text() == remote_file(t, f"{TASK}/memo.md").stdout
    assert not (t.dir("B") / TASK / "extra.md").exists()
    copies = t.dir("B") / TASK / ".conflicts"
    assert [p.read_text() for p in copies.glob("*/memo.md")][0].endswith("from b\n")
    assert len(list(copies.glob(f"*-{HOST}/extra.md"))) == 1
    assert f"{TASK}: owned by a: not published" in (t.dir("B") / "tasks/conflicts.log").read_text()
    assert [(c["path"], c["kept"]) for c in out["conflicts"]] == [(TASK, "remote")]
    assert out["conflicts"][0]["copy"].startswith(f"{TASK}/.conflicts/")
    log, head = t.remote_log(), t.git("B", "rev-parse", "HEAD").stdout
    again = json.loads(t.run("B", "sync").stdout)
    assert again["conflicts"] == [] and t.remote_log() == log and t.git("B", "rev-parse", "HEAD").stdout == head


def test_deleted_dir_of_another_owner_comes_back(two_machines):
    t = two_machines
    owned_by_a(t)
    shutil.rmtree(t.dir("B") / TASK)
    t.run("B", "sync")
    assert (t.dir("B") / TASK / "task.json").exists() and (t.dir("B") / TASK / "memo.md").exists()
    assert f"{TASK}/memo.md" in t.remote_files() and remote_meta(t)["owner"] == "a@x"


def test_owner_writes_and_take_over_publish_and_the_old_owner_is_refused(two_machines):
    t = two_machines
    owned_by_a(t)
    memo = t.dir("A") / TASK / "memo.md"
    memo.write_text(memo.read_text() + "from a\n")
    t.run("A", "sync")
    assert remote_file(t, f"{TASK}/memo.md").stdout.endswith("from a\n")
    t.run("B", "claim", "1", "--take-over", "--reason", "a is away")
    assert remote_meta(t)["owner"] == "b@x"
    assert "taken over from a by b: a is away" in remote_file(t, f"{TASK}/memo.md").stdout
    t.run("A", "sync")
    proc = t.run("A", "update", "1", "--title", "t", check=False)
    assert proc.returncode == 1 and "owned by b (b@x)" in proc.stderr
