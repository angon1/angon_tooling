"""ADR 0031 (task #0268): the drive backend's conflict-copy scanner (S8 T18: each client's copy names, duplicate id).
Every sync point (Backend.pull) and `sync --repair` treat a sync client's copy as the other side of a conflict: a
task.json copy merged by the field rules (C3), any other copy set aside to `.conflicts/` (C4), the earliest of several
claim locks kept (C1); a duplicate local id is renumbered by `created` order. All flagged, logged, nothing lost."""
import json

import pytest

from angon.tasks import ops
from angon.tasks.team_drive import LOCK, copy_of, local_only
from angon.tasks.team_merge import FLAG
from drive_fixture import STYLES, DriveTeam
from test_team_drive import TASK, claim, drive, locks, meta, planned, waits  # noqa: F401 (drive: a fixture)


COPY_STYLES = ("gdrive", "dropbox")  # the copy names the scanner knows; OneDrive's `x-HOST.ext` is not one (F6)


def sync(t, machine):
    with t.on(machine) as root:
        return ops.sync_team(root / "tasks", root, "sync")["conflicts"]


def files(t, machine, rel=TASK):
    return sorted(p.name for p in (t.dir(machine) / rel).iterdir() if p.is_file())


def aside(t, machine, rel=TASK):
    """{name: content} of the files set aside under <rel>/.conflicts/."""
    return {p.name: p.read_text() for p in (t.dir(machine) / rel / ".conflicts").rglob("*") if p.is_file()}


def log(t, machine):
    return (t.dir(machine) / "tasks/conflicts.log").read_text()


@pytest.mark.parametrize("name, original", [
    ("task (1).json", "task.json"), ("x (1).md", "x.md"),
    ("memo (b's conflicted copy 2026-12-01).md", "memo.md"), ("claim (1).lock", LOCK),
    ("fix-login.md", None), ("spec (1).md", None), ("notes-v2.md", None), ("task.json", None),
    ("memo-DESKTOP-AB12.md", None), ("claim-B.lock", None), ("report-2.md", None), ("design-V2.md", None),
    ("plan-FINAL.md", None)])
def test_copy_names(name, original):
    """`(N)` and Dropbox names are copies; a `-suffix` never is (no OneDrive pattern: F6, task #0275)."""
    names = {"task.json", "memo.md", LOCK, "notes.md", "fix.md", "x.md", "report.md", "design.md", "plan.md", name}
    assert copy_of(name, names) == original


def test_local_only_paths():
    assert local_only("tasks/0001_x/tmp/a (1).txt") and local_only("notes/scratch/y (1).md")
    assert local_only("tasks/0001_x/.conflicts/20261201T000000Z-a/memo.md")
    assert local_only("notes/angon_feedback (1).md")
    assert not local_only("tasks/0001_x/memo.md") and not local_only("notes/x.md")


@pytest.mark.parametrize("style", COPY_STYLES)
def test_task_json_copy_is_merged(tmp_path, style):
    """C3 through a copy: lists union, one title kept, the other in the log, flagged, the copy set aside."""
    t = DriveTeam(tmp_path, style=style)
    planned(t)
    t.run("A", "update", "1", "--touch", "a.py", "--title", "Title A")
    t.run("B", "update", "1", "--touch", "b.py", "--title", "Title B")
    t.client.sync()
    assert len(files(t, "A")) == 3  # task.json, memo.md and the copy
    out = sync(t, "A")
    assert [(e["path"], e["kept"]) for e in out] == [(f"{TASK}/task.json", "merged")]
    m = meta(t, "A")
    assert sorted(m["touched"]) == ["a.py", "b.py"] and m[FLAG] is True and m["id"] == "0001"
    lost = ({"Title A", "Title B"} - {m["title"]}).pop()
    assert lost in log(t, "A") and list(aside(t, "A")) == ["task.json"]
    assert files(t, "A") == ["memo.md", "task.json"]
    t.client.sync()
    assert files(t, "B") == ["memo.md", "task.json"] and meta(t, "B")[FLAG] is True
    assert sync(t, "B") == []


