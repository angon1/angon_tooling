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


def write_cfg(project, web, components=None, **top):
    """The config; with `components` also the manifest the instance readers take the enabled components from."""
    cfg = {"repos": [{"name": "web", "alias": "w", "path": "web", "test_command": "true", **web}],
           "conventions": {"base_branch": "main"}, **top}
    (project / ".claude/angon").mkdir(parents=True, exist_ok=True)
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    if components is not None:
        (project / ".claude/angon/manifest.json").write_text(json.dumps({"components": components}))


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
    return run([sys.executable, str(TOOLING / "components/tasks/bin/tasks.py"), "--project-dir", str(project), *args],
               env={"PYTHONPATH": str(TOOLING)}, check=False)


def write_memo(project):
    (project / "tasks/0001_t/memo.md").write_text("# memo\n\n## Tests\n<!-- what was run -->\n\n## Notes\nx\n")


def test_tree_of_uses_a_per_process_index_and_removes_it(project, monkeypatch):
    """F11 (M4 review): two concurrent `tasks.py test` runs in one repo must not share the temporary index."""
    real, seen = gate.subprocess.run, []
    def spy(cmd, **kw):
        seen.append(kw.get("env", {}).get("GIT_INDEX_FILE"))
        return real(cmd, **kw)
    monkeypatch.setattr(gate.subprocess, "run", spy)
    tree = gate.tree_of(project / "web")
    index = {i for i in seen if i}
    assert len(tree) == 40 and len(index) == 1
    path = index.pop()
    assert f".{gate.os.getpid()}." in path and not gate.Path(path).exists()


# --- tasks.py test -------------------------------------------------------------------------------------------

