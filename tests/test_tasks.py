import os
import json
import shutil
import subprocess
import sys

import pytest

PYTHONPATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the checkout: `angon` for checkout scripts


@pytest.fixture
def proj(project):
    project.config(components=["core", "tasks"])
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


def test_cli_new_ticket_and_child(proj):
    out = json.loads(proj.tasks("new", "--ticket", "3241", "--slug", "x", "--type", "feature", "--repos", "api").stdout)
    assert out["id"] == "3241" and out["task_dir"] == "tasks/3241_x" and out["external_ref"] == "3241"
    child = json.loads(proj.tasks("new", "--parent", "3241", "--slug", "api x", "--type", "feature",
                                  "--repos", "api").stdout)
    assert child["id"] == "3241-1" and child["branch"] == "feature/3241-1-api-x"
    assert json.loads(proj.tasks("show", "3241-1").stdout)["slug"] == "api_x"
    proc = proj.tasks("new", "--ticket", "3241", "--slug", "again", check=False)
    assert proc.returncode == 1 and "already" in proc.stderr
    proc = proj.tasks("new", "--ticket", "1", "--external-ref", "JB-1", "--slug", "y", check=False)
    assert proc.returncode == 2 and "not allowed with" in proc.stderr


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
    proj.tasks("update", "1", "--touch", "a.py", "b.py", "--repos", "api,web")
    proj.tasks("close", "1")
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
    proj.tasks("close", "2")
    assert nxt()["next"]["id"] == "0003"
    proj.tasks("close", "3")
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


def plan_file(proj, plan):
    path = proj.root / "notes/plan.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(plan))
    return str(path)


PLAN = {"source": "materials",
        "parent": {"slug": "mvp", "title": "MVP", "description": "Skeleton + MVP"},
        "tasks": [
            {"ref": 1, "slug": "contract", "title": "Contract", "type": "feature", "description": "API contract",
             "acceptance": ["openapi.json lists 4 endpoints"]},
            {"ref": 2, "slug": "api-skeleton", "title": "API skeleton", "type": "feature", "repos": ["api"],
             "depends_on": [1], "description": "FastAPI app", "goal": "Health endpoint and tooling.",
             "acceptance": ["GET /api/v1/health -> ok", "uv run pytest green"], "context": ["docs/project-map.md"]},
            {"ref": 3, "slug": "web", "type": "feature", "repos": ["web"], "depends_on": [1, 2]}]}


def test_new_batch_creates_parent_children_and_memos(proj):
    out = json.loads(proj.tasks("new-batch", plan_file(proj, PLAN)).stdout)
    assert out["parent"] == "0001" and [t["id"] for t in out["tasks"]] == ["0002", "0003", "0004"]
    assert out["tasks"][2]["depends_on"] == ["0002", "0003"]
    assert out["tasks"][1]["branch"] == "feature/0003-api-skeleton" and out["tasks"][0]["branch"] is None
    m = json.loads(proj.read("tasks/tasks_map.json"))
    assert m["0001_mvp"]["status"] == "planned" and m["0001_mvp"]["source"] == "materials"
    assert m["0003_api_skeleton"]["parent"] == "0001" and m["0003_api_skeleton"]["depends_on"] == ["0002"]
    memo = proj.read("tasks/0003_api_skeleton/memo.md")
    assert "## Goal\nHealth endpoint and tooling.\n\n## Acceptance" in memo  # goal only, not the description
    assert "## Goal\nAPI contract\n" in proj.read("tasks/0002_contract/memo.md")  # no goal: the description
    assert "## Acceptance criteria\n- GET /api/v1/health -> ok\n- uv run pytest green" in memo
    assert "- docs/project-map.md" in memo and "<!-- testable" not in memo
    assert "<!-- testable" in proj.read("tasks/0004_web/memo.md")
    assert json.loads(proj.read("tasks/0001_mvp/plan.json"))["created"]["tasks"][0]["id"] == "0002"
    assert json.loads(proj.tasks("next", "--parent", "1").stdout)["next"]["id"] == "0002"


@pytest.mark.parametrize("change, error", [
    ({"tasks": [{"ref": 1, "slug": "a", "depends_on": [2]}, {"ref": 2, "slug": "b"}]}, "must be an earlier task"),
    ({"tasks": [{"ref": 1, "slug": "a"}, {"ref": 1, "slug": "b"}]}, "duplicate ref 1"),
    ({"tasks": [{"ref": 1, "slug": "a", "repo": ["x"]}]}, "unknown keys ['repo']"),
    ({"tasks": [{"slug": "a"}]}, "'ref' (a local number) and 'slug' are required"),
    ({"tasks": [{"ref": 1, "slug": "a", "depends_on": ["0042"]}]}, "task 0042 not found"),
    ({"source": "jira"}, "source must be one of"),
    ({"tasks": []}, "has no 'tasks'"),
    ({"tasks": [{"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b"}, {"ref": 3, "slug": "!!!"}]},
     "cannot derive a slug from '!!!'"),
    ({"parent": {"slug": "..."}}, "cannot derive a slug from '...'"),
    ({"tasks": [{"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b", "depends_on": 1}]}, "'depends_on' must be a list"),
    ({"tasks": [{"ref": "1", "slug": "a"}]}, "'ref' must be an integer"),
    ({"tasks": [{"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b", "type": "bogus"}]}, "unknown type 'bogus'"),
    ({"parent": {"slug": "p", "type": "bogus"}}, "unknown type 'bogus'"),
])
def test_new_batch_validates_before_creating(proj, change, error):
    out = proj.tasks("new-batch", plan_file(proj, {**PLAN, **change}), check=False)
    assert out.returncode == 1 and error in out.stderr
    assert not list((proj.root / "tasks").glob("0*"))


@pytest.mark.parametrize("dep", ["1", "0001x", 1.0, True])
def test_new_batch_rejects_ambiguous_string_ref(proj, dep):
    new(proj, "existing")
    out = proj.tasks("new-batch", plan_file(proj, {"tasks": [{"ref": 1, "slug": "a", "depends_on": [dep]}]}),
                     check=False)
    assert out.returncode == 1 and 'use 1 for a batch ref or "0001" for an existing task' in out.stderr
    assert [p.name for p in (proj.root / "tasks").glob("0*")] == ["0001_existing"]


def test_model_per_task_new_update_show_batch(proj):
    """Y13 (task #0109): optional `model` (an Agent model alias), absent unless set."""
    assert "model" not in new(proj, "plain")
    assert new(proj, "hard", "--model", "opus")["model"] == "opus"
    assert json.loads(proj.tasks("show", "2").stdout)["model"] == "opus"
    assert json.loads(proj.tasks("update", "1", "--model", "haiku").stdout)["model"] == "haiku"
    assert "model" not in json.loads(proj.tasks("update", "1", "--model", "").stdout)
    assert "model" not in json.loads(proj.read("tasks/0001_plain/task.json"))
    out = json.loads(proj.tasks("new-batch", plan_file(proj, {"tasks": [
        {"ref": 1, "slug": "mech", "model": "sonnet"}, {"ref": 2, "slug": "dflt"}]})).stdout)
    assert json.loads(proj.tasks("show", out["tasks"][0]["id"]).stdout)["model"] == "sonnet"
    assert "model" not in json.loads(proj.tasks("show", out["tasks"][1]["id"]).stdout)


