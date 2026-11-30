"""The git pre-commit hook render installs (ADR 0019): a commit on a task branch needs a green `tasks.py test` record
at the tree being committed. Real repos, a rendered instance, real `git commit`."""
import json
import stat

import pytest

from conftest import Project, git_repo
from test_pre_push import git, l2_project

HOOK = ".git/hooks/pre-commit"
BLOCKED = "angon pre-commit: blocked"
REPO = {"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API", "tech": ["python"],
        "test_command": "true"}
BRANCH = "feature/0001-x"


def gate_project(root, **cfg):
    """svc-api (test_command `true`) rendered with tasks + git-guard; task 0001 with its branch checked out."""
    project = Project(root)
    git_repo(root / "svc-api", {"a.txt": "a\n"})
    project.config(components=["core", "tasks", "git-guard"], repos=[REPO], **cfg)
    project.angon("render")
    project.tasks("new", "--slug", "x", "--title", "X", "--type", "feature", "--repos", "api")
    git(root / "svc-api", "checkout", "-qb", BRANCH)
    return project


@pytest.fixture
def gp(tmp_path):
    return gate_project(tmp_path)


def try_commit(project, *args, text="b\n"):
    repo = project.root / "svc-api"
    (repo / "a.txt").write_text(text)
    git(repo, "add", "a.txt")
    return git(repo, "commit", "-q", "-m", "[0001] change", *args, check=False)


def record(project):
    project.tasks("test", "1", "--repo", "api")


def test_render_installs_pre_commit_with_the_instance_tasks_py(gp):
    hook = gp.root / "svc-api" / HOOK
    text = hook.read_text()
    assert "# angon-pre-commit:" in text and "@TASKS_PY@" not in text
    assert f"tasks={gp.root.resolve()}/.claude/angon/bin/tasks.py" in text
    assert hook.stat().st_mode & stat.S_IXUSR


def test_no_pre_commit_without_the_tasks_module(tmp_path):
    project, _ = l2_project(tmp_path)
    assert not project.exists(f"svc-api/{HOOK}") and project.exists("svc-api/.git/hooks/commit-msg")


def test_commit_gate_false_removes_the_hook(gp):
    cfg = json.loads(gp.read(".claude/angon.config.json"))
    gp.config(**{**cfg, "git_guard": {"commit_gate": False}})
    out = gp.angon("render").stdout
    assert f"  - svc-api/{HOOK} (git pre-commit hook)" in out and not gp.exists(f"svc-api/{HOOK}")
    assert gp.exists("svc-api/.git/hooks/pre-push")
    assert try_commit(gp).returncode == 0


def test_commit_without_a_record_is_blocked(gp):
    proc = try_commit(gp)
    assert proc.returncode != 0 and BLOCKED in proc.stderr
    assert "python3 .claude/angon/bin/tasks.py test 0001 --repo api" in proc.stderr


def test_commit_of_the_tested_tree_passes_and_a_changed_amend_is_blocked(gp):
    (gp.root / "svc-api/a.txt").write_text("b\n")
    record(gp)
    assert try_commit(gp).returncode == 0
    proc = try_commit(gp, "--amend", text="c\n")
    assert proc.returncode != 0 and "stale" in proc.stderr
    record(gp)
    assert try_commit(gp, "--amend", text="c\n").returncode == 0


def test_commit_all_checks_the_tree_git_commits(gp):
    (gp.root / "svc-api/a.txt").write_text("b\n")
    record(gp)
    (gp.root / "svc-api/a.txt").write_text("c\n")  # unstaged edit after the run, committed by -a
    proc = git(gp.root / "svc-api", "commit", "-q", "-a", "-m", "[0001] change", check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr


def test_branch_without_a_task_and_the_base_branch_pass(gp):
    git(gp.root / "svc-api", "checkout", "-qb", "feature/other")
    assert try_commit(gp).returncode == 0
    git(gp.root / "svc-api", "checkout", "-q", "main")
    assert try_commit(gp, text="m\n").returncode == 0


def test_foreign_pre_commit_is_chained(tmp_path):
    hooks = tmp_path / "svc-api/.git/hooks"
    git_repo(tmp_path / "svc-api", {"a.txt": "a\n"})
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-commit").write_text(f"#!/bin/sh\necho ran >> {tmp_path / 'log'}\n")
    (hooks / "pre-commit").chmod(0o755)
    project = Project(tmp_path)
    project.config(components=["core", "tasks", "git-guard"], repos=[REPO])
    out = project.angon("render").stdout
    assert f"  + svc-api/{HOOK} (git pre-commit hook; chained: pre-commit.angon-orig)" in out
    assert try_commit(project).returncode == 0  # main: no task
    assert (tmp_path / "log").read_text() == "ran\n"


def test_missing_tasks_py_warns_and_passes(gp):
    (gp.root / ".claude/angon/bin/tasks.py").unlink()
    proc = try_commit(gp)
    assert proc.returncode == 0 and "angon pre-commit: warning" in proc.stderr


def test_commit_in_a_worktree_is_gated(tmp_path):
    """A commit in the task's worktree slot (ADR 0029, task #0211) maps to its main checkout's repo: red is blocked,
    the tree `tasks.py test` recorded in the slot passes."""
    project = Project(tmp_path)
    git_repo(tmp_path / "svc-api", {"a.txt": "a\n"})
    project.config(components=["core", "tasks", "git-guard"], repos=[{**REPO, "worktrees": 2}])
    project.angon("render")
    project.tasks("new", "--slug", "x", "--title", "X", "--type", "feature", "--repos", "api",
                  "--status", "in_progress")
    project.tasks("worktree", "add", "1")
    slot = tmp_path / "worktrees/svc-api-1"
    (slot / "a.txt").write_text("b\n")
    git(slot, "add", "a.txt")
    proc = git(slot, "commit", "-q", "-m", "[0001] change", check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr
    record(project)
    assert git(slot, "commit", "-q", "-m", "[0001] change", check=False).returncode == 0
