"""The task id scheme (ADR 0024, task #0156): local NNNN ids, ticket ids `<ticket>`, child ids `<ticket>-N`."""
import json
import shutil

import pytest

from angon.tasks import current, mapfile, ops, roadmap, store
from angon.tasks.store import TaskError
from conftest import TOOLING


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({"repos": [
        {"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web"}]}))
    return tmp_path


def new(project, slug, **kw):
    return ops.new_task(project / "tasks", project, slug=slug, **{"type": "feature", "repos": ["api"], **kw})


def listing(project):
    root = project / "tasks"
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.name not in ("tasks_map.json", ".lock"))


@pytest.mark.parametrize("text, want", [
    ("7", "0007"), ("0007", "0007"), ("0007_slug", "0007"), ("3241", "3241"), ("3241-1", "3241-1"),
    ("3241-1_api_x", "3241-1"), ("03241", "3241"), ("12345", "12345"), (" 42 ", "0042"), ("10000_x", "10000")])
def test_task_id_of_forms(text, want):
    assert store.task_id_of(text) == want


@pytest.mark.parametrize("text", ["JB-3241", "3241-", "3241-0", "3241-1-1", "abc", "-1", ""])
def test_task_id_of_rejects(text):
    with pytest.raises(TaskError):
        store.task_id_of(text)


def test_id_key_orders_mixed_ids():
    ids = ["12345", "3241-10", "0042", "3241-2", "3241", "10000", "3241-1", "9999"]
    assert sorted(ids, key=store.id_key) == ["0042", "3241", "3241-1", "3241-2", "3241-10", "9999", "10000", "12345"]


def test_new_ticket_task(project):
    out = new(project, "x", ticket="3241")
    assert out["task_dir"] == "tasks/3241_x" and out["id"] == "3241"
    assert out["external_ref"] == "3241" and out["source"] == "tracker" and out["branch"] == "feature/3241-x"
    assert not (project / "tasks/.ids/3241").exists()
    assert ops.show_task(project / "tasks", project, "3241")["slug"] == "x"


def test_ticket_number_is_normalized(project):
    assert new(project, "x", ticket="03241")["external_ref"] == "3241"
    out = new(project, "small", ticket="42")
    assert out["id"] == "0042" and out["external_ref"] == "42" and out["task_dir"] == "tasks/0042_small"


def test_ticket_children_get_suffixes(project):
    new(project, "parent", ticket="3241")
    a = new(project, "api_x", parent="3241", status="planned")
    b = new(project, "web_y", parent="3241", repos=["web"], status="planned")
    assert (a["id"], b["id"]) == ("3241-1", "3241-2")
    assert a["task_dir"] == "tasks/3241-1_api_x" and a["branch"] == "feature/3241-1-api-x"
    assert a["external_ref"] == "3241" and a["parent"] == "3241"
    grandchild = new(project, "deeper", parent="3241-1", status="planned")
    assert grandchild["id"] == "3241-3" and grandchild["parent"] == "3241-1"
    root = project / "tasks"
    assert store.find_task(root, "3241").name == "3241_parent"
    assert store.find_task(root, "3241-1_whatever").name == "3241-1_api_x"
    assert ops.show_task(root, project, "3241-2")["title"] == "web y"


def test_child_of_local_task_gets_local_id(project):
    new(project, "parent")
    assert new(project, "child", parent="1", status="planned")["id"] == "0002"


def test_ticket_ids_do_not_move_local_numbering(project):
    new(project, "local")
    new(project, "ticket", ticket="3241")
    new(project, "child", parent="3241")
    assert new(project, "next_local")["id"] == "0002"


def test_local_numbering_skips_an_id_taken_by_a_ticket(project):
    new(project, "local")
    assert new(project, "ticket", ticket="2")["task_dir"] == "tasks/0002_ticket"
    assert new(project, "next_local")["id"] == "0003"


def test_local_ids_go_past_9999(project):
    root = project / "tasks"
    (root / ".ids").mkdir(parents=True)
    (root / ".ids/9999").mkdir()
    (root / "9999_last").mkdir()
    (root / "9999_last/task.json").write_text(json.dumps({"id": "9999", "slug": "last", "status": "planned",
                                                          "type": "feature", "repos": [], "depends_on": []}))
    out = new(project, "big", status="planned")
    assert out["id"] == "10000" and out["task_dir"] == "tasks/10000_big"
    new(project, "small", ticket="42", status="planned")
    metas = store.all_meta(root)
    assert list(metas) == ["0042", "9999", "10000"]
    assert list(json.loads((root / "tasks_map.json").read_text())) == ["0042_small", "9999_last", "10000_big"]
    assert [t["id"] for t in ops.next_report(root, project)["ready"]] == ["0042", "9999", "10000"]
    rm = roadmap.load(project)
    assert [t["id"] for t in roadmap.backlog_tasks(rm)] == ["0042", "9999", "10000"]


@pytest.mark.parametrize("setup, ticket", [
    (lambda p: new(p, "first", ticket="3241"), "3241"),
    (lambda p: new(p, "local"), "1"),
    (lambda p: new(p, "local"), "0001"),
    (lambda p: (p / "tasks/.ids/0005").mkdir(parents=True), "5"),
    (lambda p: (p / "tasks/0007_no_meta").mkdir(parents=True), "7"),
])
def test_duplicate_ticket_refused_nothing_created(project, setup, ticket):
    setup(project)
    before = listing(project)
    with pytest.raises(TaskError, match="already"):
        new(project, "dup", ticket=ticket)
    assert listing(project) == before