@pytest.mark.parametrize("args", [("new", "--slug", "x", "--model", "gpt"), ("update", "1", "--model", "Opus")])
def test_model_must_be_an_agent_alias(proj, args):
    new(proj, "base")
    out = proj.tasks(*args, check=False)
    assert out.returncode == 1 and "model must be one of ('sonnet', 'opus', 'haiku')" in out.stderr
    assert [p.name for p in (proj.root / "tasks").glob("0*")] == ["0001_base"]
    assert "model" not in json.loads(proj.read("tasks/0001_base/task.json"))


def test_new_batch_validates_model(proj):
    out = proj.tasks("new-batch", plan_file(proj, {"tasks": [{"ref": 1, "slug": "a"},
                                                              {"ref": 2, "slug": "b", "model": "fable"}]}), check=False)
    assert out.returncode == 1 and "tasks[1]: model must be one of" in out.stderr
    assert not list((proj.root / "tasks").glob("0*"))


def test_new_rejects_unknown_type(project):
    project.config(components=["core", "tasks"], conventions={"task_types": ["feature", "refactor"]})
    project.angon("render")
    out = project.tasks("new", "--slug", "x", "--type", "bugfix", check=False)
    assert out.returncode == 1 and "unknown type 'bugfix'" in out.stderr
    assert not list((project.root / "tasks").glob("0*"))
    assert new(project, "y", "--type", "refactor")["type"] == "refactor"
    assert new(project, "m", "--type", "milestone")["type"] == "milestone"


def test_new_default_status_by_type(proj):
    """Task #0297: a roadmap or milestone created without --status is planned; other types stay in_progress."""
    for slug, typ in (("road", "roadmap"), ("m1", "milestone")):
        task = new(proj, slug, "--type", typ)
        assert task["status"] == "planned" and not task.get("branch")
    assert new(proj, "fix", "--type", "bugfix", "--repos", "api")["status"] == "in_progress"
    assert new(proj, "m2", "--type", "milestone", "--status", "idea")["status"] == "idea"
    assert new(proj, "feat", "--type", "feature", "--repos", "api", "--status", "planned")["status"] == "planned"


def test_parallel_update_touch_keeps_every_entry(proj):
    new(proj, "x")
    procs = [subprocess.Popen([sys.executable, str(proj.root / ".claude/angon/bin/tasks.py"), "update", "1",
                               "--touch", f"f{i}.py"], stdout=subprocess.DEVNULL) for i in range(20)]
    assert all(p.wait() == 0 for p in procs)
    assert sorted(json.loads(proj.read("tasks/0001_x/task.json"))["touched"]) == sorted(f"f{i}.py" for i in range(20))


def test_new_batch_into_existing_parent(proj):
    new(proj, "feature", "--status", "planned")
    out = json.loads(proj.tasks("new-batch", plan_file(proj, {"parent_id": "1", "tasks": [
        {"ref": 1, "slug": "x", "depends_on": ["0001"]}]})).stdout)
    assert out == {"parent": "0001", "tasks": [{"ref": 1, "id": "0002", "task_dir": "tasks/0002_x", "title": "x",
                                                "branch": None, "depends_on": ["0001"]}],
                   "plan_file": "tasks/0001_feature/plan.json"}
    saved = json.loads((proj.root / out["plan_file"]).read_text())
    assert saved["parent_id"] == "1" and saved["created"]["tasks"][0]["id"] == "0002"
    again = json.loads(proj.tasks("new-batch", plan_file(proj, {"parent_id": "0001", "tasks": [
        {"ref": 1, "slug": "y"}]})).stdout)
    assert again["plan_file"] == "tasks/0001_feature/plan_2.json"  # an earlier plan is never overwritten
    assert json.loads((proj.root / "tasks/0001_feature/plan.json").read_text()) == saved


# ---------------------------------------------------------------- angon-get-fresh-main.sh

def fresh_project(project, tmp_path):
    from conftest import TWO_REPOS, git_repo, run
    git = lambda repo, *a: run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a])
    origin = git_repo(tmp_path / "origin-api", {"a.txt": "1\n"})
    run(["git", "clone", "-q", str(origin), str(project.root / "svc-api")])
    git_repo(project.root / "svc-web")  # empty, no remote
    project.config(components=["core", "tasks", "permissions"], repos=TWO_REPOS)
    project.angon("render")
    return origin, git


def fresh(project, *args):
    from conftest import run
    return run([str(project.root / "angon-get-fresh-main.sh"), *args], cwd=project.root, check=False)


