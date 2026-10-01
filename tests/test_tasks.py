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
    memo = (d / "memo.md").read_text()
    assert "# 0001 — Add login" in memo and "## Acceptance criteria" in memo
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


def new(proj, slug, *args):
    return json.loads(proj.tasks("new", "--slug", slug, *args).stdout)


def test_new_defaults_for_planning_fields(proj):
    out = new(proj, "x")
    assert out["status"] == "in_progress" and out["parent"] is None and out["depends_on"] == []
    assert out["source"] == "chat" and out["external_ref"] is None


def test_planned_children_with_dependencies(proj):
    new(proj, "feature", "--type", "feature")
    a = new(proj, "contract", "--status", "planned", "--parent", "1", "--source", "materials")
    b = new(proj, "impl", "--status", "planned", "--parent", "0001", "--depends-on", "2", "--repos", "api")
    assert a["status"] == "planned" and a["parent"] == "0001" and a["source"] == "materials"
    assert b["depends_on"] == ["0002"] and b["branch"] is None  # no --type -> no branch
    entry = json.loads(proj.read("tasks/tasks_map.json"))["0003_impl"]
    assert entry["parent"] == "0001" and entry["depends_on"] == ["0002"] and entry["external_ref"] is None
    assert "(after 0002)" in proj.tasks("list").stdout


def test_new_rejects_unknown_links_without_leaving_a_dir(proj):
    assert proj.tasks("new", "--slug", "x", "--parent", "9", check=False).returncode == 1
    assert proj.tasks("new", "--slug", "x", "--depends-on", "1,9", check=False).returncode == 1
    assert proj.tasks("new", "--slug", "x", "--status", "done", check=False).returncode != 0
    assert not list((proj.root / "tasks").glob("0*"))
    assert new(proj, "ok")["id"] == "0001"


def test_next_respects_dependencies_parent_and_scope(proj):
    new(proj, "feature")                                                     # 0001 parent
    new(proj, "a", "--status", "planned", "--parent", "1")                   # 0002
    new(proj, "b", "--status", "planned", "--parent", "1", "--depends-on", "2")  # 0003
    new(proj, "other", "--status", "planned", "--depends-on", "3")           # 0004
    nxt = lambda *a: json.loads(proj.tasks("next", *a).stdout)
    out = nxt()
    assert out["next"]["id"] == "0002" and out["next"]["task_dir"] == "tasks/0002_a"
    assert out["waiting"] == {"0003": ["0002"], "0004": ["0003"]}
    proj.tasks("update", "2", "--status", "in_progress")
    assert nxt()["next"] is None
    proj.tasks("update", "2", "--status", "done")
    assert nxt()["next"]["id"] == "0003"
    proj.tasks("update", "3", "--status", "done")
    assert nxt("--parent", "1")["next"] is None and nxt()["next"]["id"] == "0004"


def test_next_skips_planned_parent(proj):
    new(proj, "feature", "--status", "planned")
    new(proj, "child", "--status", "planned", "--parent", "1")
    assert json.loads(proj.tasks("next").stdout)["next"]["id"] == "0002"


def test_update_links_and_cycle_detection(proj):
    for s in ("a", "b", "c"):
        new(proj, s, "--status", "planned")
    proj.tasks("update", "2", "--depends-on", "1", "--external-ref", "PROJ-7", "--parent", "3")
    proj.tasks("update", "3", "--depends-on", "2")
    meta = json.loads(proj.read("tasks/0002_b/task.json"))
    assert meta["depends_on"] == ["0001"] and meta["external_ref"] == "PROJ-7" and meta["parent"] == "0003"
    assert proj.tasks("update", "1", "--depends-on", "3", check=False).returncode == 1  # 1 -> 3 -> 2 -> 1
    assert proj.tasks("update", "1", "--depends-on", "1", check=False).returncode == 1
    assert json.loads(proj.read("tasks/0001_a/task.json"))["depends_on"] == []
    proj.tasks("update", "2", "--depends-on", "", "--external-ref", "", "--parent", "")
    meta = json.loads(proj.read("tasks/0002_b/task.json"))
    assert meta["depends_on"] == [] and meta["external_ref"] is None and meta["parent"] is None


def test_old_task_json_without_new_fields_still_works(proj):
    d = proj.root / "tasks/0001_legacy"
    d.mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"id": "0001", "slug": "legacy", "status": "done", "touched": []}))
    new(proj, "x", "--status", "planned", "--depends-on", "1")
    assert json.loads(proj.tasks("next").stdout)["next"]["id"] == "0002"
    proj.tasks("update", "1", "--touch", "a.py")