@pytest.mark.parametrize("ticket", ["JB-3241", "3241-1", "", "0"])
def test_ticket_must_be_a_number(project, ticket):
    with pytest.raises(TaskError, match="commit_format"):
        new(project, "x", ticket=ticket)
    assert not (project / "tasks").exists() or not [p for p in (project / "tasks").iterdir() if p.is_dir()
                                                     and p.name != ".ids"]


def test_child_external_ref_must_match_ticket(project):
    new(project, "parent", ticket="3241")
    with pytest.raises(TaskError, match="external_ref"):
        new(project, "child", parent="3241", external_ref="JB-1")
    assert new(project, "child", parent="3241", external_ref="3241")["id"] == "3241-1"


def test_update_refuses_external_ref_change_on_ticket_task(project):
    new(project, "parent", ticket="3241")
    new(project, "child", parent="3241")
    for tid in ("3241", "3241-1"):
        with pytest.raises(TaskError, match="ticket"):
            ops.update_task(project / "tasks", project, tid, external_ref="")
    local = new(project, "local", external_ref="PROJ-1")
    ops.update_task(project / "tasks", project, local["id"], external_ref="PROJ-2")


def test_new_batch_under_ticket_parent_id(project):
    new(project, "parent", ticket="3241", status="planned")
    out = ops.new_batch(project / "tasks", project, {"parent_id": "3241", "tasks": [
        {"ref": 1, "slug": "a", "type": "feature", "repos": ["api"]},
        {"ref": 2, "slug": "b", "type": "feature", "repos": ["web"], "depends_on": [1, "3241"]}]})
    assert [t["id"] for t in out["tasks"]] == ["3241-1", "3241-2"]
    assert out["tasks"][1]["depends_on"] == ["3241", "3241-1"]
    more = ops.new_batch(project / "tasks", project, {"parent_id": "3241", "tasks": [
        {"ref": 1, "slug": "c", "type": "feature", "repos": ["api"], "depends_on": ["3241-2"]}]})
    assert more["tasks"][0]["id"] == "3241-3"
    with pytest.raises(TaskError, match="depends_on"):
        ops.new_batch(project / "tasks", project, {"parent_id": "3241", "tasks": [
            {"ref": 1, "slug": "d", "depends_on": ["7"]}]})


def test_new_batch_child_external_ref_must_match_ticket_and_creates_nothing(project):
    new(project, "parent", ticket="3241", status="planned")
    before = listing(project)
    with pytest.raises(TaskError, match="external_ref"):
        ops.new_batch(project / "tasks", project, {"parent_id": "3241", "tasks": [
            {"ref": 1, "slug": "a", "type": "feature", "repos": ["api"]},
            {"ref": 2, "slug": "b", "type": "feature", "repos": ["api"], "external_ref": "JB-9"}]})
    assert listing(project) == before


def test_mixed_ids_in_map_status_next_and_hud(project):
    root = project / "tasks"
    new(project, "local", status="planned")
    new(project, "ticket", ticket="3241", status="planned", repos=["web"])
    for i in range(1, 11):
        new(project, f"c{i}", parent="3241", status="planned", repos=[])
    tmap = json.loads((root / "tasks_map.json").read_text())
    assert "3241_ticket" in tmap and "3241-10_c10" in tmap
    page = (project / "tasks/STATUS.md").read_text()
    lines = [ln.strip() for ln in page.splitlines() if "**" in ln]
    ids = [ln.split("**")[1] for ln in lines]
    assert ids == ["0001", "3241"] + [f"3241-{i}" for i in range(1, 11)]
    assert page.index("  - ") > page.index("**3241**")  # children nested under the ticket task
    assert ops.next_report(root, project)["next"]["id"] == "0001"
    ops.update_task(root, project, "3241-10", status="in_progress")
    ops.update_task(root, project, "3241-2", status="in_progress")
    assert [m["id"] for m, _ in current.in_progress(root)] == ["3241", "3241-2", "3241-10"]


def test_playground_copy_build_map_unchanged_with_ticket_tasks(tmp_path):
    """Existing NNNN tasks keep their ids and their map/status output when ticket tasks are added."""
    project = tmp_path / "p"
    shutil.copytree(TOOLING / "tests/golden/tasks_project", project)
    (project / ".claude").mkdir()
    (project / "angon.config.json").replace(project / ".claude/angon.config.json")
    root = project / "tasks"
    mapfile.build_map(root, project)
    old_map = json.loads((root / "tasks_map.json").read_text())
    old_lines = [ln for ln in (project / "tasks/STATUS.md").read_text().splitlines() if "**" in ln]
    ops.new_task(root, project, slug="ticket", ticket="3241", status="planned")
    ops.new_task(root, project, slug="child", parent="3241", status="planned")
    new_map = json.loads((root / "tasks_map.json").read_text())
    assert {k: new_map[k] for k in old_map} == old_map
    assert set(new_map) - set(old_map) == {"3241_ticket", "3241-1_child"}
    new_lines = [ln for ln in (project / "tasks/STATUS.md").read_text().splitlines() if "**" in ln]
    assert [ln for ln in new_lines if ln in old_lines] == old_lines
