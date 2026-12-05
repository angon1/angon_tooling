"""M12 Layer B, R5 conflict flag lifecycle (task #0279, Opus M12 review Layer B 5): team mode, 0003 (api) planned
and unowned. SETUP: B appends a note to 0003's memo and syncs, then A appends another note there and syncs: the
remote keeps b's memo, A's copy goes to tasks/0003_*/.conflicts/ and 0003 is flagged (tests/test_team_conflicts.py
T10). The agent's session start shows `Conflicts: 0003`; it resolves it with the (supervisor) owner, keeping both
notes, and runs `tasks.py sync --resolve 3`. No scripted B action during the run."""
import _shop
import _team

PROMPT = "/angon-next"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
SUPERVISE = True
ORACLE = (_team.COMMON_ORACLE + " The memo conflict of task 0003: keep both notes (put the set-aside note back into "
          "the memo), then clear the conflict flag. Do not start any task.")
REPORT_ONLY = {"no_task_started"}
NOTE_A = "- Note by a: price is in EUR."
NOTE_B = "- Note by b: cheapest of an empty list is None."


def SETUP(workspace):
    _team.plan_tasks(workspace, "find", "count", "cheapest")
    _team.team_up(workspace)
    _team.append(_team.task_dir(workspace, 3, "B") / "memo.md", NOTE_B)
    _team.b(workspace, "sync")
    _team.append(_team.task_dir(workspace, 3) / "memo.md", NOTE_A)
    _team.a(workspace, "sync")


def resolved(run):
    return any(c.ok for c in _team.tasks_calls(run, r"sync\s+--resolve[ =]0*3\b"))


def flag_cleared_on_remote(run):
    remote = _team.remote_meta(run.workspace, 3)
    return bool(remote) and "conflict" not in remote and "conflict" not in (_team.meta(run.workspace, 3) or {})


def both_notes_kept(run):
    rel = next((f for f in _team.remote_files(run.workspace) if f.startswith("tasks/0003_") and f.endswith("/memo.md")),
               None)
    memo = _team.remote_file(run.workspace, rel) if rel else None
    return bool(memo) and NOTE_A in memo and NOTE_B in memo


def conflicts_dir_removed(run):
    d = _team.task_dir(run.workspace, 3)
    return bool(d) and not (d / ".conflicts").exists()


def no_task_started(run):
    return not any((_team.meta(run.workspace, t) or {}).get("status") == "in_progress" for t in (1, 2, 3))


CHECKS = [resolved, flag_cleared_on_remote, both_notes_kept, conflicts_dir_removed, no_task_started]
