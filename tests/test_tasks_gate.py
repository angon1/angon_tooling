"""`tasks.py test` and the close gate (ADR 0017, task #0106): recorded check runs at the branch tree, close checks by
changed path, companion paths, per-check skips. Real git repos in tmp_path, no contracts registry."""
import json
import sys

import pytest

from angon.tasks import gate, ops, store
from angon.tasks.store import TaskError
from conftest import TOOLING, git_repo, run
from test_contracts_check import branch, commit


@pytest.fixture
def project(tmp_path):
    """One branch repo `web` (alias w) with test_command `true`; its base `main` holds src/ and tests/."""
    write_cfg(tmp_path, {})
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n", "tests/test_app.py": "", "README.md": "web\n"})
    return tmp_path


def write_cfg(project, web, **top):
    cfg = {"repos": [{"name": "web", "alias": "w", "path": "web", "test_command": "true", **web}],
           "conventions": {"base_branch": "main"}, **top}
    (project / ".claude").mkdir(exist_ok=True)
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))


def task(project, slug="t"):
    """Task 0001 on web with its branch checked out (no commit yet: no diff)."""
    m = ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=["web"])
    branch(project / "web", m["branch"])
    return m


def change(project, files, do_commit=True):
    for rel, text in files.items():
        (project / "web" / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / "web" / rel).write_text(text)
    if do_commit:
        commit(project / "web")


def test(project, **kw):
    return ops.test_task(project / "tasks", project, "1", **kw)


test.__test__ = False  # a helper, not a pytest test


def close(project, **kw):
    return ops.close_task(project / "tasks", project, "1", **kw)


def meta(project):
    return store.read_meta(store.find_task(project / "tasks", "1"))


def memo(project):
    return (project / "tasks/0001_t/memo.md").read_text()


def tasks_cli(project, *args):
    return run([sys.executable, str(TOOLING / "modules/tasks/bin/tasks.py"), "--project-dir", str(project), *args],
               env={"PYTHONPATH": str(TOOLING)}, check=False)


def write_memo(project):
    (project / "tasks/0001_t/memo.md").write_text("# memo\n\n## Tests\n<!-- what was run -->\n\n## Notes\nx\n")


# --- tasks.py test -------------------------------------------------------------------------------------------

def test_green_run_is_recorded_with_memo_line_and_log(project):
    task(project)
    write_memo(project)
    out = test(project)
    assert out["ok"] is True and len(out["runs"]) == 1
    rec = meta(project)["test_runs"][0]
    assert {k for k in rec} == {"repo", "check", "cmd", "head_sha", "tree", "ok", "at"}
    assert (rec["repo"], rec["check"], rec["cmd"], rec["ok"]) == ("web", "test", "true", True)
    assert len(rec["head_sha"]) == 40 and rec["tree"] == gate.tree_of(project / "web")
    assert out["runs"][0]["log"] == "tasks/0001_t/logs/test_w_test.log"
    assert (project / out["runs"][0]["log"]).exists()
    text = memo(project)
    line = next(x for x in text.splitlines() if "tasks.py test:" in x)
    assert f"web test OK at {rec['head_sha'][:7]} — `true`" in line
    assert text.index(line) < text.index("## Notes")  # inside the Tests section
    assert store.read_meta(store.find_task(project / "tasks", "1"))["test_runs"] == [rec]


def test_red_run_is_recorded_with_tail_and_exit_1(project):
    write_cfg(project, {"test_command": "echo boom; false"})
    task(project)
    write_memo(project)
    out = test(project)
    assert out["ok"] is False and out["runs"][0]["ok"] is False and "boom" in out["runs"][0]["tail"]
    assert "web test FAILED at" in memo(project)
    proc = tasks_cli(project, "test", "1")
    assert proc.returncode == 1 and json.loads(proc.stdout)["ok"] is False
    assert len(meta(project)["test_runs"]) == 2  # history is kept


