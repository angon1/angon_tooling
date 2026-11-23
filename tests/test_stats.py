import json
import sys

import pytest

from conftest import Project, run

TASKS_PY = None  # the tasks.py of a rendered instance (it loads the library from the instance's lib/)


@pytest.fixture(scope="module", autouse=True)
def instance(tmp_path_factory):
    global TASKS_PY
    project = Project(tmp_path_factory.mktemp("instance"))
    project.config(components=["core", "tasks"])
    project.angon("render")
    TASKS_PY = project.root / ".claude" / "angon" / "bin" / "tasks.py"


def stats(root, *args):
    return run([sys.executable, str(TASKS_PY), "--project-dir", str(root), "stats", *args])


def mk(root, tid, slug, *, typ="feature", status="done", created="2026-11-01T09:00:00", closed="2026-11-01T10:00:00",
       tests=True, plan=False, decisions=None, memo_extra="", **meta):
    d = root / "tasks" / f"{tid}_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    m = {"id": tid, "slug": slug, "type": typ, "status": status, "created": created, "updated": closed,
         "parent": None, "depends_on": [], "touched": [], **meta}
    (d / "task.json").write_text(json.dumps(m))
    body = f"# {tid}\n\n## Tests\n<!-- hint -->\n{'- 3 passed' if tests else ''}\n\n## Other\nx\n{memo_extra}"
    (d / "memo.md").write_text(body)
    if plan:
        (d / "implementation_plan.md").write_text("plan")
    if decisions is not None:
        (d / "decisions.md").write_text(decisions)
    return d


@pytest.fixture
def root(tmp_path):
    r = tmp_path
    mk(r, "0001", "a", plan=True, decisions='User decided (2026-11-01): "ok, tak"\n')
    mk(r, "0002", "b", tests=False, decisions="Decided by: project owner, x\nAccepted proposal: \"ok\"\n")
    mk(r, "0003", "c", typ="analysis", decisions="nothing")
    mk(r, "0004", "ms", typ="milestone")
    mk(r, "0005", "open", status="in_progress")
    mk(r, "0006", "fix", typ="bugfix", created="2026-11-05T09:00:00", closed="2026-11-06T09:00:00",
       depends_on=["0001"])
    mk(r, "0007", "area", typ="bugfix", created="2026-11-03T09:00:00", closed="2026-11-03T12:00:00",
       touched=["src/mod/a.py"])
    (r / "tasks/0001_a/task.json").write_text(json.dumps(
        {**json.loads((r / "tasks/0001_a/task.json").read_text()), "touched": ["src/mod"]}))
    (r / "notes").mkdir()
    (r / "notes/angon_feedback.md").write_text(
        "# fb\n- 2026-11-01 [skill] a\n- 2026-11-02 [hook|rule] b\n- 2026-11-20 [other] late\nnoise line\n")
    return r


def js(root, *args):
    return json.loads(stats(root, "--json", "--as-of", "2026-11-10", *args).stdout)


def test_process_counts(root):
    p = js(root)["process"]
    assert p == {"closed": 5, "code": 4, "tests_in_memo": 3, "plan": 1, "decisions": 3, "user_decisions_quoted": 1}


def test_closed_excludes_containers_and_open(root):
    out = js(root)
    assert out["process"]["closed"] == 5  # 0001 0002 0003 0006 0007; milestone and in_progress excluded


def test_fix_within_14_days_link_and_area(root):
    f = js(root)["outcome"]["fix_within_14d"]
    assert f["of"] == 4
    assert {(x["fix"], x["after"]) for x in f["fixes"]} == {("0006", "0001"), ("0007", "0001")}
    assert f["count"] == 1  # distinct closed tasks that got a fix: only 0001


def test_fix_after_more_than_14_days_not_counted(root):
    mk(root, "0008", "late", typ="bugfix", created="2026-11-30T09:00:00", closed="2026-12-01T09:00:00",
       depends_on=["0001"])
    out = json.loads(stats(root, "--json", "--as-of", "2026-12-02").stdout)
    assert {x["fix"] for x in out["outcome"]["fix_within_14d"]["fixes"]} == {"0006", "0007"}