def test_green_run_is_recorded_with_memo_line_and_log(project, monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    task(project)
    write_memo(project)
    out = test(project)
    assert out["ok"] is True and len(out["runs"]) == 1
    rec = meta(project)["test_runs"][0]
    assert {k for k in rec} == {"repo", "check", "cmd", "head_sha", "tree", "ok", "at"}
    assert (rec["repo"], rec["check"], rec["cmd"], rec["ok"]) == ("web", "test", "true", True)
    assert len(rec["head_sha"]) == 40 and rec["tree"] == gate.tree_of(project / "web")
    assert out["runs"][0]["log"] == "tasks/0001_t/logs/test_w_test.log" and "tail" not in out["runs"][0]
    assert (project / out["runs"][0]["log"]).exists()
    text = memo(project)
    line = next(x for x in text.splitlines() if "tasks.py test:" in x)
    assert f"web test OK at {rec['head_sha'][:7]} — `true`" in line
    assert text.index(line) < text.index("## Notes")  # inside the Tests section
    assert store.read_meta(store.find_task(project / "tasks", "1"))["test_runs"] == [rec]


@pytest.mark.parametrize("var", ["VIRTUAL_ENV", "CONDA_PREFIX"])
def test_run_records_the_tool_env_it_ran_in(project, monkeypatch, var):
    """e2e 0185 finding 5: a run in a virtualenv/conda env names it in the record and the memo line, nothing else."""
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setenv(var, "/home/u/.pyenv/versions/app-3.12")
    monkeypatch.setenv("SECRET_TOKEN", "s3cr3t")
    task(project)
    write_memo(project)
    test(project)
    rec = meta(project)["test_runs"][0]
    assert rec["env"] == "/home/u/.pyenv/versions/app-3.12"
    line = next(x for x in memo(project).splitlines() if "tasks.py test:" in x)
    assert line.endswith("— `true` in env `/home/u/.pyenv/versions/app-3.12`")
    assert "s3cr3t" not in json.dumps(meta(project)) + memo(project)


def test_green_run_prints_summary_of_last_non_empty_lines(project):
    write_cfg(project, {"test_command": "echo a; echo b; echo; echo '3 passed'; echo"})
    task(project)
    out = test(project)
    assert out["ok"] is True and out["runs"][0]["summary"] == "a\nb\n3 passed"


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

def test_clean_tree_and_no_diff_needs_no_run(project):
    task(project)
    out = close(project)
    assert out["status"] == "done" and "checks" not in out


@pytest.mark.parametrize("files", [{"src/app.py": "x = 2\n"}, {"src/new.py": ""}])  # tracked change, untracked file
def test_dirty_tree_on_the_task_branch_is_refused(project, files):
    task(project)
    change(project, files, do_commit=False)
    with pytest.raises(TaskError) as exc:
        close(project)
    assert "web uncommitted: uncommitted work on feature/0001-t: commit or stash, then tasks.py test 0001" in str(
        exc.value)
    assert "--skip" not in str(exc.value)
    with pytest.raises(TaskError, match="--skip uncommitted: never skipped"):
        close(project, skip=["uncommitted"], reason="r")
    assert meta(project)["status"] != "done"


def test_dirty_tree_after_commits_is_refused_too(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    change(project, {"src/app.py": "x = 3\n"}, do_commit=False)
    with pytest.raises(TaskError, match="web uncommitted"):
        close(project)


def test_dirty_tree_on_another_branch_is_not_the_tasks(project):
    task(project)
    run(["git", "-C", str(project / "web"), "checkout", "-q", "main"])
    change(project, {"src/new.py": ""}, do_commit=False)
    assert close(project)["status"] == "done"


def test_abandoned_task_is_refused(project):
    task(project)
    ops.update_task(project / "tasks", project, "1", status="abandoned")
    with pytest.raises(TaskError, match="task 0001 is abandoned"):
        close(project)
    assert meta(project)["status"] == "abandoned"


def test_diff_without_a_run_refuses_naming_the_fix(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    before = (project / "tasks/0001_t/task.json").read_text()
    with pytest.raises(TaskError) as exc:
        close(project)
    assert "web test: no run" in str(exc.value) and "tasks.py test 0001 --repo w --check test" in str(exc.value)
    assert (project / "tasks/0001_t/task.json").read_text() == before


def test_test_then_commit_closes(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n", "src/new.py": ""}, do_commit=False)
    test(project)  # uncommitted and untracked files are part of the recorded tree
    commit(project / "web")
    out = close(project)
    assert out["status"] == "done"
    assert [(r["repo"], r["check"], r["ok"]) for r in out["checks"]] == [("web", "test", True), ("web", "test-paths", True)]
    assert out["checks"][0]["detail"] == "green (tree of feature/0001-t HEAD)"  # not the pre-commit sha of the run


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


@pytest.mark.parametrize("name", ["test", "lint"])
def test_test_and_lint_are_never_skipped(project, name):
    write_cfg(project, {"lint_command": "true"})
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    with pytest.raises(TaskError, match=f"--skip {name}: never skipped: make it green with `python3 "
                                        f".claude/angon/bin/tasks.py test 0001`"):
        close(project, skip=[name], reason="suite needs the GPU box")
    assert "close_skipped" not in meta(project)


def test_skip_with_reason_closes_is_recorded_and_listed(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n"})
    test(project)
    with pytest.raises(TaskError, match="--reason"):
        close(project, skip=["test-paths"])
    out = close(project, skip=["test-paths"], reason="config only")
    assert out["status"] == "done" and out["skipped"] == [{"check": "test-paths", "reason": "config only"}]
    assert [(s["check"], s["reason"]) for s in meta(project)["close_skipped"]] == [("test-paths", "config only")]


def test_red_test_alone_does_not_hint_at_skip(project):
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    with pytest.raises(TaskError) as exc:
        close(project)
    assert "web test: no run" in str(exc.value) and "--skip" not in str(exc.value)


def test_skip_must_name_a_check_that_applies(project):
    task(project)
    with pytest.raises(TaskError, match="--skip copy"):
        close(project, skip=["copy"], reason="r")
    with pytest.raises(TaskError, match="--skip test-paths: no test-paths check applies"):
        close(project, skip=["test-paths"], reason="r")  # no diff: nothing applies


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
    change(project, {"src/app.py": "x = 2\n"})
    test(project)
    proc = tasks_cli(project, "close", "1")
    assert proc.returncode == 1 and "web test-paths" in proc.stderr
    proc = tasks_cli(project, "close", "1", "--skip", "test", "--reason", "r")
    assert proc.returncode == 1 and "--skip test: never skipped" in proc.stderr
    proc = tasks_cli(project, "close", "1", "--skip", "test-paths", "--reason", "r")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["skipped"] == [{"check": "test-paths", "reason": "r"}]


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


def test_release_only_change_needs_no_test_path(project):
    task(project)
    change(project, {"VERSION": "0.8.0\n", "CHANGELOG.md": "## 0.8.0\n"})
    test(project)
    out = close(project)
    assert out["status"] == "done" and [r["check"] for r in out["checks"]] == ["test"]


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


# --- close gate: specialist report (ADR 0018, task #0107) ----------------------------------------------------

def report(project, text="## Changed\n- src/app.py\n\n## Tests\n- 3 passed\n", on=None):
    """Capture a specialist report of web the way the SubagentStop hook does (repo checked out on `on` meanwhile)."""
    from angon.tasks import reports
    if on:
        run(["git", "-C", str(project / "web"), "checkout", "-q", on])
    # stop_hook_active: past the format gate (ADR 0020); what is tested here is close
    # each call is a separate run (agent_id): one agent's stop without a handback is kept only once (task #0194)
    agent_id = f"a{len(list((project / 'tasks').glob('*/reports/w_*.md'))) + 1}"
    path, _, block = reports.capture(project, {"agent_type": "angon-w-specialist", "agent_id": agent_id,
                                               "last_assistant_message": text, "stop_hook_active": True})
    if on:
        run(["git", "-C", str(project / "web"), "checkout", "-q", "-"])
    assert block is None
    return path


@pytest.fixture
def specialists(project):
    write_cfg(project, {}, components=["tasks", "specialists"])
    task(project)
    change(project, {"src/app.py": "x = 2\n", "tests/test_app.py": "# t\n"})
    test(project)
    return project


def report_row(out):
    return next(r for r in out["checks"] if r["check"] == "report")


def test_code_change_without_a_report_refuses_naming_the_skip(specialists):
    with pytest.raises(TaskError) as exc:
        close(specialists)
    assert "web report: no specialist report with a ## Tests section (reports/w_*.md)" in str(exc.value)
    assert "--skip report --reason" in str(exc.value)


def test_report_with_tests_on_the_task_branch_closes(specialists):
    report(specialists)
    row = report_row(close(specialists))
    assert row["ok"] is True and row["detail"] == "reports/w_1.md (branch feature/0001-t)"


def test_newest_report_with_tests_counts_a_later_follow_up_does_not_hide_it(specialists):
    report(specialists)
    report(specialists, text="Answer to a follow-up question, no tests here.")
    assert report_row(close(specialists))["detail"] == "reports/w_1.md (branch feature/0001-t)"


def test_report_without_tests_refuses(specialists):
    report(specialists, text="## Changed\n- src/app.py\n**Tests:** 3 passed\n")
    with pytest.raises(TaskError, match="web report: no specialist report with a ## Tests section"):
        close(specialists)


def test_report_captured_on_another_branch_refuses(specialists):
    report(specialists, on="main")
    with pytest.raises(TaskError, match=r"web report: reports/w_1.md was captured on main, not feature/0001-t"):
        close(specialists)
    report(specialists)  # a newer one on the task branch wins
    assert report_row(close(specialists))["ok"] is True


def test_skip_report_with_reason(specialists):
    out = close(specialists, skip=["report"], reason="done by the coordinator")
    assert report_row(out)["skipped"] is True
    assert meta(specialists)["close_skipped"][0]["check"] == "report"


def test_docs_only_change_or_specialists_off_needs_no_report(project):
    write_cfg(project, {}, components=["tasks", "specialists"])
    task(project)
    change(project, {"docs/a.txt": "a\n", "README.md": "new\n"})
    test(project)
    assert all(r["check"] != "report" for r in close(project)["checks"])
    write_cfg(project, {}, components=["tasks"])
    task(project, slug="u")
    change(project, {"src/app.py": "x = 3\n", "tests/test_app.py": "# u\n"})
    ops.test_task(project / "tasks", project, "2")
    out = ops.close_task(project / "tasks", project, "2")
    assert all(r["check"] != "report" for r in out["checks"])


# --- commit gate (ADR 0019) ---------------------------------------------------------------------------------------

def stage(project, files):
    change(project, files, do_commit=False)
    run(["git", "-C", str(project / "web"), "add", "-A"])


def commit_gate(project):
    return gate.commit_gate(project, project / "web")


def test_commit_gate_blocks_without_a_record_and_names_the_fix(project):
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    msg = commit_gate(project)
    assert "task 0001" in msg and "test: no run" in msg
    assert "python3 .claude/angon/bin/tasks.py test 0001 --repo w" in msg


def test_commit_gate_passes_a_green_record_at_the_index_tree(project):
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    test(project)
    assert commit_gate(project) is None


def test_commit_gate_blocks_a_stale_or_red_record(project):
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    test(project)
    stage(project, {"src/app.py": "x = 3\n"})
    assert "test: stale" in commit_gate(project)
    write_cfg(project, {"test_command": "false"})
    test(project)
    assert "test: red at" in commit_gate(project)


def test_commit_gate_blocks_when_the_tested_tree_had_more_files(project):
    """The record holds the working tree with untracked files; a commit without them is not the tested tree."""
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    (project / "web/scratch.txt").write_text("s\n")
    test(project)
    assert "test: stale" in commit_gate(project)


def test_commit_gate_requires_lint_when_configured(project):
    write_cfg(project, {"lint_command": "true"})
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    test(project, check_name="test")
    msg = commit_gate(project)
    assert "lint: no run" in msg and "test:" not in msg


def test_commit_gate_passes_without_a_task_or_a_test_command(project):
    stage(project, {"src/app.py": "x = 2\n"})
    assert commit_gate(project) is None  # main, no task
    branch(project / "web", "feature/other")
    assert commit_gate(project) is None  # a branch no task holds
    write_cfg(project, {"test_command": ""})
    task(project)
    assert commit_gate(project) is None


def test_commit_gate_passes_finished_tasks_detached_head_and_merges(project):
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    m = meta(project)
    store.write_meta(store.find_task(project / "tasks", "1"), {**m, "status": "abandoned"})
    assert commit_gate(project) is None
    store.write_meta(store.find_task(project / "tasks", "1"), m)
    head = run(["git", "-C", str(project / "web"), "rev-parse", "HEAD"]).stdout.strip()
    (project / "web/.git/MERGE_HEAD").write_text(head + "\n")
    assert commit_gate(project) is None
    (project / "web/.git/MERGE_HEAD").unlink()
    run(["git", "-C", str(project / "web"), "checkout", "-q", "--detach"])
    assert commit_gate(project) is None


def test_commit_gate_cli_exit_codes(project):
    task(project)
    stage(project, {"src/app.py": "x = 2\n"})
    proc = tasks_cli(project, "commit-gate", str(project / "web"))
    assert proc.returncode == 1 and "angon pre-commit: blocked" in proc.stderr
    test(project)
    assert tasks_cli(project, "commit-gate", str(project / "web")).returncode == 0


@pytest.fixture
def mono(tmp_path):
    """Monorepo parts (ADR 0026): `web` = mono/web and `api` = mono/api in one git repo; task 0001 on both, its
    branch checked out once in mono."""
    cfg = {"repos": [{"name": n, "path": f"mono/{n}", "test_command": "true"} for n in ("web", "api")],
           "conventions": {"base_branch": "main"}}
    (tmp_path / ".claude/angon").mkdir(parents=True)
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    git_repo(tmp_path / "mono", {"web/src/a.py": "a\n", "api/src/b.py": "b\n"})
    m = ops.new_task(tmp_path / "tasks", tmp_path, slug="t", type="feature", repos=["web", "api"])
    branch(tmp_path / "mono", m["branch"])
    return tmp_path


def edit(root, rel, do_commit=True):
    (root / "mono" / rel).write_text("changed\n")
    if do_commit:
        commit(root / "mono")


def test_new_and_show_list_one_branch_dir_per_git_root(mono):
    assert ops.show_task(mono / "tasks", mono, "1")["branch_dirs"] == {"mono": "main"}


def test_a_plain_repo_is_its_own_branch_dir(project):
    assert task(project)["branch_dirs"] == {"web": "main"}


def test_a_part_sees_only_its_own_changes(mono):
    edit(mono, "api/src/b.py")
    assert gate.changed_paths(mono, store.load_config(mono), meta(mono)) == {"api": ["src/b.py"]}
    edit(mono, "web/src/a.py", do_commit=False)
    assert [r["repo"] for r in gate.uncommitted_rows(mono, store.load_config(mono), meta(mono))] == ["web"]


def test_a_green_part_stays_green_when_another_part_changes(mono):
    edit(mono, "web/src/a.py")
    edit(mono, "api/src/b.py")
    assert test(mono)["ok"]
    edit(mono, "api/src/x.py")
    cfg = store.load_config(mono)
    rows = gate.gate_rows(mono, cfg, meta(mono), gate.changed_paths(mono, cfg, meta(mono)))
    assert {r["repo"]: r["ok"] for r in rows if r["check"] == "test"} == {"web": True, "api": False}


def test_commit_gate_checks_the_staged_parts_of_a_monorepo(mono):
    edit(mono, "web/src/a.py")
    assert test(mono)["ok"]
    (mono / "mono/api/src/b.py").write_text("new\n")
    run(["git", "-C", str(mono / "mono"), "add", "-A"])
    msg = gate.commit_gate(mono, mono / "mono")
    assert msg and "--repo api" in msg and "--repo web" not in msg
    run(["git", "-C", str(mono / "mono"), "reset", "-q", "--hard"])
    (mono / "mono/web/src/a.py").write_text("changed\n")  # same content as tested: web's record still matches
    assert gate.commit_gate(mono, mono / "mono") is None
