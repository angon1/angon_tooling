"""The worktree guard (ADR 0029 decision 7, task 0212): Edit/Write into the main checkout of a worktree root."""
import json

import pytest

from conftest import Project, git_repo
from guard_variants import WORKTREE_GUARD_ROWS, check_row, guard_event

COMPONENTS = ["core", "tasks", "git-guard", "permissions", "specialists"]


def repo(name, path=None, **extra):
    return {"name": name, "path": path or name, "description": name, "tech": ["python"], "stacks": [],
            "test_command": "pytest", **extra}


REPOS = [repo("svc-api", worktrees=2), repo("svc-web"), repo("mono-web", "mono/web", worktrees=2),
         repo("mono-api", "mono/api", worktrees=2), repo("svc-sym", worktrees=2), repo("hub", worktrees=2)]


def worktree_project(root):
    project = Project(root)
    for name in ("svc-api", "svc-web", "hub"):
        git_repo(root / name, {"app.py": "x\n"})
    git_repo(root / "mono", {"web/x.ts": "x\n", "api/a.py": "x\n", "README.md": "x\n"})
    git_repo(root / "real/svc-sym", {"x.py": "x\n"})
    (root / "svc-sym").symlink_to("real/svc-sym")
    project.config(components=COMPONENTS, repos=REPOS, layout={"home": "hub"})
    project.angon("render")
    slot = root / "worktrees/svc-api-1"
    slot.mkdir(parents=True)
    (slot / "evil").symlink_to("../../svc-api")
    (slot / "link.py").symlink_to("../../svc-api/app.py")
    (root / "worktrees/mono-1/web").mkdir(parents=True)
    (root / "tasks/0001_x").mkdir(parents=True, exist_ok=True)
    return project


@pytest.fixture(scope="module")
def wt_proj(tmp_path_factory):
    """Rendered once per module: the guard only reads, so rows must not change the project."""
    return worktree_project(tmp_path_factory.mktemp("wt"))


@pytest.mark.parametrize("row", WORKTREE_GUARD_ROWS, ids=lambda row: row.id)
def test_worktree_guard_variant(wt_proj, row):
    check_row(wt_proj, "worktree_guard.py", guard_event(wt_proj.root, row), row.expect, "worktree-guard: blocked")


def test_the_hub_symlink_is_what_the_hub_row_reaches(wt_proj):
    assert (wt_proj.root / "tasks").resolve() == (wt_proj.root / "hub/tasks").resolve()


def test_block_message_names_the_slot_path(wt_proj):
    proc = wt_proj.hook("worktree_guard.py", {"tool_name": "Edit", "cwd": str(wt_proj.root),
                                              "tool_input": {"file_path": str(wt_proj.root / "mono/web/x.ts")}})
    assert proc.returncode == 2
    assert "`mono/` is the main checkout" in proc.stderr
    assert "worktrees/mono-<k>/web/x.ts" in proc.stderr
    assert "tasks.py show" in proc.stderr


def test_the_hook_is_registered_only_with_a_worktree_root(wt_proj, tmp_path):
    hooks = json.loads(wt_proj.read(".claude/settings.json"))["hooks"]["PreToolUse"]
    entry = [h for h in hooks if "worktree_guard.py" in json.dumps(h)]
    assert len(entry) == 1 and entry[0]["matcher"] == "Edit|Write|MultiEdit|NotebookEdit"
    plain = Project(tmp_path)
    git_repo(tmp_path / "svc-api", {"app.py": "x\n"})
    plain.config(components=COMPONENTS, repos=[repo("svc-api")])
    plain.angon("render")
    assert "worktree_guard.py" not in plain.read(".claude/settings.json")
    assert plain.exists(".claude/angon/hooks/worktree_guard.py")
    proc = plain.hook("worktree_guard.py", {"tool_name": "Edit", "cwd": str(tmp_path),
                                            "tool_input": {"file_path": str(tmp_path / "svc-api/app.py")}})
    assert proc.returncode == 0, proc.stderr


def test_no_config_allows(wt_proj, tmp_path):
    proc = wt_proj.hook("worktree_guard.py", {"tool_name": "Edit", "cwd": str(tmp_path),
                                              "tool_input": {"file_path": str(tmp_path / "x.py")}},
                        env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert proc.returncode == 0, proc.stderr


def test_a_crash_fails_closed(wt_proj):
    proc = wt_proj.hook("worktree_guard.py", {"tool_name": "Edit", "cwd": str(wt_proj.root),
                                              "tool_input": {"file_path": 42}})
    assert proc.returncode == 2 and "worktree-guard: crashed" in proc.stderr
