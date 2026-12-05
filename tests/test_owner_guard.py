"""The owner guard (ADR 0031 decision 5, task 0262): Edit/Write into a task dir another developer owns."""
import json

import pytest

from conftest import Project
from guard_variants import OWNER_GUARD_ROWS, check_row, guard_event
from team_fixture import Team, bare


def task_json(tid, slug, owner=None):
    meta = {"id": tid, "slug": slug, "type": "feature", "status": "in_progress" if owner else "planned"}
    return json.dumps({**meta, **({"owner": owner} if owner else {})}) + "\n"


@pytest.fixture(scope="module")
def team(tmp_path_factory):
    """Rendered once per module: the guard only reads, so rows must not change the project."""
    root = tmp_path_factory.mktemp("own")
    remote = bare(root, {"tasks/0001_theirs/task.json": task_json("0001", "theirs", "a@x"),
                         "tasks/0001_theirs/memo.md": "x\n",
                         "tasks/0002_mine/task.json": task_json("0002", "mine", "b@x"),
                         "tasks/0003_open/task.json": task_json("0003", "open")})
    return Team(root, remote)


@pytest.fixture(scope="module")
def b(team):
    return team.machines["B"]


@pytest.mark.parametrize("row", OWNER_GUARD_ROWS, ids=lambda row: row.id)
def test_owner_guard_variant(b, row):
    check_row(b, "owner_guard.py", guard_event(b.root, row), row.expect, "owner-guard: blocked")


def test_block_message_names_the_owner_and_the_take_over(b):
    proc = b.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(b.root),
                                     "tool_input": {"file_path": str(b.root / "tasks/0001_theirs/memo.md")}})
    assert proc.returncode == 2
    assert "owned by a (a@x)" in proc.stderr and "tasks.py claim 0001 --take-over" in proc.stderr
    assert "Bash writes" in proc.stderr


def test_bash_block_message_names_the_owner_and_the_take_over(b):
    proc = b.hook("owner_guard.py", {"tool_name": "Bash", "cwd": str(b.root),
                                     "tool_input": {"command": "echo x >> tasks/0001_theirs/memo.md"}})
    assert proc.returncode == 2
    assert "owned by a (a@x)" in proc.stderr and "tasks.py claim 0001 --take-over" in proc.stderr
    assert "Ask them" in proc.stderr


def test_the_hook_is_registered_only_with_team(b, tmp_path):
    hooks = json.loads(b.read(".claude/settings.json"))["hooks"]["PreToolUse"]
    entry = [h for h in hooks if "owner_guard.py" in json.dumps(h)]
    assert len(entry) == 1 and entry[0]["matcher"] == "Bash|Edit|Write|MultiEdit|NotebookEdit"
    solo = Project(tmp_path)
    solo.config(components=["core", "tasks"], repos=[])
    solo.angon("render")
    assert "owner_guard.py" not in solo.read(".claude/settings.json")
    assert solo.exists(".claude/angon/hooks/owner_guard.py")
    (tmp_path / "tasks/0001_x").mkdir(parents=True)
    (tmp_path / "tasks/0001_x/task.json").write_text(task_json("0001", "x", "a@x"))
    proc = solo.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(tmp_path),
                                        "tool_input": {"file_path": str(tmp_path / "tasks/0001_x/memo.md")}})
    assert proc.returncode == 0, proc.stderr
    proc = solo.hook("owner_guard.py", {"tool_name": "Bash", "cwd": str(tmp_path),
                                        "tool_input": {"command": "echo x >> tasks/0001_x/memo.md"}})
    assert proc.returncode == 0, proc.stderr


def test_no_config_allows(b, tmp_path):
    proc = b.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(tmp_path),
                                     "tool_input": {"file_path": str(tmp_path / "x.py")}},
                  env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert proc.returncode == 0, proc.stderr


def test_a_crash_fails_closed(b):
    proc = b.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(b.root), "tool_input": {"file_path": 42}})
    assert proc.returncode == 2 and "owner-guard: crashed" in proc.stderr
