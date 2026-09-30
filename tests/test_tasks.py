import json
import subprocess
import sys

import pytest


@pytest.fixture
def proj(project):
    project.config(modules=["core", "tasks"])
    project.angon("render")
    return project


def test_new_creates_dir_meta_memo_and_map(proj):
    out = json.loads(proj.tasks("new", "--type", "feature", "--slug", "Add Login", "--repos", "api,web",
                                "--title", "Add login", "--description", "d").stdout)
    assert out["task_dir"] == "tasks/0001_add_login" and out["branch"] == "feature/0001-add-login"
    d = proj.root / "tasks/0001_add_login"
    assert {p.name for p in d.iterdir()} >= {"task.json", "memo.md", "scripts", "logs", "tmp"}
    assert "# 0001 — Add login" in (d / "memo.md").read_text()
    m = json.loads(proj.read("tasks/tasks_map.json"))
    assert m["0001_add_login"]["repos"] == ["api", "web"]


def test_no_repos_means_no_branch(proj):
    out = json.loads(proj.tasks("new", "--type", "analysis", "--slug", "look").stdout)
    assert out["branch"] is None


def test_numbers_continue_after_existing_dirs(proj):
    (proj.root / "tasks/0007_manual").mkdir()
    out = json.loads(proj.tasks("new", "--slug", "next").stdout)
    assert out["id"] == "0008"


def test_parallel_allocation_is_unique(proj):
    procs = [subprocess.Popen([sys.executable, str(proj.root / ".claude/angon/bin/tasks.py"), "new",
                               "--slug", f"t{i}"], stdout=subprocess.DEVNULL) for i in range(12)]
    assert all(p.wait() == 0 for p in procs)
    ids = [p.name[:4] for p in (proj.root / "tasks").iterdir() if p.name[:4].isdigit()]
    assert len(ids) == 12 and len(set(ids)) == 12
    proj.tasks("build-map")
    assert len(json.loads(proj.read("tasks/tasks_map.json"))) == 12


def test_update_status_touch_repos(proj):
    proj.tasks("new", "--slug", "x", "--repos", "api")
    proj.tasks("update", "1", "--status", "done", "--touch", "a.py", "b.py", "--repos", "web")
    proj.tasks("update", "0001", "--touch", "a.py")
    meta = json.loads(proj.read("tasks/0001_x/task.json"))
    assert meta["status"] == "done" and meta["touched"] == ["a.py", "b.py"] and meta["repos"] == ["api", "web"]
    assert json.loads(proj.read("tasks/tasks_map.json"))["0001_x"]["status"] == "done"


def test_missing_task_and_dir_without_meta(proj):
    assert proj.tasks("update", "42", check=False).returncode == 1
    (proj.root / "tasks/0003_manual").mkdir()
    assert "without task.json: 0003_manual" in proj.tasks("build-map").stdout
