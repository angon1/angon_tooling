"""ADR 0031 (task #0267): the drive backend. `team/` links to a sync-client folder; a claim is a `claim.lock` created
exclusively, a settle window and a re-read with the client's conflict copies, and the earliest lock holds. Two machines
on their own folders, FakeClient between them (tests/drive_fixture.py); claims run in-process so the settle window
(DriveBackend.wait) can run the client or nothing."""
import json
import os

import pytest

from angon.tasks import ops, team
from angon.tasks.store import TaskError
from angon.tasks.team_drive import LOCK, DriveBackend
from drive_fixture import STYLES, DriveTeam, FakeClient

TASK = "tasks/0001_x"


@pytest.fixture
def drive(tmp_path):
    return DriveTeam(tmp_path)


def planned(t):
    """Planned task 0001 created on A and synced to B."""
    t.run("A", "new", "--slug", "x", "--type", "feature", "--status", "planned")
    t.client.sync()


def claim(t, machine, take_over=None):
    with t.on(machine) as root:
        return ops.claim_task(root / "tasks", root, "1", take_over=take_over)


def release(t, machine):
    with t.on(machine) as root:
        return ops.release_task(root / "tasks", root, "1")


def meta(t, machine):
    return json.loads((t.dir(machine) / TASK / "task.json").read_text())


def locks(t, machine):
    return sorted(p.name for p in (t.dir(machine) / TASK).glob("claim*.lock"))


def waits(monkeypatch, then=None):
    """Patch the settle window: count its calls and run `then` (the client syncing) in it."""
    calls = []

    def wait(self):
        calls.append(self)
        if then:
            then()
    monkeypatch.setattr(DriveBackend, "wait", wait)
    return calls


def test_render_links_team_to_the_drive_folder(drive):
    p = drive.machines["A"]
    assert os.readlink(p.root / "team") == str(drive.folders["A"])
    assert os.readlink(p.root / "tasks") == "team/tasks"
    assert (drive.folders["A"] / "tasks").is_dir() and not (drive.folders["A"] / ".gitignore").exists()
    again = p.angon("render").stdout
    assert "0 written/updated" in again


def test_render_stops_on_a_missing_drive_folder(project, tmp_path):
    project.config(components=["core", "tasks"], repos=[],
                   team={"backend": "drive", "remote": str(tmp_path / "nope")})
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "drive folder" in out.stderr and "nothing was changed" in out.stderr
    assert not (project.root / "team").exists() and not (project.root / "tasks").is_symlink()


def test_backend_and_sync_points_do_nothing_on_a_drive(drive):
    root = drive.dir("A")
    backend = team.backend_for(root, timeout=5)
    assert isinstance(backend, DriveBackend) and backend.synced_by_client
    with drive.on("A"):
        assert backend.me() == "a@x"
    out = ops.sync_team(root / "tasks", root, "sync", backend=backend)
    assert out == {"synced": True, "pulled": 0, "changed": [], "conflicts": [], "published": 0, "rounds": 1}
    assert backend.repair() == [] and backend.set_aside(TASK) is None and backend.synced_at() is None


def test_claim_writes_the_lock_waits_and_sets_the_owner(drive, monkeypatch):
    planned(drive)
    calls = waits(monkeypatch)
    out = claim(drive, "A")
    assert out["owner"] == "a@x" and out["status"] == "in_progress" and len(calls) == 1
    lock = json.loads((drive.dir("A") / TASK / LOCK).read_text())
    assert lock["owner"] == "a@x" and set(lock) == {"owner", "host", "at"}
    assert claim(drive, "A")["owner"] == "a@x" and len(calls) == 1  # my own lock: no new wait


@pytest.mark.parametrize("style", STYLES)
def test_lost_claim_inside_the_settle_window(tmp_path, monkeypatch, style):
    """T18 (claim part): B claimed first, its client had not synced; A's settle window meets B's lock as a conflict
    copy (any client's naming): A loses to the earliest lock and removes its own."""
    t = DriveTeam(tmp_path, style=style)
    planned(t)
    waits(monkeypatch)
    claim(t, "B")
    waits(monkeypatch, then=t.client.sync)
    with pytest.raises(TaskError, match="claimed by b"):
        claim(t, "A")
    assert len(locks(t, "A")) == 1  # A's version gone, B's left (under the name or a copy name)
    t.client.sync()
    assert locks(t, "A") == locks(t, "B") and len(locks(t, "B")) == 1
    assert json.loads(next((t.dir("B") / TASK).glob("claim*.lock")).read_text())["owner"] == "b@x"
    assert meta(t, "A")["owner"] == meta(t, "B")["owner"] == "b@x"