@pytest.mark.parametrize("style", COPY_STYLES)
def test_memo_copy_is_set_aside(tmp_path, style):
    """C4 through a copy: the plain memo stays, the copy goes to .conflicts/ under the memo's name, flagged;
    `sync --resolve` clears it."""
    t = DriveTeam(tmp_path, style=style)
    planned(t)
    for machine in ("A", "B"):
        with open(t.dir(machine) / TASK / "memo.md", "a") as f:
            f.write(f"line of {machine}\n")
    t.client.sync()
    kept = (t.dir("A") / TASK / "memo.md").read_text()
    out = sync(t, "A")
    assert [(e["path"], e["kept"]) for e in out] == [(f"{TASK}/memo.md", "the plain file")]
    assert (t.dir("A") / TASK / "memo.md").read_text() == kept
    copy = aside(t, "A")["memo.md"]
    assert copy != kept and {"line of A", "line of B"} == {copy.splitlines()[-1], kept.splitlines()[-1]}
    assert meta(t, "A")[FLAG] is True and files(t, "A") == ["memo.md", "task.json"]
    assert f"{TASK}/memo.md" in log(t, "A")
    t.client.sync()
    t.run("B", "sync", "--resolve", "1")
    assert FLAG not in meta(t, "B") and not (t.dir("B") / TASK / ".conflicts").exists()


@pytest.mark.parametrize("style", COPY_STYLES)
def test_notes_copy_is_set_aside(tmp_path, style):
    t = DriveTeam(tmp_path, style=style)
    (t.dir("A") / "notes/x.md").write_text("note\n")
    t.client.sync()
    for machine in ("A", "B"):
        (t.dir(machine) / "notes/x.md").write_text(f"changed on {machine}\n")
    t.client.sync()
    out = sync(t, "A")
    assert [e["path"] for e in out] == ["notes/x.md"]
    assert list(aside(t, "A", "notes")) == ["x.md"] and files(t, "A", "notes") == ["x.md"]


@pytest.mark.parametrize("style", STYLES)
def test_two_claim_locks_keep_the_earliest(tmp_path, monkeypatch, style):
    """C1 after a missed settle window: one claim.lock of the earliest claimant, the other set aside, the owner
    follows the lock whichever task.json the client kept, flagged."""
    t = DriveTeam(tmp_path, style=style)
    planned(t)
    waits(monkeypatch)
    claim(t, "B")
    claim(t, "A")
    t.client.sync()
    assert len(locks(t, "A")) == 2
    out = sync(t, "A")
    assert f"{TASK}/{LOCK}" in [e["path"] for e in out]
    assert locks(t, "A") == [LOCK] and json.loads((t.dir("A") / TASK / LOCK).read_text())["owner"] == "b@x"
    m = meta(t, "A")
    assert m["owner"] == "b@x" and m[FLAG] is True and LOCK in aside(t, "A")
    t.client.sync()
    assert locks(t, "B") == [LOCK] and meta(t, "B")["owner"] == "b@x"
    assert sync(t, "B") == [] and sync(t, "A") == []


@pytest.mark.parametrize("style", STYLES)
def test_duplicate_id_renumbers_the_later_task(tmp_path, style):
    """Ids are reserved per machine (tasks/.ids): two machines create 0001 before the client syncs; the task created
    first keeps it, the other gets the next free id, flagged."""
    t = DriveTeam(tmp_path, style=style)
    for machine, slug, created in (("A", "a", "2026-12-01T10:00:02"), ("B", "b", "2026-12-01T10:00:01")):
        t.run(machine, "new", "--slug", slug, "--type", "feature", "--status", "planned")
        d = t.dir(machine) / f"tasks/0001_{slug}"
        m = json.loads((d / "task.json").read_text())
        m["created"] = created
        (d / "task.json").write_text(json.dumps(m))
    t.client.sync()
    out = sync(t, "A")
    assert [(e["path"], e["kept"]) for e in out] == [("tasks/0001_a", "tasks/0002_a")]
    dirs = sorted(p.name for p in (t.dir("A") / "tasks").iterdir() if p.is_dir() and p.name[0].isdigit())
    assert dirs == ["0001_b", "0002_a"]
    m = json.loads((t.dir("A") / "tasks/0002_a/task.json").read_text())
    assert m["id"] == "0002" and m[FLAG] is True and "duplicate id 0001" in log(t, "A")
    assert FLAG not in json.loads((t.dir("A") / "tasks/0001_b/task.json").read_text())
    t.client.sync()
    assert sorted(p.name for p in (t.dir("B") / "tasks").iterdir() if p.is_dir() and p.name[0].isdigit()) == dirs
    assert sync(t, "B") == [] and sync(t, "A") == []


