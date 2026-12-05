"""`tasks.py worktree add|remove` and `gate.work_path` (ADR 0029, task #0210): one git worktree per task in a slot
`worktrees/<root>-<k>`, the task branch from the base, refusals that write nothing. Real git repos in tmp_path."""
import json
import shutil
import sys

import pytest

from angon.tasks import gate, ops, store, worktree
from angon.tasks.store import TaskError
from conftest import TOOLING, git_repo, run


def write_cfg(project, repos):
    (project / ".claude/angon").mkdir(parents=True, exist_ok=True)
    (project / ".claude/angon.config.json").write_text(json.dumps({"repos": repos,
                                                                   "conventions": {"base_branch": "main"}}))


@pytest.fixture
def project(tmp_path):
    """Repo `web` with `worktrees: 2` and repo `api` without the key; both on main with one commit."""
    write_cfg(tmp_path, [{"name": "web", "path": "web", "worktrees": 2}, {"name": "api", "path": "api"}])
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n"})
    git_repo(tmp_path / "api", {"src/b.py": "b\n"})
    return tmp_path


def new(project, slug="t", repos=("web",), status="in_progress"):
    return ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=list(repos), status=status)


def add(project, task="1"):
    return worktree.add(project / "tasks", project, task)


def remove(project, task="1"):
    return worktree.remove(project / "tasks", project, task)


def meta(project, task="1"):
    return store.read_meta(store.find_task(project / "tasks", task))


def git_out(path, *args):
    return run(["git", "-C", str(path), *args]).stdout.strip()


# --- add ---------------------------------------------------------------------------------------------------------

def test_add_takes_slot_1_with_the_task_branch_from_the_base(project):
    m = new(project)
    out = add(project)
    slot = project / "worktrees/web-1"
    assert out == {"id": "0001", "worktree": {"web": "worktrees/web-1"},
                   "added": [{"root": "web", "slot": "worktrees/web-1", "branch": m["branch"], "start": "main",
                              "created": True}]}
    assert git_out(slot, "rev-parse", "HEAD") == git_out(project / "web", "rev-parse", "main")
    assert git_out(slot, "symbolic-ref", "--short", "HEAD") == m["branch"]
    assert git_out(project / "web", "symbolic-ref", "--short", "HEAD") == "main"
    assert meta(project)["worktree"] == {"web": "worktrees/web-1"}


def test_add_gives_a_second_task_the_next_slot(project):
    new(project, "a")
    new(project, "b")
    add(project, "1")
    assert add(project, "2")["worktree"] == {"web": "worktrees/web-2"}


def test_add_reuses_the_lowest_slot_freed_by_remove(project):
    for slug in "ab":
        new(project, slug)
    add(project, "1")
    add(project, "2")
    remove(project, "1")
    new(project, "c")
    assert add(project, "3")["worktree"] == {"web": "worktrees/web-1"}


def test_add_skips_a_slot_dir_that_no_task_records(project):
    (project / "worktrees/web-1").mkdir(parents=True)
    new(project)
    assert add(project)["worktree"] == {"web": "worktrees/web-2"}


def test_add_refuses_when_all_slots_are_taken(project):
    (project / "worktrees/web-1").mkdir(parents=True)
    new(project, "a")
    new(project, "b")
    add(project, "1")
    with pytest.raises(TaskError) as exc:
        add(project, "2")
    msg = str(exc.value)
    assert "worktrees/web-1: dir exists, no task records it" in msg and "worktrees/web-2: task 0001" in msg
    assert "worktree" not in meta(project, "2")


@pytest.mark.parametrize("status", ["done", "abandoned"])
def test_add_names_a_finished_task_that_still_records_a_slot(project, status):
    """Task #0237: not "no task records it" when a done or abandoned task keeps its slot."""
    for slug in "abc":
        new(project, slug)
    add(project, "1")
    add(project, "2")
    d = store.find_task(project / "tasks", "1")
    store.write_meta(d, {**store.read_meta(d), "status": status})
    with pytest.raises(TaskError) as exc:
        add(project, "3")
    assert (f"worktrees/web-1: task 0001 ({status}) still records it (tasks.py worktree remove 0001)"
            in str(exc.value))


def test_add_checks_out_an_existing_branch(project):
    m = new(project)
    run(["git", "-C", str(project / "web"), "branch", m["branch"]])
    out = add(project)
    assert out["added"][0]["created"] is False
    assert git_out(project / "worktrees/web-1", "symbolic-ref", "--short", "HEAD") == m["branch"]