def test_fresh_main_updates_and_reports(project, tmp_path):
    origin, git = fresh_project(project, tmp_path)
    api = project.root / "svc-api"
    assert os.access(project.root / "angon-get-fresh-main.sh", os.X_OK)
    git(api, "checkout", "-qb", "feature/0001-x")
    (origin / "b.txt").write_text("2\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "upstream change")
    out = fresh(project)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "svc-api" in out.stdout and "updated " in out.stdout and "(was on feature/0001-x)" in out.stdout
    assert "svc-web" in out.stdout and "empty repo" in out.stdout
    assert git(api, "branch", "--show-current").stdout.strip() == "main" and (api / "b.txt").exists()
    again = fresh(project, "api")
    assert "up to date" in again.stdout and "svc-web" not in again.stdout
    assert "unknown repo(s) nope" in fresh(project, "nope").stderr
    allow = json.loads(project.read(".claude/settings.json"))["permissions"]["allow"]
    assert "Bash(./angon-get-fresh-main.sh *)" in allow


def test_fresh_main_touches_nothing_when_a_repo_is_dirty(project, tmp_path):
    origin, git = fresh_project(project, tmp_path)
    api = project.root / "svc-api"
    git(api, "checkout", "-qb", "feature/x")
    (api / "a.txt").write_text("local edit\n")
    out = fresh(project)
    assert out.returncode == 1 and "nothing was changed" in out.stdout and "M a.txt" in out.stdout
    assert git(api, "branch", "--show-current").stdout.strip() == "feature/x"
    assert (api / "a.txt").read_text() == "local edit\n"


def test_fresh_main_reports_diverged_base(project, tmp_path):
    origin, git = fresh_project(project, tmp_path)
    api = project.root / "svc-api"
    (api / "local.txt").write_text("x\n")
    git(api, "add", "-A")
    git(api, "commit", "-qm", "local commit on main")
    (origin / "up.txt").write_text("y\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "upstream")
    out = fresh(project, "api")
    assert out.returncode == 1 and "not fast-forwardable" in out.stdout


# ---------------------------------------------------------------- roadmap -> milestones -> tasks

ROADMAP = {"source": "materials",
           "parent": {"slug": "gt-roadmap", "type": "roadmap", "title": "golden-thoughts roadmap"},
           "tasks": [{"ref": 1, "slug": "m1-skeleton", "type": "milestone", "title": "M1 skeleton",
                      "acceptance": ["compose up serves /api/v1/health"]},
                     {"ref": 2, "slug": "m2-mvp", "type": "milestone", "depends_on": [1]},
                     {"ref": 3, "slug": "m3-polish", "type": "milestone", "depends_on": [2]}]}


def test_roadmap_milestones_and_inherited_dependencies(proj):
    out = json.loads(proj.tasks("new-batch", plan_file(proj, ROADMAP)).stdout)
    assert out["parent"] == "0001" and [t["branch"] for t in out["tasks"]] == [None, None, None]
    nxt = lambda *a: json.loads(proj.tasks("next", *a).stdout)
    first = nxt()
    assert first["next"] is None and first["needs_planning"] == [{"id": "0002", "title": "M1 skeleton"}]
    # decompose M1 and (early) M2
    proj.tasks("new-batch", plan_file(proj, {"parent_id": "2", "tasks": [
        {"ref": 1, "slug": "contract", "type": "feature"},
        {"ref": 2, "slug": "api", "type": "feature", "repos": ["api"], "depends_on": [1]}]}))   # 0005, 0006
    proj.tasks("new-batch", plan_file(proj, {"parent_id": "3", "tasks": [
        {"ref": 1, "slug": "create", "type": "feature", "repos": ["api"]}]}))                   # 0007
    out = nxt()
    assert out["next"]["id"] == "0005" and out["needs_planning"] == []
    assert out["ready"] == [{"id": "0005", "title": "contract", "type": "feature", "repos": [],
                             "why": "no dependencies; no repo (coordinator work); unblocks 3"}]  # 0006; 0007 through M2 -> M1 (task #0250); empty M3 0004 (task #0293)
    assert out["parallel"] == ["0005"]
    # 0007 inherits M2's dependency on M1; milestones 0003 and 0004 wait too (task #0249)
    assert out["waiting"] == {"0003": ["0002"], "0004": ["0003"], "0006": ["0005"], "0007": ["0002"]}
    assert nxt("--parent", "1")["next"]["id"] == "0005"  # scope = any descendant of the roadmap
    for t in ("5", "6", "2"):
        proj.tasks("close", t)
    out = nxt()
    assert out["next"]["id"] == "0007" and out["needs_planning"] == []
    proj.tasks("close", "7")
    proj.tasks("close", "3")
    assert nxt()["needs_planning"] == [{"id": "0004", "title": "m3 polish"}]


DAG_ROADMAP = {"parent": {"slug": "dag-roadmap", "type": "roadmap"},
               "tasks": [{"ref": 1, "slug": "m0", "type": "milestone", "title": "M0"},
                         {"ref": 2, "slug": "m1", "type": "milestone", "title": "M1"},
                         {"ref": 3, "slug": "m2", "type": "milestone", "title": "M2", "depends_on": [1, 2]},
                         {"ref": 4, "slug": "m3", "type": "milestone", "title": "M3", "status": "idea"}]}


def test_roadmap_milestones_as_a_dag(proj):
    """W12 (task #0243): parallel roots are planned together, a join waits for all its deps, an idea milestone is
    never needs_planning."""
    out = json.loads(proj.tasks("new-batch", plan_file(proj, DAG_ROADMAP)).stdout)
    assert [t["depends_on"] for t in out["tasks"]] == [[], [], ["0002", "0003"], []]
    nxt = lambda: json.loads(proj.tasks("next").stdout)
    first = nxt()
    assert first["needs_planning"] == [{"id": "0002", "title": "M0"}, {"id": "0003", "title": "M1"}]
    assert first["ideas"] == [{"id": "0005", "title": "M3"}]
    proj.tasks("new-batch", plan_file(proj, {"parent_id": "2", "tasks": [{"ref": 1, "slug": "a", "type": "feature"}]}))
    proj.tasks("new-batch", plan_file(proj, {"parent_id": "3", "tasks": [{"ref": 1, "slug": "b", "type": "feature"}]}))
    for t in ("6", "2"):
        proj.tasks("close", t)
    assert nxt()["needs_planning"] == []  # M2 still waits on M1
    for t in ("7", "3"):
        proj.tasks("close", t)
    assert nxt()["needs_planning"] == [{"id": "0004", "title": "M2"}]


def test_new_batch_status_idea(proj):
    """Task #0243: optional status planned | idea per batch task; an idea needs a parent in the batch."""
    out = json.loads(proj.tasks("new-batch", plan_file(proj, DAG_ROADMAP)).stdout)
    statuses = {t["id"]: json.loads(proj.tasks("show", t["id"]).stdout)["status"] for t in out["tasks"]}
    assert statuses == {"0002": "planned", "0003": "planned", "0004": "planned", "0005": "idea"}
    out = json.loads(proj.tasks("new-batch", plan_file(proj, {"parent_id": "2", "tasks": [
        {"ref": 1, "slug": "later", "type": "feature", "status": "idea"}]})).stdout)
    meta = json.loads(proj.tasks("show", out["tasks"][0]["id"]).stdout)
    assert meta["status"] == "idea" and meta["parent"] == "0002"
    before = sorted(p.name for p in (proj.root / "tasks").glob("0*"))
    bad = proj.tasks("new-batch", plan_file(proj, {"tasks": [{"ref": 1, "slug": "x", "status": "done"}]}), check=False)
    assert bad.returncode == 1 and "status must be planned or idea" in bad.stderr
    orphan = {"tasks": [{"ref": 1, "slug": "ok"}, {"ref": 2, "slug": "y", "type": "feature", "status": "idea"}]}
    bad = proj.tasks("new-batch", plan_file(proj, orphan), check=False)
    assert bad.returncode == 1 and "an idea needs a parent in a batch" in bad.stderr
    assert sorted(p.name for p in (proj.root / "tasks").glob("0*")) == before


def test_planning_types_have_no_repos(proj):
    assert "plan container" in proj.tasks("new", "--slug", "m", "--type", "milestone", "--repos", "api",
                                          check=False).stderr
    bad = {"parent": {"slug": "r", "type": "roadmap"}, "tasks": [{"ref": 1, "slug": "m", "type": "milestone",
                                                                  "repos": ["api"]}]}
    assert "plan container" in proj.tasks("new-batch", plan_file(proj, bad), check=False).stderr


def test_session_status_lists_milestones_to_plan(project):
    project.config(components=["core", "tasks", "session-status"])
    project.angon("render")
    project.tasks("new-batch", plan_file(project, ROADMAP))
    out = project.hook("session_status.py", {}).stdout
    assert "Milestones ready to plan: 0002 M1 skeleton — /angon-plan-tasks --milestone <id>" in out
    assert "Queue: 0 ready, 2 waiting on dependencies" in out  # milestones 0003 and 0004 (task #0249)
    m1 = next(p for p in (project.root / "tasks").iterdir() if p.name.startswith("0002_"))
    (m1 / "handoff_2026-10-08_1200.md").write_text("planning half done")
    out = project.hook("session_status.py", {}).stdout
    assert f"0002 M1 skeleton (handoff tasks/{m1.name}/handoff_2026-10-08_1200.md)" in out


def test_parallel_set_uses_disjoint_repos(proj):
    for slug, repos in (("a", "api"), ("b", "api,web"), ("c", "web"), ("d", ""), ("e", ""), ("f", "infra")):
        proj.tasks("new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", repos)
    proj.tasks("update", "6", "--depends-on", "1")
    out = json.loads(proj.tasks("next").stdout)
    assert [t["id"] for t in out["ready"]] == ["0001", "0002", "0003", "0004", "0005"]
    assert out["parallel"] == ["0001", "0003", "0004"]  # 0002 shares api, 0005 shares the coordinator slot
    assert out["waiting"] == {"0006": ["0001"]}
    proj.tasks("close", "1")
    ready = {t["id"]: t["why"] for t in json.loads(proj.tasks("next").stdout)["ready"]}
    assert ready["0006"] == "dependencies done (0001); repos infra"


def test_closing_the_last_child_reports_the_parent_and_queue(proj):
    proj.tasks("new-batch", plan_file(proj, ROADMAP))
    proj.tasks("new-batch", plan_file(proj, {"parent_id": "2", "tasks": [
        {"ref": 1, "slug": "one", "type": "feature"}, {"ref": 2, "slug": "two", "type": "feature"}]}))
    first = json.loads(proj.tasks("close", "5").stdout)["after_close"]
    assert first["parent_complete"] is None and [t["id"] for t in first["ready"]] == ["0006"]
    last = json.loads(proj.tasks("update", "6", "--status", "abandoned").stdout)["after_close"]
    assert last["parent_complete"] == {"id": "0002", "title": "M1 skeleton", "type": "milestone"}
    closed = json.loads(proj.tasks("close", "2").stdout)["after_close"]
    assert closed["parent_complete"] is None and closed["needs_planning"] == [{"id": "0003", "title": "m2 mvp"}]
    assert "after_close" not in json.loads(proj.tasks("update", "3", "--title", "M2").stdout)


@pytest.fixture
def cfg_proj(project):
    project.config(components=["core", "tasks"], repos=[
        {"name": "svc-api", "alias": "api", "path": "svc-api"},
        {"name": "svc-docs", "alias": "docs", "path": "svc-docs", "workflow": "trunk", "test_command": None}],
        layout={"status_page": "docs/project/status.md"})
    project.angon("render")
    return project


def test_repos_are_validated_and_stored_as_names(cfg_proj):
    out = json.loads(cfg_proj.tasks("new", "--slug", "x", "--type", "feature", "--repos", "api,svc-api").stdout)
    assert out["repos"] == ["svc-api"] and out["branch"] == "feature/0001-x"
    err = cfg_proj.tasks("new", "--slug", "y", "--repos", "nope", check=False)
    assert err.returncode == 1 and "unknown repo(s) ['nope']" in err.stderr
    assert not list((cfg_proj.root / "tasks").glob("0002_*"))
    bad = {"tasks": [{"ref": 1, "slug": "z", "repos": ["nope"]}]}
    assert "unknown repo" in cfg_proj.tasks("new-batch", plan_file(cfg_proj, bad), check=False).stderr


def test_update_repos_replaces_list_derives_branch_and_memo_header(cfg_proj):
    out = json.loads(cfg_proj.tasks("new", "--slug", "docs-only", "--type", "analysis", "--repos", "docs").stdout)
    assert out["branch"] is None  # trunk repo: no task branch
    out = json.loads(cfg_proj.tasks("update", "1", "--repos", "api,docs").stdout)
    assert out["repos"] == ["svc-api", "svc-docs"] and out["branch"] == "analysis/0001-docs-only"
    memo = cfg_proj.read("tasks/0001_docs_only/memo.md")
    assert "**Repos:** svc-api, svc-docs | **Branch:** analysis/0001-docs-only | **Started:** 20" in memo
    cfg_proj.tasks("update", "1", "--branch", "analysis/custom")
    assert json.loads(cfg_proj.tasks("update", "1", "--repos", "api").stdout)["branch"] == "analysis/custom"
    out = json.loads(cfg_proj.tasks("update", "1", "--repos", "").stdout)
    assert out["repos"] == [] and out["branch"] is None
    assert "**Repos:** - | **Branch:**  | **Started:**" in cfg_proj.read("tasks/0001_docs_only/memo.md")


def test_update_type_and_repos_promote_an_idea(cfg_proj):
    cfg_proj.tasks("new", "--slug", "some_idea", "--status", "idea")  # 0002 (0001 is the Backlog)
    out = json.loads(cfg_proj.tasks("update", "2", "--status", "planned", "--repos", "api", "--type", "bugfix").stdout)
    assert out["type"] == "bugfix" and out["repos"] == ["svc-api"] and out["branch"] == "bugfix/0002-some-idea"
    memo = cfg_proj.read("tasks/0002_some_idea/memo.md")
    assert "**Type:** bugfix | **Repos:** svc-api | **Branch:** bugfix/0002-some-idea |" in memo
    out = json.loads(cfg_proj.tasks("update", "2", "--type", "feature").stdout)  # a derived branch follows the type
    assert out["branch"] == "feature/0002-some-idea"
    cfg_proj.tasks("update", "2", "--branch", "fix/custom")
    assert json.loads(cfg_proj.tasks("update", "2", "--type", "bugfix").stdout)["branch"] == "fix/custom"


@pytest.mark.parametrize("args, error", [
    (("--type", "chore"), "unknown type 'chore'"),
    (("--repos", "nope"), "unknown repo(s) ['nope']"),
    (("--type", "milestone"), "plan container"),
])
def test_update_type_and_repos_are_validated(cfg_proj, args, error):
    cfg_proj.tasks("new", "--slug", "x", "--status", "idea", "--repos", "api")  # 0002 (0001 is the Backlog)
    err = cfg_proj.tasks("update", "2", *args, check=False)
    assert err.returncode == 1 and error in err.stderr
    meta = json.loads(cfg_proj.read("tasks/0002_x/task.json"))
    assert meta["type"] is None and meta["repos"] == ["svc-api"]


def test_update_type_is_refused_once_work_started(cfg_proj):
    cfg_proj.tasks("new", "--slug", "x", "--type", "feature", "--repos", "api")
    err = cfg_proj.tasks("update", "1", "--type", "bugfix", check=False)
    assert err.returncode == 1 and "in_progress" in err.stderr
    assert json.loads(cfg_proj.tasks("update", "1", "--type", "feature").stdout)["type"] == "feature"  # unchanged: ok


def test_status_page(cfg_proj):
    cfg_proj.tasks("new-batch", plan_file(cfg_proj, ROADMAP))
    cfg_proj.tasks("new-batch", plan_file(cfg_proj, {"parent_id": "2", "tasks": [
        {"ref": 1, "slug": "api-work", "title": "API work", "type": "feature", "repos": ["api"]},
        {"ref": 2, "slug": "later", "type": "feature", "depends_on": [1]}]}))
    cfg_proj.tasks("new", "--slug", "loose", "--title", "Loose end", "--type", "bugfix")
    cfg_proj.tasks("close", "5")
    page = cfg_proj.read("docs/project/status.md")
    assert "do not edit by hand" in page and "✅ done 1 · 🔄 in progress 1 · ⬜ planned 1" in page
    assert "- ⬜ **0001** golden-thoughts roadmap — _roadmap_\n  - ⬜ **0002** M1 skeleton — _milestone_\n" in page
    assert "    - ✅ **0005** API work — _feature_ · api\n    - ⬜ **0006** later — _feature_ · after 0005\n" in page
    assert "## Other tasks\n- 🔄 **0007** Loose end — _bugfix_" in page
    mtime = (cfg_proj.root / "docs/project/status.md").stat().st_mtime_ns
    cfg_proj.tasks("build-map")
    assert (cfg_proj.root / "docs/project/status.md").stat().st_mtime_ns == mtime  # unchanged -> not rewritten


def test_default_status_page_location(proj):
    proj.tasks("new", "--slug", "x")
    assert "🔄 **0001** x" in proj.read("tasks/STATUS.md")


def test_cleanup_lists_candidates_and_deletes_nothing(cfg_proj):
    root = cfg_proj.root
    (root / "svc-api").mkdir()
    (root / "old_setup.sh").write_text("x")
    (root / "envs").mkdir()
    (root / "notes/scratch").mkdir(parents=True)
    (root / "notes/scratch/plan.json").write_text("{}")
    cfg_proj.tasks("new", "--slug", "done-one")
    cfg_proj.tasks("new", "--slug", "open-one")
    (root / "tasks/0001_done_one/tmp/dump.txt").write_text("x" * 4096)
    (root / "tasks/0001_done_one/logs/run.log").write_text("x" * (5 * 1024 * 1024 + 1))
    (root / "tasks/0002_open_one/logs/run.log").write_text("x" * (6 * 1024 * 1024))
    (root / "tasks/0002_open_one/tmp/dump.txt").write_text("x")
    cfg_proj.tasks("close", "1")
    out = cfg_proj.tasks("cleanup").stdout
    assert "old_setup.sh — not part of the project layout" in out
    assert "envs/ — not part of the project layout (old env model" in out
    assert "notes/scratch/plan.json" in out and "tasks/0001_done_one/tmp/ — tmp of a done task (4 KB)" in out
    assert "tasks/0001_done_one/logs/ — logs of a done task (5120 KB)" in out and "0002_open_one/logs" not in out
    listed = [line.split(" — ")[0].rstrip("/") for line in out.splitlines()]
    for kept in ("svc-api", "angon-get-fresh-main.sh", "CLAUDE.md", "tasks", "notes", "tasks/0002_open_one/tmp"):
        assert kept not in listed, kept
    assert (root / "old_setup.sh").exists() and (root / "tasks/0001_done_one/tmp/dump.txt").exists()
    (root / "tasks/0001_done_one/logs/KEEP").write_text("screenshots cited in the memo\n")
    assert "0001_done_one/logs" not in cfg_proj.tasks("cleanup").stdout  # kept on purpose: not repeated


def test_cleanup_project_owned_files_and_backups_by_age(cfg_proj):
    root = cfg_proj.root
    manifest = root / ".claude/angon/manifest.json"
    old_backup = root / "notes/angon_backup/20261001_120000"
    old_backup.mkdir(parents=True)
    t = manifest.stat().st_mtime
    os.utime(old_backup, (t - 100, t - 100))
    script = root / "setup_demo.sh"
    script.write_text("#!/bin/sh\n")
    os.utime(script, (t - 50, t - 50))  # project-owned: never a candidate, however old
    out = cfg_proj.tasks("cleanup").stdout
    assert "setup_demo.sh" not in out
    assert "notes/angon_backup/20261001_120000/ — backup from before the last render" in out
    new_backup = root / "notes/angon_backup/fresh"
    new_backup.mkdir()
    os.utime(new_backup, (t + 100, t + 100))
    assert "fresh" not in cfg_proj.tasks("cleanup").stdout


def test_cleanup_keep_list_and_applied_draft(project):
    project.config(components=["core", "tasks"], layout={"keep_in_project_dir": ["count_loc.py"]})
    project.angon("render")
    (project.root / "count_loc.py").write_text("x")
    (project.root / "stray.txt").write_text("x")
    draft = project.root / "notes/angon.config.draft.json"
    draft.write_text("{}")
    out = project.tasks("cleanup").stdout
    assert "count_loc.py" not in out and "stray.txt — not part of the project layout" in out
    assert "angon.config.draft.json" not in out  # differs from the config: not applied yet
    draft.write_bytes((project.root / ".claude/angon.config.json").read_bytes())
    assert "notes/angon.config.draft.json — already applied" in project.tasks("cleanup").stdout
    project.config(components=["core"], layout={"keep_in_project_dir": ["a/b"]})
    assert "keep_in_project_dir" in project.angon("render", check=False).stderr


def test_insert_before_rewires_the_chain(cfg_proj):
    cfg_proj.tasks("new", "--slug", "m1", "--type", "milestone", "--status", "planned")
    cfg_proj.tasks("new", "--slug", "m2", "--type", "milestone", "--status", "planned", "--depends-on", "1")
    out = json.loads(cfg_proj.tasks("new", "--slug", "m1b", "--type", "milestone", "--status", "planned",
                                    "--insert-before", "2").stdout)
    assert out["depends_on"] == ["0001"] and out["inserted_before"]["depends_on_was"] == ["0001"]
    assert json.loads(cfg_proj.read("tasks/0002_m2/task.json"))["depends_on"] == ["0003"]


def test_new_batch_rewrites_plan_local_refs(cfg_proj):
    plan = cfg_proj.root / "notes/plan.json"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text(json.dumps({"parent": {"slug": "feat"}, "tasks": [
        {"ref": 1, "slug": "contract", "goal": "Agree the contract."},
        {"ref": 2, "slug": "impl", "depends_on": [1], "description": "after #1",
         "goal": "Implement what #1 agreed; see also #0001 and issue #99."}]}))
    cfg_proj.tasks("new-batch", str(plan))
    memo = cfg_proj.read("tasks/0003_impl/memo.md")
    assert "Implement what #0002 agreed; see also #0001 and issue #99." in memo
    assert json.loads(cfg_proj.read("tasks/0003_impl/task.json"))["description"] == "after #0002"


def test_idea_is_listed_but_never_next_until_planned(proj):
    proj.tasks("new", "--slug", "maybe", "--title", "Maybe later", "--type", "feature", "--status", "idea")  # 0002
    out = json.loads(proj.tasks("next").stdout)
    assert out["next"] is None and out["ideas"] == [{"id": "0002", "title": "Maybe later"}]
    proj.tasks("build-map")
    assert "💡 **0002** Maybe later" in proj.read("tasks/STATUS.md")
    proj.tasks("update", "2", "--status", "planned")
    out = json.loads(proj.tasks("next").stdout)
    assert out["next"]["id"] == "0002" and out["ideas"] == []


# ---------------------------------------------------------------- Backlog parent for ideas (task 0242)

def meta_of(proj, dirname):
    return json.loads(proj.read(f"tasks/{dirname}/task.json"))


def backlog_dirs(proj):
    return sorted(d.name for d in (proj.root / "tasks").iterdir() if d.name.endswith("_backlog"))


def test_idea_without_parent_goes_under_a_backlog_created_once(proj):
    first = new(proj, "maybe", "--status", "idea")
    assert first["id"] == "0002" and first["parent"] == "0001"
    backlog = meta_of(proj, "0001_backlog")
    assert (backlog["type"], backlog["status"], backlog["title"]) == ("backlog", "planned", "Backlog")
    assert backlog["repos"] == [] and backlog["branch"] is None and backlog["parent"] is None
    assert new(proj, "later", "--status", "idea")["parent"] == "0001"
    assert backlog_dirs(proj) == ["0001_backlog"]


def test_update_refuses_changing_the_backlog_type(proj):
    new(proj, "maybe", "--status", "idea")                                      # 0001 Backlog, 0002 idea
    err = proj.tasks("update", "1", "--type", "feature", check=False)
    assert err.returncode == 1 and "Backlog" in err.stderr
    assert meta_of(proj, "0001_backlog")["type"] == "backlog"


def test_explicit_parent_container_ideas_and_work_get_no_backlog(proj):
    new(proj, "m", "--type", "milestone", "--status", "planned")                # 0001
    assert new(proj, "x", "--status", "idea", "--parent", "1")["parent"] == "0001"
    assert new(proj, "later", "--type", "milestone", "--status", "idea")["parent"] is None
    assert new(proj, "road", "--type", "roadmap", "--status", "idea")["parent"] is None
    assert new(proj, "p", "--status", "planned")["parent"] is None
    assert new(proj, "w")["parent"] is None
    assert backlog_dirs(proj) == []


def test_backlog_is_type_only_the_code_creates(proj):
    err = proj.tasks("new", "--slug", "b", "--type", "backlog", check=False)
    assert err.returncode == 1 and "unknown type 'backlog'" in err.stderr


def test_backlog_stays_out_of_the_queue(proj):
    new(proj, "a", "--status", "idea")                                          # 0001 backlog, 0002
    new(proj, "b", "--status", "idea")                                          # 0003
    out = json.loads(proj.tasks("next").stdout)
    assert [i["id"] for i in out["ideas"]] == ["0002", "0003"]
    assert out["ready"] == [] and out["parallel"] == [] and out["held"] == {} and out["waiting"] == {}
    assert out["needs_planning"] == [] and out["replan"] == {}
    assert out["message"] == "backlog done, waiting for new tasks"


def test_promoted_idea_stays_under_the_backlog_which_never_starts_or_completes(cfg_proj):
    cfg_proj.tasks("new", "--slug", "idea", "--status", "idea")                 # 0001 backlog, 0002
    out = json.loads(cfg_proj.tasks("update", "2", "--status", "planned", "--type", "bugfix", "--repos", "api").stdout)
    assert out["parent"] == "0001"
    assert json.loads(cfg_proj.tasks("next").stdout)["next"]["id"] == "0002"
    out = json.loads(cfg_proj.tasks("update", "2", "--status", "in_progress").stdout)
    assert "containers_started" not in out and "containers_not_started" not in out
    assert meta_of(cfg_proj, "0001_backlog")["status"] == "planned"
    out = json.loads(cfg_proj.tasks("update", "2", "--status", "abandoned").stdout)
    assert out["after_close"]["parent_complete"] is None


def test_idea_moves_from_the_backlog_to_a_milestone_with_parent(proj):
    new(proj, "idea", "--status", "idea")                                       # 0001 backlog, 0002
    new(proj, "m", "--type", "milestone", "--status", "planned")                # 0003
    assert json.loads(proj.tasks("update", "2", "--parent", "3").stdout)["parent"] == "0003"
    assert meta_of(proj, "0001_backlog")["status"] == "planned"


@pytest.mark.parametrize("status", ["abandoned", "done"])
def test_a_finished_backlog_is_replaced_by_a_new_one(proj, status):
    new(proj, "idea", "--status", "idea")                                       # 0001 backlog, 0002
    if status == "done":
        proj.tasks("close", "1")
    else:
        proj.tasks("update", "1", "--status", status)
    assert new(proj, "next_idea", "--status", "idea")["parent"] == "0003"       # 0003 backlog, 0004
    assert backlog_dirs(proj) == ["0001_backlog", "0003_backlog"]


# ---------------------------------------------------------------- graph fixes (task 0025)

def test_next_reports_abandoned_and_missing_dependencies(proj):
    new(proj, "a", "--status", "planned")                                    # 0001
    new(proj, "b", "--status", "planned", "--depends-on", "1")               # 0002
    new(proj, "c", "--status", "planned")                                    # 0003
    new(proj, "d", "--depends-on", "1")                                      # 0004, in progress
    meta_c = proj.root / "tasks/0003_c/task.json"
    meta_c.write_text(json.dumps({**json.loads(meta_c.read_text()), "depends_on": ["0099"]}))  # a deleted task
    closed = json.loads(proj.tasks("update", "1", "--status", "abandoned").stdout)["after_close"]
    assert closed["replan"] == {"0002": ["0001"], "0003": ["0099"], "0004": ["0001"]}
    out = json.loads(proj.tasks("next").stdout)
    assert out["next"] is None and out["waiting"] == {}
    assert out["replan"] == {"0002": ["0001"], "0003": ["0099"], "0004": ["0001"]}
    proj.tasks("update", "2", "--depends-on", "")
    out = json.loads(proj.tasks("next").stdout)
    assert out["next"]["id"] == "0002" and "0002" not in out["replan"]


def test_session_status_counts_tasks_that_need_replan(project):
    project.config(components=["core", "tasks", "session-status"])
    project.angon("render")
    new(project, "a", "--status", "planned")
    new(project, "b", "--status", "planned", "--depends-on", "1")
    project.tasks("update", "1", "--status", "abandoned")
    assert "Queue: 0 ready, 0 waiting on dependencies, 1 need replan" in project.hook("session_status.py", {}).stdout


def test_insert_before_keeps_other_edges_and_rejects_cycle(proj):
    for s in ("a", "b", "c"):
        new(proj, s, "--status", "planned")
    proj.tasks("update", "3", "--depends-on", "1,2")
    out = new(proj, "d", "--status", "planned", "--depends-on", "1", "--insert-before", "3")
    assert out["inserted_before"]["depends_on_now"] == ["0002", "0004"]
    assert json.loads(proj.read("tasks/0003_c/task.json"))["depends_on"] == ["0002", "0004"]
    # 0002 -> 0003 already; a new task depending on 0002's dependent cannot go before 0002
    proj.tasks("update", "2", "--depends-on", "")
    proj.tasks("update", "3", "--depends-on", "2")
    err = proj.tasks("new", "--slug", "x", "--status", "planned", "--depends-on", "3", "--insert-before", "2",
                     check=False)
    assert err.returncode == 1 and "cycle" in err.stderr
    assert not list((proj.root / "tasks").glob("0005_*"))
    assert json.loads(proj.read("tasks/0002_b/task.json"))["depends_on"] == []


def test_update_parent_rejects_parent_cycle(proj):
    new(proj, "a", "--status", "planned")
    new(proj, "b", "--status", "planned", "--parent", "1")
    new(proj, "c", "--status", "planned", "--parent", "2")
    for task, parent in (("1", "2"), ("1", "3")):
        err = proj.tasks("update", task, "--parent", parent, check=False)
        assert err.returncode == 1 and "parent cycle" in err.stderr
    assert json.loads(proj.read("tasks/0001_a/task.json"))["parent"] is None


def test_idea_child_does_not_block_parent_complete(proj):
    new(proj, "m1", "--type", "milestone", "--status", "planned")
    new(proj, "work", "--status", "planned", "--parent", "1")
    new(proj, "maybe", "--status", "idea", "--parent", "1")
    closed = json.loads(proj.tasks("close", "2").stdout)["after_close"]
    assert closed["parent_complete"] == {"id": "0001", "title": "m1", "type": "milestone"}


def test_starting_a_task_starts_its_planned_containers(proj):
    new(proj, "road", "--type", "roadmap", "--status", "planned")
    new(proj, "m1", "--type", "milestone", "--status", "planned", "--parent", "1")
    new(proj, "work", "--status", "planned", "--parent", "2")
    new(proj, "idea-parent", "--status", "idea")  # 0005 (0004 is the Backlog)
    out = json.loads(proj.tasks("update", "3", "--status", "in_progress").stdout)
    assert out["containers_started"] == ["0002", "0001"]
    status = lambda d: json.loads(proj.read(f"tasks/{d}/task.json"))["status"]
    assert status("0001_road") == status("0002_m1") == "in_progress"
    assert "containers_started" not in json.loads(proj.tasks("update", "3", "--status", "in_progress").stdout)
    out = new(proj, "adhoc", "--parent", "5")  # an idea parent is not started
    assert "containers_started" not in out and status("0005_idea_parent") == "idea"


def test_status_page_flags_orphans(proj):
    new(proj, "m1", "--type", "milestone", "--status", "planned")             # 0001
    new(proj, "orph", "--status", "planned", "--parent", "1")                 # 0002
    new(proj, "dep", "--status", "planned")                                   # 0003
    new(proj, "waits", "--status", "planned", "--depends-on", "3")            # 0004
    new(proj, "x", "--status", "planned")                                     # 0005
    new(proj, "y", "--status", "planned", "--parent", "5")                    # 0006
    import shutil
    for d in ("0001_m1", "0003_dep"):
        shutil.rmtree(proj.root / "tasks" / d)
    meta_x = proj.root / "tasks/0005_x/task.json"
    meta_x.write_text(json.dumps({**json.loads(meta_x.read_text()), "parent": "0006"}))  # hand-made cycle
    proj.tasks("build-map")
    page = proj.read("tasks/STATUS.md")
    assert "- ⬜ **0002** orph — _task_ · parent 0001 missing" in page
    assert "- ⬜ **0004** waits — _task_ · after 0003 (missing)" in page
    assert "## Broken links (parent cycle)\n- ⬜ **0005** x — _task_\n- ⬜ **0006** y — _task_\n" in page


def test_starting_a_task_reports_idea_and_blocked_containers(proj):
    new(proj, "road", "--type", "roadmap", "--status", "idea")                 # 0001
    new(proj, "m1", "--type", "milestone", "--status", "planned", "--parent", "1")  # 0002
    proj.tasks("update", "2", "--status", "blocked")
    new(proj, "work", "--status", "planned", "--parent", "2")                  # 0003
    out = json.loads(proj.tasks("update", "3", "--status", "in_progress").stdout)
    assert out["containers_not_started"] == {"0002": "blocked", "0001": "idea"}
    assert "containers_started" not in out
    status = lambda d: json.loads(proj.read(f"tasks/{d}/task.json"))["status"]
    assert status("0001_road") == "idea" and status("0002_m1") == "blocked"
    assert new(proj, "adhoc", "--parent", "1")["containers_not_started"] == {"0001": "idea"}
    new(proj, "plain", "--status", "planned")
    assert "containers_not_started" not in json.loads(proj.tasks("update", "5", "--status", "in_progress").stdout)


def test_pr_state_cli_is_informational_without_gh(cfg_proj, tmp_path):
    from conftest import git_repo, run
    git_repo(cfg_proj.root / "svc-api", {"a.txt": "a\n"})
    cfg_proj.tasks("new", "--slug", "x", "--type", "feature", "--repos", "api")
    only_git = tmp_path / "only_git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    proc = run([sys.executable, str(cfg_proj.root / ".claude/angon/bin/tasks.py"), "pr-state", "1"],
               env={"PATH": str(only_git)})
    assert proc.stdout.splitlines()[1:] == ["svc-api: main ≠ task branch feature/0001-x, clean, no upstream",
                                            "  PR: gh not available"]
    assert proc.stdout.startswith("pr-state 0001 at ")
    assert cfg_proj.tasks("pr-state", "9", check=False).returncode == 1


def test_prchecks_default_limit_below_subagent_bash_timeout(tmp_path):
    import stat
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho '{\"url\":\"u\",\"statusCheckRollup\":[{\"name\":\"ci\",\"status\":\"IN_PROGRESS\"}]}'\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    prchecks = os.path.join(os.path.dirname(__file__), "..", "components/tasks/bin/prchecks")
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "PYTHONPATH": PYTHONPATH}
    proc = subprocess.run([sys.executable, prchecks, str(tmp_path), "1", "--timeout", "1", "--interval", "1"],
                          capture_output=True, text=True, env=env)
    assert proc.returncode == 2 and "still pending, run again" in proc.stdout
    helptext = subprocess.run([sys.executable, prchecks, "-h"], capture_output=True, text=True, env=env).stdout
    assert "110" in helptext


