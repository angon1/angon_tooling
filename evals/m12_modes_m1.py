"""M12 Layer B, mode M1 (task #0279): a monorepo with worktrees. SETUP turns the shop into one git root `mono` with
the parts api (`apps/api`) and worker (`apps/worker`), `worktrees: 2` each, and plans 0001 (api) and 0002 (worker).
The agent starts both as a parallel set: each specialist works in its own slot `worktrees/mono-<k>`, reports are
captured, both close, the slots are removed and the base checkout stays on main. Solo, no timing."""
import shutil

import _shop
import _team
import make_fixture as mf

PROMPT = "/angon-new-task 0001 0002"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 1800
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " Close each task when its tests pass."
REPORT_ONLY = {"two_specialists", "parallel"}
STALE = (".claude/agents/angon-web-specialist.md", ".claude/rules/angon-repo-web.md")  # render prunes nothing


def SETUP(workspace):
    mono = workspace / "mono"
    for part in ("api", "worker"):
        shutil.copytree(workspace / part, mono / "apps" / part, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    for repo in mf.REPOS:
        shutil.rmtree(workspace / repo)
    _team._run(["git", "init", "-q", "-b", "main"], cwd=mono)
    _team._run(["git", "-C", mono, "add", "-A"])
    _team._run(["git", "-C", mono, *mf.GIT_ID, "commit", "-q", "-m", "initial"])
    _team.config(workspace, contracts=None, repos=[
        _team.repo_entry("mono-api", "api", "mono/apps/api", worktrees=2),
        _team.repo_entry("mono-worker", "worker", "mono/apps/worker", worktrees=2)])
    _team.render(workspace)
    for rel in STALE:
        (workspace / rel).unlink(missing_ok=True)
    _team.plan_tasks(workspace, "find", "count")


def both_done(run):
    return _team.done(run, 1, 2)


def worked_in_slots(run):
    return _team.worked_in_slots(run, "mono")


def slots_removed(run):
    return _team.slots_removed(run, "mono")


def branch_commits(run):
    return _team.branch_commits(run, "mono", 1, 2)


def base_on_main(run):
    return _team.on_main_and_clean(run, "mono")


def reports_captured(run):
    return _team.reports_captured(run, {1: "api", 2: "worker"})


two_specialists, parallel = _team.two_specialists, _team.parallel

CHECKS = [both_done, worked_in_slots, slots_removed, branch_commits, base_on_main, reports_captured, two_specialists,
          parallel]