def test_add_refuses_a_branch_checked_out_in_the_main_checkout(project):
    m = new(project)
    run(["git", "-C", str(project / "web"), "checkout", "-qb", m["branch"]])
    with pytest.raises(TaskError, match="switch that checkout back to main first"):
        add(project)
    assert "worktree" not in meta(project)


def test_add_keeps_an_already_recorded_slot(project):
    new(project)
    add(project)
    out = add(project)
    assert out["worktree"] == {"web": "worktrees/web-1"}
    assert out["added"] == [{"root": "web", "slot": "worktrees/web-1", "kept": True}]


def test_add_prunes_a_slot_deleted_by_hand(project):
    new(project, "a")
    add(project, "1")
    shutil.rmtree(project / "worktrees/web-1")
    store.write_meta(store.find_task(project / "tasks", "1"), {**meta(project), "status": "abandoned"})
    new(project, "b")
    out = add(project, "2")
    assert out["worktree"] == {"web": "worktrees/web-1"}
    assert (project / "worktrees/web-1/src/app.py").exists()


def test_add_refuses_a_task_not_in_progress(project):
    new(project, status="planned")
    with pytest.raises(TaskError, match="not in progress"):
        add(project)
    assert not (project / "worktrees").exists()


def test_add_refuses_a_task_without_a_worktree_root(project):
    new(project, repos=["api"])
    with pytest.raises(TaskError, match="has no repo with repos\\[\\].worktrees"):
        add(project)


def test_add_makes_one_slot_per_git_root_for_monorepo_parts(tmp_path):
    write_cfg(tmp_path, [{"name": n, "path": f"mono/{n}", "worktrees": 2} for n in ("web", "api")])
    git_repo(tmp_path / "mono", {"web/a.py": "a\n", "api/b.py": "b\n"})
    new(tmp_path, repos=["web", "api"])
    out = add(tmp_path)
    assert out["worktree"] == {"mono": "worktrees/mono-1"} and len(out["added"]) == 1
    assert (tmp_path / "worktrees/mono-1/web/a.py").exists()


# --- remove ------------------------------------------------------------------------------------------------------

def test_remove_clears_the_record_and_keeps_the_branch(project):
    m = new(project)
    add(project)
    out = remove(project)
    assert out == {"id": "0001", "removed": [{"root": "web", "slot": "worktrees/web-1"}], "branch_kept": m["branch"]}
    assert not (project / "worktrees/web-1").exists()
    assert "worktree" not in meta(project)
    assert git_out(project / "web", "rev-parse", "--verify", m["branch"])


@pytest.mark.parametrize("dirt", ["modified", "untracked"])
def test_remove_refuses_a_dirty_worktree(project, dirt):
    m = new(project)
    add(project)
    slot = project / "worktrees/web-1"
    (slot / ("src/app.py" if dirt == "modified" else "x")).write_text("changed\n")
    with pytest.raises(TaskError, match="commit or stash in worktrees/web-1 first"):
        remove(project)
    assert slot.exists() and meta(project)["worktree"] == {"web": "worktrees/web-1"}
    assert git_out(project / "web", "rev-parse", "--verify", m["branch"])


def test_remove_of_a_slot_dir_deleted_by_hand_prunes_and_clears(project):
    new(project)
    add(project)
    shutil.rmtree(project / "worktrees/web-1")
    out = remove(project)
    assert out["removed"] == [{"root": "web", "slot": "worktrees/web-1", "missing": True}]
    assert "worktree" not in meta(project)
    assert "web-1" not in git_out(project / "web", "worktree", "list")


def test_remove_never_removes_a_slot_reused_by_another_task(project):
    """Field test 0290 F1: an abandoned task's slot deleted by hand and handed to another task stays with it."""
    new(project, "alpha")
    add(project, "1")
    ops.update_task(project / "tasks", project, "1", status="abandoned")
    shutil.rmtree(project / "worktrees/web-1")
    beta = new(project, "beta")
    assert add(project, "2")["worktree"] == {"web": "worktrees/web-1"}
    out = remove(project, "1")
    assert out["removed"] == []
    assert out["skipped"] == [{"root": "web", "slot": "worktrees/web-1",
                               "reason": f"checked out on {beta['branch']}, not this task's branch"}]
    assert "worktree" not in meta(project, "1")
    assert git_out(project / "worktrees/web-1", "symbolic-ref", "--short", "HEAD") == beta["branch"]
    assert meta(project, "2")["worktree"] == {"web": "worktrees/web-1"}