def test_synced_lock_refuses_at_once(drive, monkeypatch):
    planned(drive)
    calls = waits(monkeypatch)
    claim(drive, "A")
    drive.client.sync()
    with pytest.raises(TaskError, match="claimed by a"):
        claim(drive, "B")
    assert len(calls) == 1 and locks(drive, "B") == [LOCK] and meta(drive, "B")["owner"] == "a@x"


def test_release_frees_the_lock(drive, monkeypatch):
    planned(drive)
    waits(monkeypatch)
    claim(drive, "A")
    drive.client.sync()
    out = release(drive, "A")
    assert "owner" not in out and out["status"] == "planned" and locks(drive, "A") == []
    drive.client.sync()
    assert claim(drive, "B")["owner"] == "b@x"


def test_take_over_replaces_the_lock(drive, monkeypatch):
    planned(drive)
    waits(monkeypatch)
    claim(drive, "A")
    drive.client.sync()
    out = claim(drive, "B", take_over="a is away")
    assert out["owner"] == "b@x"
    assert json.loads((drive.dir("B") / TASK / LOCK).read_text())["owner"] == "b@x"
    drive.client.sync()
    assert locks(drive, "A") == [LOCK] and meta(drive, "A")["owner"] == "b@x"


def test_a_failed_claim_removes_its_lock(drive, monkeypatch):
    """A task owned without a lock (`new` in progress): the lock passes, the owner check refuses, the lock goes."""
    drive.run("A", "new", "--slug", "x", "--type", "feature")
    drive.client.sync()
    waits(monkeypatch)
    with pytest.raises(TaskError, match="claimed by a"):
        claim(drive, "B")
    assert locks(drive, "B") == []


def test_claims_the_client_does_not_meet_both_succeed(drive, monkeypatch):
    """The documented limit: no sync inside either window, both claims stand; the client then leaves a copy and the
    earliest lock is the holder (the next sync point resolves it: test_team_drive_scan.py, task #0268)."""
    planned(drive)
    waits(monkeypatch)
    assert claim(drive, "B")["owner"] == "b@x"
    assert claim(drive, "A")["owner"] == "a@x"
    drive.client.sync()
    assert len(locks(drive, "A")) == 2
    with drive.on("A") as root:
        assert team.backend_for(root).holder(root / TASK)["owner"] == "b@x"


def test_fake_client_copy_names(tmp_path):
    for style, name in (("gdrive", "x (1).md"), ("onedrive", "x-B.md")):
        folders = {h: tmp_path / style / h for h in ("A", "B")}
        for h, f in folders.items():
            f.mkdir(parents=True)
            (f / "x.md").write_text(h)
            os.utime(f / "x.md", ns=(1, 1 if h == "B" else 2))
        FakeClient(folders, style).sync()
        assert sorted(p.name for p in folders["B"].iterdir()) == sorted(["x.md", name])
        assert (folders["B"] / "x.md").read_text() == "A" and (folders["B"] / name).read_text() == "B"


def test_session_status_names_the_drive_folder(tmp_path):
    t = DriveTeam(tmp_path, components=("core", "tasks", "session-status"))
    out = t.machines["A"].hook("session_status.py", {"source": "startup"}, env=t.env("A")).stdout
    assert f"Team: drive folder {t.folders['A']} (synced by its client; claims are best effort)" in out


def test_team_init_and_join_refuse_a_drive(drive):
    for action in ("init", "join"):
        proc = drive.run("A", "team", action, check=False)
        assert proc.returncode == 1 and f"team {action} is for the git backend" in proc.stderr


def test_setup_script_has_no_clone_line_for_a_drive(drive):
    from conftest import run
    p = drive.machines["A"]
    p.angon("export-setup", "--tooling-url", "https://example.invalid/t.git")
    text = p.read("setup_demo.sh")
    assert "'team|" not in text
    guide = run(["bash", str(p.root / "setup_demo.sh"), "--guide"]).stdout
    assert f"team drive folder {drive.folders['A']}" in guide and "git config --global user.email" in guide


def test_owner_guard_blocks_another_owners_dir_on_a_drive(drive):
    """On a drive nothing publishes (no filter): the owner guard and the library are the only checks."""
    planned(drive)
    path = drive.folders["A"] / TASK / "task.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "owner": "a@x", "status": "in_progress"}) + "\n")
    drive.client.sync()
    procs = {}
    for machine in ("A", "B"):
        p = drive.machines[machine]
        assert "owner_guard.py" in p.read(".claude/settings.json")
        procs[machine] = p.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(p.root),
                                                   "tool_input": {"file_path": str(p.root / TASK / "memo.md")}},
                                env=drive.env(machine))
    assert procs["A"].returncode == 0, procs["A"].stderr
    assert procs["B"].returncode == 2 and "owned by a (a@x)" in procs["B"].stderr