def test_feedback_categories_per_10(root):
    fb = js(root)["outcome"]["feedback"]
    assert fb["entries"] == 2  # the 2026-11-20 entry is after as-of
    assert fb["by_category"]["skill"]["n"] == 1 and fb["by_category"]["hook"]["n"] == 1
    assert fb["by_category"]["rule"]["n"] == 1
    assert fb["per_10_tasks"] == pytest.approx(4.0)
    assert fb["by_category"]["skill"]["per_10"] == pytest.approx(2.0)


def test_missing_feedback_file(root):
    (root / "notes/angon_feedback.md").unlink()
    fb = js(root)["outcome"]["feedback"]
    assert fb["entries"] == 0 and fb["per_10_tasks"] == 0 and fb["by_category"] == {}


def test_as_of_date_is_end_of_day_and_filters_created(root):
    out = json.loads(stats(root, "--json", "--as-of", "2026-11-01").stdout)
    assert out["as_of"] == "2026-11-01T23:59:59"
    assert out["process"]["closed"] == 3  # 0006/0007 created later: ignored
    out = json.loads(stats(root, "--json", "--as-of", "2026-11-01T09:30").stdout)
    assert out["process"]["closed"] == 0  # closed at 10:00


def test_json_shape_and_not_available(root):
    out = js(root)
    assert set(out) == {"as_of", "process", "outcome", "not_available"}
    assert out["outcome"]["close_checks_green_first_time"] is None and out["outcome"]["red_ci_after_push"] is None
    assert len(out["not_available"]) == 2


def test_text_output(root):
    txt = stats(root, "--as-of", "2026-11-10").stdout
    assert "closed tasks" in txt and "tests in memo" in txt and "fix within 14 days" in txt
    assert txt.count("not available yet") == 2


def test_closed_prefers_closed_field_over_updated(root):
    d = root / "tasks/0001_a"
    m = json.loads((d / "task.json").read_text())
    m["closed"] = "2026-11-20T00:00:00"  # updated is 11-01, but closed after as-of
    (d / "task.json").write_text(json.dumps(m))
    assert js(root)["process"]["closed"] == 4


def test_close_sets_closed(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(
        {"schema_version": 3, "project_name": "d", "packages": [], "components": ["core", "tasks"], "repos": []}))
    run([sys.executable, str(TASKS_PY), "--project-dir", str(tmp_path), "new", "--slug", "x"])
    meta = lambda: json.loads((tmp_path / "tasks/0001_x/task.json").read_text())
    assert "closed" not in meta()
    run([sys.executable, str(TASKS_PY), "--project-dir", str(tmp_path), "close", "1"])
    assert len(meta()["closed"]) == 19  # ISO seconds, like updated
    run([sys.executable, str(TASKS_PY), "--project-dir", str(tmp_path), "update", "1", "--status", "in_progress"])
    assert "closed" not in meta()


@pytest.mark.parametrize("body,expected", [
    ("- 3 passed", True), ("1425 passed, 1 skipped in 95s", True), ("2 failed, 10 passed", True),
    ("Ran 6 tests in 0.01s\n\nOK", True), ("FAILED tests/test_x.py::test_y", True),
    ("- 2026-11-01 implemented the parser, then refactored", False), ("tests run, all good", False),
    ("ok, looks fine", False), ("", False)])
def test_tests_in_memo_needs_a_result(body, expected):
    from angon.tasks.stats import tests_recorded
    assert tests_recorded(f"# m\n\n## Tests\n<!-- 3 passed -->\n{body}\n\n## Next\n- 5 passed\n") is expected


def test_tests_section_with_progress_lines_only_is_not_counted(root):
    memo = root / "tasks/0001_a/memo.md"
    memo.write_text("# 0001\n\n## Tests\n<!-- hint -->\n- 2026-11-01 wrote the parser\n- 2026-11-01 review fixes\n")
    assert js(root)["process"]["tests_in_memo"] == 2