def test_remove_without_a_worktree_is_a_no_op(project):
    m = new(project)
    assert remove(project) == {"id": "0001", "removed": [], "branch_kept": m["branch"]}


# --- work_path / output ------------------------------------------------------------------------------------------

def test_work_path_is_the_slot_for_an_enabled_root(project):
    cfg = store.load_config(project)
    m = {"repos": ["web"], "branch": "feature/x", "worktree": {"web": "worktrees/web-1"}}
    assert gate.work_path(project, cfg, m, "web") == project / "worktrees/web-1"


def test_work_path_adds_the_part_prefix(tmp_path):
    write_cfg(tmp_path, [{"name": n, "path": f"mono/{n}", "worktrees": 2} for n in ("web", "api")])
    git_repo(tmp_path / "mono", {"web/a.py": "a\n"})
    cfg = store.load_config(tmp_path)
    m = {"repos": ["web"], "branch": "feature/x", "worktree": {"mono": "worktrees/mono-1"}}
    assert gate.work_path(tmp_path, cfg, m, "web") == tmp_path / "worktrees/mono-1/web"


def test_work_path_is_the_repo_path_for_a_sequential_repo(project):
    cfg = store.load_config(project)
    m = {"repos": ["web", "api"], "branch": "feature/x", "worktree": {"web": "worktrees/web-1"}}
    assert gate.work_path(project, cfg, m, "api") == project / "api"
    assert gate.work_path(project, cfg, {"repos": ["web"], "branch": "feature/x"}, "web") == project / "web"


def test_show_lists_worktree_dirs_only_for_enabled_roots(project):
    assert new(project, "a", repos=["web", "api"])["worktree_dirs"] == ["web"]
    assert ops.show_task(project / "tasks", project, "1")["worktree_dirs"] == ["web"]
    assert "worktree_dirs" not in new(project, "b", repos=["api"])
    assert "worktree_dirs" not in ops.show_task(project / "tasks", project, "2")


# --- CLI ---------------------------------------------------------------------------------------------------------

def test_cli_worktree_add_and_remove_print_json(project):
    def cli(*args):
        return run([sys.executable, str(TOOLING / "components/tasks/bin/tasks.py"), "--project-dir", str(project),
                    *args], env={"PYTHONPATH": str(TOOLING)}, check=False)
    new(project)
    out = cli("worktree", "add", "1")
    assert out.returncode == 0 and json.loads(out.stdout)["worktree"] == {"web": "worktrees/web-1"}
    (project / "worktrees/web-1/x").write_text("x\n")
    out = cli("worktree", "remove", "1")
    assert out.returncode == 1 and out.stderr.startswith("tasks: error:")
    (project / "worktrees/web-1/x").unlink()
    out = cli("worktree", "remove", "1")
    assert out.returncode == 0 and json.loads(out.stdout)["removed"] == [{"root": "web", "slot": "worktrees/web-1"}]


# --- readers on work_path (task #0211): test, uncommitted, close and the commit gate read the slot -----------------

def commit(path):
    run(["git", "-C", str(path), "add", "-A"])
    run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "change"])


@pytest.fixture
def wt(tmp_path):
    """Repo `web` (`worktrees: 2`, test_command `pwd`) with task 0001 in progress in slot worktrees/web-1."""
    write_cfg(tmp_path, [{"name": "web", "path": "web", "worktrees": 2, "test_command": "pwd"}])
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n", "tests/test_app.py": ""})
    new(tmp_path)
    add(tmp_path)
    return tmp_path


@pytest.fixture
def mono_wt(tmp_path):
    """Parts `web` and `api` of git root `mono` (`worktrees: 2`), task 0001 on both in slot worktrees/mono-1."""
    write_cfg(tmp_path, [{"name": n, "path": f"mono/{n}", "worktrees": 2, "test_command": "true"}
                         for n in ("web", "api")])
    git_repo(tmp_path / "mono", {"web/src/a.py": "a\n", "web/tests/test_a.py": "", "api/src/b.py": "b\n"})
    new(tmp_path, repos=["web", "api"])
    add(tmp_path)
    return tmp_path


def run_test(project, **kw):
    return ops.test_task(project / "tasks", project, "1", **kw)


def close(project):
    return ops.close_task(project / "tasks", project, "1")


def test_work_root_is_the_slot_or_the_git_root(mono_wt):
    cfg = store.load_config(mono_wt)
    assert gate.work_root(mono_wt, cfg, meta(mono_wt), "web") == mono_wt / "worktrees/mono-1"
    assert gate.work_root(mono_wt, cfg, {"repos": ["web"], "branch": "feature/x"}, "web") == mono_wt / "mono"


