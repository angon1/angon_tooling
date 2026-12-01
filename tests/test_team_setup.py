"""ADR 0031 decision 10 (task #0266): `tasks.py team init` turns the local tasks/ and notes/ into the team repo and
sets owner on the developer's active tasks; `tasks.py team join` clones it and is refused while the local tasks/
holds task dirs. Also the setup script's team entry and discover skipping the team repo. The remote is a bare repo
on disk (tests/team_fixture.py)."""
import json
import os
import platform
import sys

from conftest import git_repo, run
from team_fixture import add_team, bare, solo

HOST = platform.node().split(".")[0]
NO_GLOBAL = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def remote_files(remote, ref="main"):
    return run(["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", ref]).stdout.split()


def remote_meta(remote, rel, ref="main"):
    return json.loads(run(["git", "--git-dir", str(remote), "show", f"{ref}:{rel}/task.json"]).stdout)


def remote_log(remote, ref="main"):
    return run(["git", "--git-dir", str(remote), "log", "--format=%s", ref]).stdout.splitlines()


def tasks(p, *args, env=None, check=True):
    return run([sys.executable, str(p.root / ".claude/angon/bin/tasks.py"), *args], env=env, check=check)


def initiated(root, remote):
    """A solo project S with 0001 in progress, 0002 planned, 0003 blocked and notes, turned into the team repo."""
    p = solo(root)
    p.tasks("new", "--slug", "x", "--type", "feature")
    p.tasks("new", "--slug", "y", "--type", "feature", "--status", "planned")
    p.tasks("new", "--slug", "z", "--type", "feature")
    p.tasks("update", "3", "--status", "blocked")
    (p.root / "notes/a.md").write_text("a\n")
    (p.root / "notes/scratch").mkdir()
    (p.root / "notes/scratch/s.md").write_text("s\n")
    add_team(p, remote)
    p.init = json.loads(p.tasks("team", "init", "--email", "a@x").stdout)
    return p


def test_init_moves_tasks_and_notes_into_the_team_repo(tmp_path):
    remote = bare(tmp_path)
    p = initiated(tmp_path, remote)
    assert os.readlink(p.root / "tasks") == "team/tasks" and os.readlink(p.root / "notes") == "team/notes"
    files = remote_files(remote)
    for rel in ("tasks/0001_x/task.json", "tasks/0001_x/memo.md", "tasks/0002_y/task.json", "notes/a.md",
                ".gitignore", ".gitattributes"):
        assert rel in files, rel
    assert not any(f.startswith("notes/scratch/") or f.endswith("tasks_map.json") for f in files)
    assert p.read("notes/scratch/s.md") == "s\n"  # local-only, moved along
    assert remote_meta(remote, "tasks/0001_x")["owner"] == "a@x"
    assert remote_meta(remote, "tasks/0003_z")["owner"] == "a@x"
    assert "owner" not in remote_meta(remote, "tasks/0002_y")
    assert remote_log(remote) == [f"sync: a@{HOST} team init"]
    assert p.init["owner_set"] == ["0001", "0003"] and p.init["synced"] is True
    assert len(p.tasks("list").stdout.splitlines()) == 3
    driver = run(["git", "-C", str(p.root / "team"), "config", "merge.angon-task.driver"]).stdout
    assert driver.strip().endswith("merge-driver %O %A %B %P")


def test_init_refused_on_a_remote_with_tasks(tmp_path):
    remote = bare(tmp_path, {"tasks/0009_q/task.json": "{}\n"})
    p = solo(tmp_path)
    p.tasks("new", "--slug", "x", "--type", "feature")
    add_team(p, remote)
    proc = p.tasks("team", "init", "--email", "a@x", check=False)
    assert proc.returncode == 1 and "tasks.py team join" in proc.stderr
    assert not (p.root / "tasks").is_symlink() and (p.root / "tasks/0001_x/task.json").exists()


def test_init_without_user_email_moves_nothing(tmp_path):
    p = solo(tmp_path)
    p.tasks("new", "--slug", "x", "--type", "feature")
    add_team(p, bare(tmp_path))
    proc = tasks(p, "team", "init", env=NO_GLOBAL, check=False)
    assert proc.returncode == 1 and "user.email" in proc.stderr
    assert not (p.root / "tasks").is_symlink() and (p.root / "tasks/0001_x/task.json").exists()


