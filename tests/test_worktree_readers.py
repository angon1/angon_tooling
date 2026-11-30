"""Readers and lifecycle of a task's worktree slot (ADR 0029, task #0213): report capture, session status, HUD,
pr-state, cleanup, fresh-main, close (removes the slot) and update (never orphans a slot). Real git repos."""
import shutil

import pytest

from angon import hud, prs, status
from angon.tasks import cleanup, fresh_main, ops, reports, store
from angon.tasks.store import TaskError
from conftest import git_repo, run
from test_reports import REPORT, handback_transcript, sample
from test_tasks_worktree import add, commit, git_out, meta, mono_wt, new, run_test, wt, write_cfg  # noqa: F401


def second_task(project):
    """Task 0002 `u` on repo web in slot worktrees/web-2."""
    new(project, slug="u")
    add(project, "2")
    return meta(project, "2")


def capture(project, brief=""):
    ev = sample("subagentstop_last_message_event.json", project,
                handback_transcript(project / "t.jsonl", REPORT, brief=brief))
    ev.update(agent_type="angon-web-specialist")
    return reports.capture(project, ev)


# --- reports -------------------------------------------------------------------------------------------------------

def test_report_header_reads_the_task_slot(wt):
    slot = wt / "worktrees/web-1"
    (slot / "src/app.py").write_text("x = 2\n")
    path, warning, _ = capture(wt)
    head = reports.header(path)
    assert warning is None and path.parent.parent.name == "0001_t"
    assert head["branch"] == meta(wt)["branch"] and head["head"] == git_out(slot, "rev-parse", "HEAD")
    assert head["dirty"] == "yes"
    assert reports.close_row(path.parent.parent, "web", "web", meta(wt)["branch"])["ok"]


def test_report_header_of_a_part_reads_the_root_slot(mono_wt):
    """Capture derives the parts' git root like config load does (task #0214: it read the raw config, so a part's
    report was taken from the main checkout, on the base branch, and close refused it)."""
    path, warning, _ = capture(mono_wt)
    assert warning is None and reports.header(path)["branch"] == meta(mono_wt)["branch"]
    assert reports.header(path)["head"] == git_out(mono_wt / "worktrees/mono-1", "rev-parse", "HEAD")


def test_two_worktree_tasks_on_one_repo_report_to_the_named_task(wt):
    m2 = second_task(wt)
    path, warning, _ = capture(wt, brief="Task dir: tasks/0002_u/ ...")
    assert warning is None and path.parent.parent.name == "0002_u"
    assert reports.header(path)["branch"] == m2["branch"]


def test_two_worktree_tasks_without_a_named_task_dir_save_no_report(wt):
    second_task(wt)
    path, warning, _ = capture(wt)
    assert path is None
    assert "2 work tasks in progress with repo web (0001, 0002), 2 on their branch" in warning
    assert "name the task dir (tasks/<dir>) in the brief" in warning


# --- session status, HUD, pr-state ---------------------------------------------------------------------------------

def test_status_has_no_expects_branch_for_the_main_checkout_and_lists_the_slot(wt):
    (wt / "worktrees/web-1/src/app.py").write_text("x = 2\n")
    out = status.status(str(wt))
    assert "  - web: main, clean\n" in out and "expects branch" not in out
    assert f"  - web slot worktrees/web-1 (task 0001_t): {meta(wt)['branch']}, 1 uncommitted change(s)" in out


def test_status_warns_for_a_slot_on_another_branch_or_missing(wt):
    second_task(wt)
    run(["git", "-C", str(wt / "worktrees/web-1"), "checkout", "-q", "-b", "other"])
    shutil.rmtree(wt / "worktrees/web-2")
    out = status.status(str(wt))
    assert f"worktrees/web-1 (task 0001_t): other, clean — ⚠ in-progress task expects branch {meta(wt)['branch']}" \
        in out
    assert "  - web slot worktrees/web-2 (task 0002_u): MISSING (no worktree at worktrees/web-2/)" in out


def test_status_warns_when_the_main_checkout_of_a_worktree_root_is_off_its_base(wt):
    """Task #0237: ADR 0029 decision 3 (the base is never checked out in a slot) holds only while it stays on main."""
    run(["git", "-C", str(wt / "web"), "checkout", "-q", "-b", "stray"])
    out = status.status(str(wt))
    assert ("  - web: stray, clean — ⚠ main checkout of a worktree root is off its base main (tasks work in "
            "worktrees/; git -C web checkout main)\n") in out


def test_status_of_a_part_slot(mono_wt):
    out = status.status(str(mono_wt))
    assert "expects branch" not in out
    assert f"slot worktrees/mono-1 (task 0001_t): {meta(mono_wt)['branch']}, clean" in out


def test_hud_git_lines_read_each_tasks_slot(wt):
    m2 = second_task(wt)
    (wt / "worktrees/web-2/src/app.py").write_text("x = 3\n")
    lines = hud.git_lines(wt, [(meta(wt), None), (m2, None)], None, color=False)
    assert lines == [f"web#1 {meta(wt)['branch']}", f"web#2 {m2['branch']}*"]


def test_hud_git_lines_use_the_configured_repo_path(tmp_path):
    write_cfg(tmp_path, [{"name": "web", "alias": "w", "path": "apps/web"}])
    git_repo(tmp_path / "apps/web", {"a": "a\n"})
    m = new(tmp_path)
    assert hud.git_lines(tmp_path, [(m, None)], None, color=False) == [f"w main ≠ task branch {m['branch']}"]