def test_main_root_maps_a_linked_worktree_to_its_main_checkout(wt):
    assert gate.main_root(wt / "worktrees/web-1") == (wt / "web").resolve()
    assert gate.main_root(wt / "web") == wt / "web"


def test_test_runs_in_the_slot_and_records_its_tree(wt):
    slot = wt / "worktrees/web-1"
    (slot / "src/app.py").write_text("x = 2\n")
    run_ = run_test(wt)["runs"][0]
    assert run_["ok"] and (wt / run_["log"]).read_text().strip() == str(slot)
    assert run_["head_sha"] == git_out(slot, "rev-parse", "HEAD") and run_["tree"] == gate.tree_of(slot)


def test_close_passes_for_a_task_in_a_worktree(wt):
    slot = wt / "worktrees/web-1"
    (slot / "src/app.py").write_text("x = 2\n")
    (slot / "tests/test_app.py").write_text("# x\n")
    commit(slot)
    assert run_test(wt)["ok"]
    assert close(wt)["status"] == "done"


def test_uncommitted_reads_the_slot_not_the_main_checkout(wt):
    slot = wt / "worktrees/web-1"
    (wt / "web/stray.txt").write_text("main checkout\n")
    cfg = store.load_config(wt)
    assert gate.uncommitted_rows(wt, cfg, meta(wt)) == []
    (slot / "src/app.py").write_text("x = 2\n")
    assert [r["check"] for r in gate.uncommitted_rows(wt, cfg, meta(wt))] == ["uncommitted"]
    with pytest.raises(TaskError, match="uncommitted"):
        close(wt)


def test_a_part_in_a_worktree_is_tested_and_closed_on_its_subtree(mono_wt):
    slot = mono_wt / "worktrees/mono-1"
    (slot / "web/src/a.py").write_text("a2\n")
    (slot / "web/tests/test_a.py").write_text("# a\n")
    commit(slot)
    (slot / "api/src/b.py").write_text("dirty\n")
    cfg = store.load_config(mono_wt)
    assert [r["repo"] for r in gate.uncommitted_rows(mono_wt, cfg, meta(mono_wt))] == ["api"]
    run(["git", "-C", str(slot), "checkout", "--", "api"])
    assert run_test(mono_wt, repo="web")["ok"]
    assert meta(mono_wt)["test_runs"][-1]["tree"] == gate.subtree(slot, "HEAD", "web")
    assert close(mono_wt)["status"] == "done"


@pytest.mark.parametrize("fixture,rel,repo", [("wt", "src/app.py", "web"), ("mono_wt", "web/src/a.py", "web")])
def test_commit_gate_blocks_a_worktree_commit_until_the_tree_is_tested(request, fixture, rel, repo):
    project = request.getfixturevalue(fixture)
    slot = project / f"worktrees/{'web' if fixture == 'wt' else 'mono'}-1"
    (slot / rel).write_text("changed\n")
    run(["git", "-C", str(slot), "add", "-A"])
    msg = gate.commit_gate(project, slot)
    assert msg and "task 0001" in msg and "test: no run" in msg
    run_test(project, repo=repo)
    assert gate.commit_gate(project, slot) is None


def test_contracts_check_task_reads_a_parts_slot(tmp_path, capsys):
    """`contracts.py check --task` derives the parts' git root like config load (task #0214: it read the raw config,
    so a part's codegen ran in the main checkout, on main, and the check refused "check out <branch>")."""
    from angon.contracts import cli
    from test_contracts_check import SPEC
    write_cfg(tmp_path, [{"name": n, "path": f"mono/{n}", "worktrees": 2} for n in ("api", "web")])
    cfg = json.loads((tmp_path / ".claude/angon.config.json").read_text())
    cfg["contracts"] = {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                                  "consumers": [{"repo": "web", "copy": "api.json", "codegen": "true"}]}}
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    git_repo(tmp_path / "mono", {"api/openapi.json": SPEC, "web/api.json": SPEC, "web/src/a.ts": "a\n"})
    new(tmp_path, repos=["web"])
    add(tmp_path)
    slot = tmp_path / "worktrees/mono-1"
    (slot / "web/src/a.ts").write_text("b\n")
    commit(slot)
    assert cli.main(["--project-dir", str(tmp_path), "check", "--task", "1"]) == 0, capsys.readouterr()
    assert "codegen" in capsys.readouterr().out