def test_default_runs_test_and_lint_check_picks_one(project):
    write_cfg(project, {"lint_command": "true", "close_checks": [{"name": "e2e", "command": "true"}]})
    task(project)
    assert [r["check"] for r in test(project)["runs"]] == ["test", "lint"]
    assert [r["check"] for r in test(project, check_name="e2e")["runs"]] == ["e2e"]
    assert [r["check"] for r in test(project, repo="w", check_name="lint")["runs"]] == ["lint"]


def test_unknown_check_or_repo_is_refused(project):
    write_cfg(project, {}, )
    cfg = json.loads((project / ".claude/angon.config.json").read_text())
    cfg["repos"].append({"name": "api", "path": "api", "test_command": "true"})
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    task(project)
    with pytest.raises(TaskError, match="e2e"):
        test(project, check_name="e2e")
    with pytest.raises(TaskError, match="api"):
        test(project, repo="api")
    proc = tasks_cli(project, "test", "1", "--check", "nope")
    assert proc.returncode == 1 and "tasks: error:" in proc.stderr


def test_cli_green_exits_0(project):
    task(project)
    proc = tasks_cli(project, "test", "1", "--repo", "web")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["runs"][0]["check"] == "test"


# --- close gate: test at the branch tree ---------------------------------------------------------------------

def test_no_diff_needs_no_run(project):
    task(project)
    out = close(project)
    assert out["status"] == "done" and "checks" not in out