def test_pr_state_reads_the_slot(wt, monkeypatch):
    monkeypatch.setattr(prs, "pr_line", lambda repo_dir, branch, base, parent=None: f"  PR at {repo_dir}")
    lines = prs.pr_state(wt / "tasks", wt, "1")
    assert lines[1].startswith(f"web: {meta(wt)['branch']} (task branch), clean")
    assert lines[2] == f"  PR at {wt / 'worktrees/web-1'}"


# --- cleanup, fresh-main -------------------------------------------------------------------------------------------

def test_cleanup_never_lists_or_deletes_worktrees(wt):
    assert not any(p.startswith("worktrees") for p, _ in cleanup.cleanup_candidates(wt / "tasks", wt))
    with pytest.raises(TaskError, match="not cleanup candidates"):
        cleanup.delete_candidates(wt / "tasks", wt, ["worktrees/"])
    assert (wt / "worktrees/web-1").is_dir()


def test_fresh_main_prunes_worktree_metadata_and_leaves_live_slots(wt):
    second_task(wt)
    shutil.rmtree(wt / "worktrees/web-2")
    (wt / "worktrees/web-1/src/app.py").write_text("dirty in the slot\n")
    assert "web-2" in git_out(wt / "web", "worktree", "list")
    assert fresh_main.main([], wt) == 0
    listed = git_out(wt / "web", "worktree", "list")
    assert "web-2" not in listed and "web-1" in listed
    assert (wt / "worktrees/web-1/src/app.py").read_text() == "dirty in the slot\n"


# --- close removes the slot ----------------------------------------------------------------------------------------

def deliver(project, rel="src/app.py", test="tests/test_app.py", slot="worktrees/web-1", repo=None):
    (project / slot / rel).write_text("changed\n")
    (project / slot / test).write_text("# changed\n")
    commit(project / slot)
    assert run_test(project, **({"repo": repo} if repo else {}))["ok"]


def test_close_removes_the_worktree_and_keeps_the_branch(wt):
    deliver(wt)
    branch = meta(wt)["branch"]
    out = ops.close_task(wt / "tasks", wt, "1")
    assert out["status"] == "done" and "worktree" not in out and "worktree" not in meta(wt)
    assert out["worktree_removed"] == [{"root": "web", "slot": "worktrees/web-1"}]
    assert not (wt / "worktrees/web-1").exists()
    assert git_out(wt / "web", "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
    assert "web-1" not in git_out(wt / "web", "worktree", "list")


def test_close_refuses_a_dirty_slot_and_keeps_it(wt):
    deliver(wt)
    (wt / "worktrees/web-1/src/app.py").write_text("dirty\n")
    with pytest.raises(TaskError, match="uncommitted"):
        ops.close_task(wt / "tasks", wt, "1")
    assert meta(wt)["status"] == "in_progress" and meta(wt)["worktree"] == {"web": "worktrees/web-1"}
    assert (wt / "worktrees/web-1").is_dir()


def test_close_refuses_dirt_outside_the_parts_and_writes_nothing(mono_wt):
    deliver(mono_wt, rel="web/src/a.py", test="web/tests/test_a.py", slot="worktrees/mono-1", repo="web")
    (mono_wt / "worktrees/mono-1/stray.txt").write_text("outside every part\n")
    with pytest.raises(TaskError, match="worktree remove worktrees/mono-1 failed"):
        ops.close_task(mono_wt / "tasks", mono_wt, "1")
    assert meta(mono_wt)["status"] == "in_progress" and meta(mono_wt)["worktree"] == {"mono": "worktrees/mono-1"}
    assert (mono_wt / "worktrees/mono-1/stray.txt").exists()


def test_close_with_a_slot_deleted_by_hand(wt):
    deliver(wt)
    shutil.rmtree(wt / "worktrees/web-1")
    out = ops.close_task(wt / "tasks", wt, "1")
    assert out["status"] == "done"
    assert out["worktree_removed"] == [{"root": "web", "slot": "worktrees/web-1", "missing": True}]


def test_abandon_keeps_the_slot(wt):
    ops.update_task(wt / "tasks", wt, "1", status="abandoned")
    assert meta(wt)["worktree"] == {"web": "worktrees/web-1"} and (wt / "worktrees/web-1").is_dir()


# --- update never orphans a slot -----------------------------------------------------------------------------------

@pytest.fixture
def two(tmp_path):
    """Repo web (worktrees: 2) and api; task 0001 on both, web in slot worktrees/web-1."""
    write_cfg(tmp_path, [{"name": "web", "path": "web", "worktrees": 2}, {"name": "api", "path": "api"}])
    git_repo(tmp_path / "web", {"a": "a\n"})
    git_repo(tmp_path / "api", {"b": "b\n"})
    new(tmp_path, repos=["web", "api"])
    add(tmp_path)
    return tmp_path


@pytest.mark.parametrize("change", [{"repos": ["api"]}, {"branch": "feature/other"}])
def test_update_refuses_a_change_that_orphans_the_slot(two, change):
    with pytest.raises(TaskError, match=r"has worktree worktrees/web-1 on web: .*tasks.py worktree remove 0001 first"):
        ops.update_task(two / "tasks", two, "1", **change)
    assert meta(two)["repos"] == ["web", "api"] and meta(two)["worktree"] == {"web": "worktrees/web-1"}


def test_update_keeping_the_slot_root_passes(two):
    ops.update_task(two / "tasks", two, "1", repos=["web"], branch=meta(two)["branch"])
    assert meta(two)["repos"] == ["web"] and store.read_meta(store.find_task(two / "tasks", "1"))["worktree"]