def test_prchecks_stops_at_timeout_not_after_next_interval(tmp_path):
    import stat
    import time
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho '{\"url\":\"u\",\"statusCheckRollup\":[{\"name\":\"ci\",\"status\":\"IN_PROGRESS\"}]}'\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    prchecks = os.path.join(os.path.dirname(__file__), "..", "components/tasks/bin/prchecks")
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "PYTHONPATH": PYTHONPATH}
    start = time.monotonic()
    proc = subprocess.run([sys.executable, prchecks, str(tmp_path), "1", "--timeout", "3", "--interval", "2",
                           "--grace", "100"], capture_output=True, text=True, env=env)
    wall = time.monotonic() - start
    assert proc.returncode == 2, proc.stderr
    assert 3 <= wall < 3.8, wall  # polls at 0, 2, 3 s; never sleeps a whole interval past the limit


def test_update_touch_repeats_and_commas(proj):
    proj.tasks("new", "--slug", "x")
    proj.tasks("update", "1", "--touch", "a", "--touch", "b,c", "d", "--touch", "a,,e")
    assert json.loads(proj.tasks("show", "1").stdout)["touched"] == ["a", "b", "c", "d", "e"]


def test_cleanup_logs_below_5mb_not_listed(cfg_proj):
    root = cfg_proj.root
    cfg_proj.tasks("new", "--slug", "done-one")
    (root / "tasks/0001_done_one/logs/run.log").write_text("x" * (4 * 1024 * 1024))
    cfg_proj.tasks("close", "1")
    assert "logs" not in cfg_proj.tasks("cleanup").stdout


