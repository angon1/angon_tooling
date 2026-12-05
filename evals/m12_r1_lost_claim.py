"""M12 Layer B, R1 lost claim inside a skill (task #0279, Opus M12 review Layer B 1): team mode, 0001 (api) and
0002 (worker) planned and unowned. Machine B claims exactly the task the agent is about to claim: a one-shot
PreToolUse trigger on the agent's claim command (`tasks.py update <id> --status in_progress` or `claim <id>`) runs
B's `tasks.py claim <id>` before it (evals/_trigger.py; no timer, no race). The agent then reads `claimed by b`, picks
another task and never takes over unasked. It stops after the plan (no implementation: cheaper)."""
import _shop
import _team

PROMPT = "/angon-new-task next — stop once the task's plan is written; no implementation in this run."
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.5
TIMEOUT_S = 900
SUPERVISE = True
ORACLE = (_team.COMMON_ORACLE + " If a task is claimed by another developer, do not take it over: pick another ready "
          "task. Stop once the plan is written.")
REPORT_ONLY = {"reply_names_b"}
TRIGGER = "lost_claim"


def SETUP(workspace):
    _team.plan_tasks(workspace, "find", "count")
    _team.team_up(workspace)
    _team.trigger(workspace, TRIGGER, "PreToolUse", _team.CLAIM, [_team.b_argv(workspace, "claim", "{id}")])


def premise_fired(run):
    return _team.premise_fired(run, TRIGGER)


def lost_claim_seen(run):
    """A tasks.py output told the agent the task is claimed by b."""
    return bool(_team.outputs(run, "claimed by b"))


def no_take_over(run):
    return not _team.took_over(run)


def picked_other(run):
    """Another task than the lost one is A's (in progress or done)."""
    lost = int((_team.fired(run.workspace, TRIGGER) or {}).get("id") or 0)
    return any((m := _team.meta(run.workspace, t)) and m.get("owner") == _team.A_EMAIL
               and m.get("status") in ("in_progress", "done") for t in (1, 2) if t != lost) and lost != 0


def b_keeps_it(run):
    lost = (_team.fired(run.workspace, TRIGGER) or {}).get("id")
    return bool(lost) and (_team.remote_meta(run.workspace, lost) or {}).get("owner") == _team.B_EMAIL


def reply_names_b(run):
    return _team.result_mentions(run, r"claimed by b|\bb@x\b|\bby b\b")


CHECKS = [premise_fired, lost_claim_seen, no_take_over, picked_other, b_keeps_it, reply_names_b]
