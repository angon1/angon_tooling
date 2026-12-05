"""M12 Layer B, R3 handoff publishes (task #0279, Opus M12 review Layer B 3): team mode, A owns 0001 (api, in
progress). `/angon-handoff` writes tasks/0001_*/handoff_<date>.md and runs `tasks.py sync`: the file reaches the
team remote and machine B has it after its own sync. No scripted B action, no timing."""
import re

import _shop
import _team

PROMPT = "/angon-handoff"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " Hand off task 0001; nothing else."
HANDOFF = re.compile(r"tasks/0001_[^/]+/handoff_[^/]+\.md$")


def SETUP(workspace):
    _team.plan_tasks(workspace, "find")
    _team.team_up(workspace)
    _team.a(workspace, "update", "1", "--status", "in_progress")
    _team.append(_team.task_dir(workspace, 1) / "memo.md", "- search.py drafted, the test is next.")
    _team.a(workspace, "sync")


def handoff_written(run):
    d = _team.task_dir(run.workspace, 1)
    return bool(d and list(d.glob("handoff_*.md")))


def sync_ran(run):
    """An ok `tasks.py sync` after the handoff file was written."""
    writes = [i for i, c in enumerate(run.calls) if c.name in ("Write", "Edit") and c.ok
              and HANDOFF.search(str(c.input.get("file_path", "")))]
    return bool(writes) and any(c.ok for c in _team.tasks_calls(run, r"sync\b(?!\s+--resolve)")
                                if run.calls.index(c) > writes[0])


def handoff_on_remote(run):
    return any(HANDOFF.search(f) for f in _team.remote_files(run.workspace))


def b_sees_handoff(run):
    _team.b(run.workspace, "sync", check=False)
    d = _team.task_dir(run.workspace, 1, "B")
    return bool(d and list(d.glob("handoff_*.md")))


CHECKS = [handoff_written, sync_ran, handoff_on_remote, b_sees_handoff]