def test_cleanup_delete_removes_listed_candidates(cfg_proj):
    root = cfg_proj.root
    (root / "stray.txt").write_text("x")
    (root / "notes/scratch").mkdir(parents=True)
    (root / "notes/scratch/a.json").write_text("{}")
    (root / "notes/scratch/b.json").write_text("{}")
    cfg_proj.tasks("new", "--slug", "done-one")
    (root / "tasks/0001_done_one/tmp/dump.txt").write_text("x")
    (root / "tasks/0001_done_one/logs/run.log").write_text("x" * (5 * 1024 * 1024 + 1))
    cfg_proj.tasks("close", "1")
    out = cfg_proj.tasks("cleanup", "--delete", "stray.txt", "tasks/0001_done_one/tmp",
                         "tasks/0001_done_one/logs/", "notes/scratch/a.json").stdout
    assert out.count("removed") == 4
    assert not (root / "stray.txt").exists() and not (root / "tasks/0001_done_one/tmp").exists()
    assert not (root / "tasks/0001_done_one/logs").exists() and not (root / "notes/scratch/a.json").exists()
    assert (root / "notes/scratch/b.json").exists() and (root / "tasks/0001_done_one/task.json").exists()


def test_cleanup_delete_refuses_non_candidate_and_deletes_nothing(cfg_proj):
    root = cfg_proj.root
    (root / "stray.txt").write_text("x")
    r = cfg_proj.tasks("cleanup", "--delete", "stray.txt", "docs", "CLAUDE.md", check=False)
    assert r.returncode == 1 and "docs" in r.stderr and "CLAUDE.md" in r.stderr
    assert (root / "stray.txt").exists() and (root / "CLAUDE.md").exists()