def test_init_offline_keeps_the_move_and_the_next_sync_publishes(tmp_path):
    remote = bare(tmp_path)
    p = solo(tmp_path)
    p.tasks("new", "--slug", "x", "--type", "feature")
    add_team(p, remote)
    run(["git", "clone", "-q", str(remote), str(p.root / "team")])  # cloned earlier; the remote is gone now
    away = remote.with_name("away.git")
    remote.rename(away)
    proc = p.tasks("team", "init", "--email", "a@x", check=False)
    assert proc.returncode == 3, proc.stderr
    out = json.loads(proc.stdout)
    assert out["synced"] is False and out["unpublished"] == 1 and "next sync" in out["message"]
    assert (p.root / "tasks").is_symlink() and p.exists("team/tasks/0001_x/task.json")
    away.rename(remote)
    p.tasks("sync")
    assert "tasks/0001_x/task.json" in remote_files(remote)


def test_join_refused_with_local_task_dirs(tmp_path):
    p = solo(tmp_path)
    p.tasks("new", "--slug", "x", "--type", "feature")
    add_team(p, bare(tmp_path))
    proc = p.tasks("team", "join", "--email", "b@x", check=False)
    assert proc.returncode == 1 and "0001_x" in proc.stderr and "team init" in proc.stderr
    assert not (p.root / "team").exists() and not (p.root / "tasks").is_symlink()


def test_join_refused_for_a_private_note(tmp_path):
    p = solo(tmp_path)
    (p.root / "notes/private.md").write_text("mine\n")
    add_team(p, bare(tmp_path))
    proc = p.tasks("team", "join", "--email", "b@x", check=False)
    assert proc.returncode == 1 and "notes/private.md" in proc.stderr
    assert not (p.root / "notes").is_symlink() and p.read("notes/private.md") == "mine\n"


def test_join_clones_links_and_lets_b_claim(tmp_path):
    remote = bare(tmp_path, branch="master")  # HEAD names a branch the trunk (main) never gets
    a = initiated(tmp_path, remote)
    b = solo(tmp_path, "B")
    assert b.exists("tasks/tasks_map.json")
    (b.root / "notes/scratch").mkdir()
    (b.root / "notes/scratch/b.md").write_text("b\n")
    add_team(b, remote)
    out = json.loads(b.tasks("team", "join", "--email", "b@x").stdout)
    assert out["synced"] is True and out["tasks"] == 3
    assert os.readlink(b.root / "tasks") == "team/tasks" and os.readlink(b.root / "notes") == "team/notes"
    assert run(["git", "-C", str(b.root / "team"), "branch", "--show-current"]).stdout.strip() == "main"
    for sub in ("scripts", "logs", "tmp"):
        assert (b.root / "tasks/0002_y" / sub).is_dir(), sub
    assert b.read("notes/a.md") == "a\n" and b.read("notes/scratch/b.md") == "b\n"
    assert "0002" in json.dumps(json.loads(b.read("tasks/tasks_map.json")))
    assert run(["git", "-C", str(b.root / "team"), "config", "user.email"]).stdout.strip() == "b@x"
    assert run(["git", "-C", str(b.root / "team"), "config", "merge.angon-task.driver"]).stdout.strip()

    b.tasks("claim", "2")
    assert remote_meta(remote, "tasks/0002_y")["owner"] == "b@x"
    a.tasks("sync")
    assert json.loads(a.read("tasks/0002_y/task.json"))["owner"] == "b@x"


def test_team_commands_need_the_team_key(tmp_path):
    p = solo(tmp_path)
    for action in ("init", "join"):
        proc = p.tasks("team", action, check=False)
        assert proc.returncode == 1 and "team config key" in proc.stderr


def test_init_twice_is_refused(tmp_path):
    p = initiated(tmp_path, bare(tmp_path))
    proc = p.tasks("team", "init", check=False)
    assert proc.returncode == 1 and "already" in proc.stderr


def test_setup_script_clones_the_team_repo(project, tmp_path):
    remote = bare(tmp_path)
    project.config(components=["core", "tasks"], repos=[], team={"backend": "git", "remote": str(remote)})
    project.angon("export-setup", "--tooling-url", "https://example.invalid/t.git")
    text = project.read("setup_demo.sh")
    assert f"  'team|{remote}|'\n" in text
    guide = run(["bash", str(project.root / "setup_demo.sh"), "--guide"]).stdout
    assert "git -C team config user.email" in guide


def test_discover_skips_the_team_repo(project, tmp_path):
    git_repo(project.root / "svc-api", {"pyproject.toml": "[project]\n"})
    git_repo(project.root / "team", {".gitattributes": "tasks/*/task.json merge=angon-task\n"})
    d = json.loads(project.angon("discover").stdout)
    assert [r["name"] for r in d["repos"]] == ["svc-api"]