def made(t, machine, slug, created, **fields):
    """Task `slug` created on `machine` with the next id there, its `created` and other task.json fields set."""
    t.run(machine, "new", "--slug", slug, "--type", "feature", "--status", "planned")
    d = next((t.dir(machine) / "tasks").glob(f"*_{slug}"))
    m = json.loads((d / "task.json").read_text())
    m.update(created=created, **fields)
    (d / "task.json").write_text(json.dumps(m))
    return d.name


def task_meta(t, machine, name):
    return json.loads((t.dir(machine) / "tasks" / name / "task.json").read_text())


def test_duplicate_id_flags_the_referrers_of_the_renumbered_task(drive):
    """B's 0001 (later) with a child and a dependent renumbered: they are flagged and listed in the log line, their
    references left as they are (F4, task #0275)."""
    made(drive, "A", "a", "2026-12-01T10:00:01")
    made(drive, "B", "b", "2026-12-01T10:00:02", type="milestone")
    made(drive, "B", "child", "2026-12-01T10:00:03", parent="0001")
    made(drive, "B", "dep", "2026-12-01T10:00:04", depends_on=["0001"])
    drive.client.sync()
    out = sync(drive, "A")
    assert [(e["path"], e["kept"]) for e in out] == [("tasks/0001_b", "tasks/0004_b")]
    for name in ("0002_child", "0003_dep"):
        assert task_meta(drive, "A", name)[FLAG] is True
    assert task_meta(drive, "A", "0002_child")["parent"] == "0001"
    assert task_meta(drive, "A", "0003_dep")["depends_on"] == ["0001"]
    assert FLAG not in task_meta(drive, "A", "0001_a")
    line = next(x for x in log(drive, "A").splitlines() if "duplicate id 0001" in x)
    assert "0002, 0003" in line
    assert sync(drive, "A") == []


@pytest.mark.parametrize("status", ["in_progress", "blocked"])
def test_duplicate_id_in_progress_is_flagged_not_renumbered(drive, status):
    """A later duplicate in progress or blocked keeps its dir (its owner's agent writes there): flagged and logged
    only (F4, task #0275)."""
    made(drive, "A", "a", "2026-12-01T10:00:01")
    made(drive, "B", "b", "2026-12-01T10:00:02", status=status)
    drive.client.sync()
    out = sync(drive, "A")
    assert [(e["path"], e["kept"]) for e in out] == [("tasks/0001_b", "tasks/0001_b")]
    assert task_meta(drive, "A", "0001_b")[FLAG] is True and FLAG not in task_meta(drive, "A", "0001_a")
    assert f"duplicate id 0001 ({status})" in log(drive, "A")
    assert sync(drive, "A") == []


def test_copies_of_machine_local_files_are_ignored(drive):
    planned(drive)
    root = drive.dir("A")
    made = [TASK + "/tmp/a.txt", TASK + "/tmp/a (1).txt", "notes/scratch/y.md", "notes/scratch/y (1).md",
            "tasks/tasks_map (1).json"]
    for rel in made:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x")
    assert sync(drive, "A") == []
    assert all((root / rel).exists() for rel in made) and FLAG not in meta(drive, "A")


def test_sync_repair_lists_the_resolutions_once(drive):
    planned(drive)
    root = drive.dir("A")
    (root / TASK / "memo (1).md").write_text("other\n")
    first = json.loads(drive.run("A", "sync", "--repair").stdout)
    assert first["repaired"] == [f"{TASK}/memo.md: changed on two machines (sync-client copy)"]
    assert first["conflicts"] == []
    assert json.loads(drive.run("A", "sync", "--repair").stdout)["repaired"] == []