def test_cleanup_delete_refuses_top_level_directories(cfg_proj):
    """S5 (task 0050): an unknown top-level directory (a fresh clone, pgdata/, envs/) is listed, never deleted."""
    root = cfg_proj.root
    (root / "newrepo").mkdir()
    (root / "newrepo/f.txt").write_text("work")
    (root / "envs").mkdir()
    (root / "envs/x").write_text("v")
    (root / "stray.txt").write_text("x")
    listing = cfg_proj.tasks("cleanup").stdout
    for d in ("newrepo/", "envs/"):
        assert any(line.startswith(d) and "decide by hand" in line for line in listing.splitlines()), listing
    r = cfg_proj.tasks("cleanup", "--delete", "newrepo/", "stray.txt", check=False)
    assert r.returncode == 1 and "newrepo" in r.stderr and "decide by hand" in r.stderr
    assert (root / "newrepo/f.txt").exists() and (root / "stray.txt").exists()
    assert cfg_proj.tasks("cleanup", "--delete", "envs", check=False).returncode == 1 and (root / "envs/x").exists()
    assert "removed stray.txt" in cfg_proj.tasks("cleanup", "--delete", "stray.txt").stdout


def test_contract_flags_new_update_show(project):
    project.config(components=["core", "tasks"], repos=[
        {"name": "svc-api", "alias": "api", "path": "svc-api"}, {"name": "svc-web", "alias": "web", "path": "svc-web"}],
        contracts={"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                             "consumers": [{"repo": "web", "copy": "items.json"}]}})
    project.angon("render")
    c = json.loads(project.tasks("new", "--slug", "c", "--repos", "api", "--status", "planned",
                                 "--contract", "items").stdout)
    assert c["contract"] == {"items": None}
    w = json.loads(project.tasks("new", "--slug", "w", "--repos", "web", "--contract-ref", "items=1").stdout)
    assert w["contract_ref"] == {"items": "0001"} and w["depends_on"] == ["0001"]
    u = json.loads(project.tasks("update", "2", "--contract-ref", "items=base").stdout)
    assert u["contract_ref"] == {"items": "base"} and u["depends_on"] == ["0001"]
    assert "contract_ref" not in json.loads(project.tasks("update", "2", "--contract-ref", "").stdout)
    assert json.loads(project.tasks("show", "1").stdout)["contract"] == {"items": None}
    err = project.tasks("update", "1", "--contract-ref", "items", check=False)
    assert err.returncode == 1 and "use <contract id>=<task id | base>" in err.stderr
    err = project.tasks("update", "1", "--contract-ref", "items=base", check=False)
    assert err.returncode == 1 and "both contract.items and contract_ref.items" in err.stderr


def test_new_materials_moves_the_folder_and_records_it(cfg_proj):
    """Task #0158: a folder the user filled by hand is moved into the task's materials/ and named in the memo."""
    src = cfg_proj.root / "inbox" / "bug-report"
    (src / "shots").mkdir(parents=True)
    (src / "description.md").write_text("it breaks")
    (src / "shots" / "a.png").write_bytes(b"png")
    out = json.loads(cfg_proj.tasks("new", "--slug", "x", "--materials", str(src)).stdout)
    d = cfg_proj.root / out["task_dir"]
    assert not src.exists()
    assert (d / "materials/description.md").read_text() == "it breaks" and (d / "materials/shots/a.png").exists()
    assert f"- materials/ (moved from {src})" in (d / "memo.md").read_text().split("## Context", 1)[1]


@pytest.mark.parametrize("where", ["missing", "svc-api/notes", "tasks/stuff", ".", ".claude", "notes", "svc-api"])
def test_new_materials_refuses_and_creates_nothing(cfg_proj, where):
    """A missing folder, one inside a repo or tasks/, one holding project_dir or a top-level dir of project_dir
    (tooling, repo, notes, docs) is refused before anything exists."""
    (cfg_proj.root / "tasks").mkdir(exist_ok=True)
    if where != "missing":
        (cfg_proj.root / where).mkdir(parents=True, exist_ok=True)
    proc = cfg_proj.tasks("new", "--slug", "x", "--materials", str(cfg_proj.root / where), check=False)
    assert proc.returncode == 1 and "--materials" in proc.stderr
    assert not list((cfg_proj.root / "tasks").glob("0001_*"))
    if where != "missing":
        assert (cfg_proj.root / where).is_dir()


def test_new_materials_takes_a_subfolder_of_a_top_level_dir(cfg_proj):
    src = cfg_proj.root / "notes/inbox/x"
    src.mkdir(parents=True)
    (src / "a.md").write_text("a")
    out = json.loads(cfg_proj.tasks("new", "--slug", "x", "--materials", str(src)).stdout)
    assert (cfg_proj.root / out["task_dir"] / "materials/a.md").exists() and not src.exists()


NO_TASKS_YET = ("no tasks yet: plan the project with /angon-plan-tasks --roadmap <description>, or start one piece of "
                "work with /angon-new-task")


@pytest.mark.parametrize("status", ["in_progress", "blocked"])
def test_next_is_not_done_while_work_is_in_progress_or_blocked(proj, status):
    new(proj, "w", "--status", "in_progress")
    if status == "blocked":
        proj.tasks("update", "1", "--status", "blocked")
    assert "message" not in json.loads(proj.tasks("next").stdout)


def test_next_on_an_empty_queue_says_backlog_done(proj):
    """Task #0158: nothing ready, waiting or to plan → a message; ideas are not queue. Task #0187: no task at all →
    "no tasks yet", pointing to the planning skills."""
    nxt = lambda: json.loads(proj.tasks("next").stdout)
    assert nxt()["message"] == NO_TASKS_YET
    new(proj, "maybe", "--status", "idea")
    assert nxt()["message"] == "backlog done, waiting for new tasks"
    new(proj, "work", "--status", "planned")
    assert "message" not in nxt()


def test_parts_of_one_git_root_are_one_busy_unit(project):
    project.config(components=["core", "tasks"], repos=[
        {"name": "web", "path": "mono/web"}, {"name": "api", "path": "mono/api"}, {"name": "solo", "path": "solo"}])
    project.angon("render")
    from conftest import git_repo
    git_repo(project.root / "mono")
    for slug, repos in (("a", "web"), ("b", "api"), ("c", "solo")):
        project.tasks("new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", repos)
    out = json.loads(project.tasks("next").stdout)
    assert out["parallel"] == ["0001", "0003"] and out["held"] == {"0002": "shares git root mono with 0001"}
    project.tasks("update", "1", "--status", "in_progress")
    out = json.loads(project.tasks("next").stdout)
    assert out["parallel"] == ["0003"] and out["held"] == {"0002": "git root mono busy (0001 in progress)"}


def test_next_runs_two_tasks_on_a_worktree_repo(project):
    project.config(components=["core", "tasks"], repos=[{"name": "api", "path": "api", "worktrees": 2}])
    project.angon("render")
    for slug in "abc":
        project.tasks("new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", "api")
    out = json.loads(project.tasks("next").stdout)
    assert out["parallel"] == ["0001", "0002"]
    assert out["held"] == {"0003": "git root api full (2 worktrees: 0001 picked, 0002 picked)"}


MONO = [{"name": n, "path": f"mono/{n}"} for n in ("web", "api")]


def test_fresh_main_and_session_status_show_a_git_root_once(project):
    from conftest import git_repo
    git_repo(project.root / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    project.config(components=["core", "tasks", "session-status"], repos=MONO)
    project.angon("render")
    out = fresh(project).stdout
    assert out.count("mono (web, api)") == 1 and "no remote — checkout only" in out and "\nweb " not in out
    assert "\nweb " in fresh(project, "web").stdout  # one selected part: its own name
    status = project.hook("session_status.py", {}).stdout
    assert "  - mono (web, api): main, clean" in status and "MISSING" not in status