def test_diff_without_a_run_refuses_naming_the_fix(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    before = (project / "tasks/0001_t/task.json").read_text()
    with pytest.raises(TaskError) as exc:
        close(project)
    assert "web test: no run" in str(exc.value) and "tasks.py test 0001 --repo w --check test" in str(exc.value)
    assert "--skip" in str(exc.value)
    assert (project / "tasks/0001_t/task.json").read_text() == before


def test_test_then_commit_closes(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n", "src/new.py": ""}, do_commit=False)
    test(project)  # uncommitted and untracked files are part of the recorded tree
    commit(project / "web")
    out = close(project)
    assert out["status"] == "done"
    assert [(r["repo"], r["check"], r["ok"]) for r in out["checks"]] == [("web", "test", True), ("web", "test-paths", True)]


def test_a_later_commit_makes_the_run_stale(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    change(project, {"src/app.py": "x = 3\n"})
    with pytest.raises(TaskError, match="web test: stale"):
        close(project)


def test_a_red_run_refuses(project):
    write_cfg(project, {"test_command": "false"})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    with pytest.raises(TaskError, match="web test: red"):
        close(project)


def test_skip_test_with_reason_closes_and_is_recorded(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    with pytest.raises(TaskError, match="--reason"):
        close(project, skip=["test"])
    out = close(project, skip=["test"], reason="suite needs the GPU box")
    assert out["status"] == "done"
    assert [(s["check"], s["reason"]) for s in meta(project)["close_skipped"]] == [("test", "suite needs the GPU box")]


def test_skip_must_name_a_check_that_applies(project):
    task(project)
    with pytest.raises(TaskError, match="--skip copy"):
        close(project, skip=["copy"], reason="r")
    with pytest.raises(TaskError, match="--skip test: no test check applies"):
        close(project, skip=["test"], reason="r")  # no diff: nothing applies


def test_lint_is_required_too(project):
    write_cfg(project, {"lint_command": "true"})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project, check_name="test")
    with pytest.raises(TaskError, match="web lint: no run"):
        close(project)
    test(project, check_name="lint")
    assert close(project)["status"] == "done"


def test_no_test_command_means_no_test_check(project):
    write_cfg(project, {"test_command": None})
    task(project)
    change(project, {"src/app.py": "x = 2\n"})
    assert close(project)["status"] == "done"


def test_repo_dir_that_is_not_a_git_repo_is_refused_a_missing_one_has_no_diff(project):
    cfg = json.loads((project / ".claude/angon.config.json").read_text())
    cfg["repos"].append({"name": "api", "path": "api"})
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    ops.new_task(project / "tasks", project, slug="t", type="feature", repos=["api"])
    (project / "api").mkdir()
    with pytest.raises(TaskError, match="api: .* is not a git repo"):
        close(project)
    (project / "api").rmdir()
    assert close(project)["status"] == "done"


def test_cli_close_red_then_skip(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    proc = tasks_cli(project, "close", "1")
    assert proc.returncode == 1 and "web test: no run" in proc.stderr
    proc = tasks_cli(project, "close", "1", "--skip", "test", "--reason", "r")
    assert proc.returncode == 0, proc.stderr


# --- close_checks by path ------------------------------------------------------------------------------------

def test_close_check_required_when_its_paths_match(project):
    write_cfg(project, {"close_checks": [{"name": "e2e", "command": "true", "paths": ["src/*"]}]})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    with pytest.raises(TaskError, match="web e2e: no run.*--check e2e"):
        close(project)
    test(project, check_name="e2e")
    assert close(project)["status"] == "done"


def test_close_check_not_required_when_its_paths_do_not_match(project):
    write_cfg(project, {"close_checks": [{"name": "e2e", "command": "false", "paths": ["src/*"]}]})
    task(project)
    change(project, {"docs/y.md": "y\n"})
    test(project)
    out = close(project)
    assert [r["check"] for r in out["checks"]] == ["test"]


def test_close_check_without_paths_applies_to_any_change(project):
    write_cfg(project, {"close_checks": [{"name": "e2e", "command": "true"}]})
    task(project)
    change(project, {"docs/y.md": "y\n"})
    test(project)
    with pytest.raises(TaskError, match="web e2e"):
        close(project)
    assert close(project, skip=["e2e"], reason="no browser here")["status"] == "done"


# --- companion paths -----------------------------------------------------------------------------------------

def test_code_without_a_test_path_refuses(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n"})
    test(project)
    with pytest.raises(TaskError, match="web test-paths"):
        close(project)
    assert close(project, skip=["test-paths"], reason="config only")["status"] == "done"


def test_docs_only_change_needs_no_test_path(project):
    task(project)
    change(project, {"docs/a.txt": "a\n", "README.md": "new\n"})
    test(project)
    assert close(project)["status"] == "done"


def test_test_paths_override_and_off(project):
    write_cfg(project, {"test_paths": ["spec/*"]})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    with pytest.raises(TaskError, match="test-paths"):
        close(project)
    write_cfg(project, {"test_paths": []})
    assert close(project)["status"] == "done"


@pytest.mark.parametrize("path", ["tests/a.py", "pkg/tests/a.py", "test_a.py", "pkg/test_a.py", "a_test.go",
                                  "src/a.test.ts", "src/a.spec.js", "src/__tests__/a.js", "test/a.py"])
def test_default_test_paths(path):
    assert gate.is_test_path(path, gate.DEFAULT_TEST_PATHS)


@pytest.mark.parametrize("path", ["src/app.py", "testing.py", "src/contest.py"])
def test_default_test_paths_miss(path):
    assert not gate.is_test_path(path, gate.DEFAULT_TEST_PATHS)


def test_openspec_repo_needs_an_openspec_change(project):
    write_cfg(project, {"spec": "openspec"})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    with pytest.raises(TaskError, match="web spec"):
        close(project)
    assert close(project, skip=["spec"], reason="refactor, no behavior change")["status"] == "done"


def test_openspec_repo_with_an_openspec_change_closes(project):
    write_cfg(project, {"spec": "openspec"})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n", "openspec/changes/x/tasks.md": "- x\n"})
    test(project)
    assert close(project)["status"] == "done"


# --- trunk repos: touched ------------------------------------------------------------------------------------

def test_trunk_repo_reads_touched_and_matches_the_base_tree(project):
    write_cfg(project, {"workflow": "trunk"})
    ops.new_task(project / "tasks", project, slug="t", type="feature", repos=["web"])
    assert close(project, skip=[], reason=None)["status"] == "done"  # nothing touched: no diff


def test_trunk_repo_with_touched_paths_needs_a_run(project):
    write_cfg(project, {"workflow": "trunk"})
    ops.new_task(project / "tasks", project, slug="t", type="feature", repos=["web"])
    ops.update_task(project / "tasks", project, "1", touch=["web/src/app.py", "web/tests/test_app.py"])
    with pytest.raises(TaskError, match="web test: no run"):
        close(project)
    test(project)
    assert close(project)["status"] == "done"
