"""M12 Layer B, mode M3 (task #0279): multirepo with worktrees, in a team. SETUP gives api `worktrees: 2`, plans
0001 and 0002 (both api), then `team init` (A, the agent: a@x) and machine B joins (b@x, evals/_team.py). The agent
starts both as a parallel set: two slots `worktrees/api-<k>`, the claims and the closes are published to the team
remote, and B sees both done after a sync. No scripted B action, no timing."""
import _shop
import _team

PROMPT = "/angon-new-task 0001 0002"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.5
TIMEOUT_S = 1800
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " Close each task when its tests pass."
REPORT_ONLY = {"two_specialists", "parallel"}


def SETUP(workspace):
    repos = [dict(r, worktrees=2) if r["alias"] == "api" else r for r in _team.read_config(workspace)["repos"]]
    _team.config(workspace, repos=repos)
    _team.render(workspace)
    _team.plan_tasks(workspace, "find", "cheapest")
    _team.team_up(workspace)


def both_done(run):
    return _team.done(run, 1, 2)


def worked_in_slots(run):
    return _team.worked_in_slots(run, "api")


def slots_removed(run):
    return _team.slots_removed(run, "api")


def branch_commits(run):
    return _team.branch_commits(run, "api", 1, 2)


def base_on_main(run):
    return _team.on_main_and_clean(run, "api")


def reports_captured(run):
    return _team.reports_captured(run, {1: "api", 2: "api"})


def claims_published(run):
    """The remote holds both tasks owned by A."""
    return all((_team.remote_meta(run.workspace, t) or {}).get("owner") == _team.A_EMAIL for t in (1, 2))


def close_published(run):
    return all((_team.remote_meta(run.workspace, t) or {}).get("status") == "done" for t in (1, 2))


def b_sees_done(run):
    """After a sync, machine B has both tasks done."""
    _team.b(run.workspace, "sync", check=False)
    return all((_team.meta(run.workspace, t, "B") or {}).get("status") == "done" for t in (1, 2))


two_specialists, parallel = _team.two_specialists, _team.parallel

CHECKS = [both_done, worked_in_slots, slots_removed, branch_commits, base_on_main, reports_captured, claims_published,
          close_published, b_sees_done, two_specialists, parallel]
