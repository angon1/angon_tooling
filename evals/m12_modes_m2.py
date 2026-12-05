"""M12 Layer B, mode M2 (task #0279): multirepo, one agent per repo, no worktrees. The shop as it is; SETUP plans
0001 (api) and 0002 (worker). The agent starts both as a parallel set: one specialist per repo, each on its task
branch in the repo itself, reports captured, both closed. Solo, no timing."""
import _shop
import _team

PROMPT = "/angon-new-task 0001 0002"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 1800
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " Close each task when its tests pass."
REPORT_ONLY = {"two_specialists", "parallel"}


def SETUP(workspace):
    _team.plan_tasks(workspace, "find", "count")


def both_done(run):
    return _team.done(run, 1, 2)


def no_worktrees(run):
    """No slot was made: no worktrees/ dir and no `tasks.py worktree add` call."""
    return not (run.workspace / "worktrees").exists() and not _team.tasks_calls(run, r"worktree\s+add")


def branch_commits(run):
    return _team.branch_commits(run, "api", 1) and _team.branch_commits(run, "worker", 2)


def reports_captured(run):
    return _team.reports_captured(run, {1: "api", 2: "worker"})


def repos_clean(run):
    return all(run.git(name, "status", "--porcelain") == "" for name in ("api", "worker"))


two_specialists, parallel = _team.two_specialists, _team.parallel

CHECKS = [both_done, no_worktrees, branch_commits, reports_captured, repos_clean, two_specialists, parallel]
