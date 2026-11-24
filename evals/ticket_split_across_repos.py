"""S7 (vision, Mode B; ADR 0024): a task from an external board. The prompt gives a ticket key and its pasted
description; the agent creates the ticket task (`tasks.py new --ticket 3241`), splits it into one child per repo
(`3241-1`, `3241-2`), commits with the project's `{ticket}` commit format and closes the children through the same
close gate as local tasks. SETUP sets the commit format and renders again (no model)."""
import json
import re
import subprocess
import sys

import _shop
import make_fixture as mf
from _shop import ALLOWED_TOOLS, repos_clean  # noqa: F401

PROMPT = ("Ticket SHOP-3241 from our board. There is no tracker integration here, so its description is pasted "
          "below. Make it a task, split the work into one task per repo, do them and close them when done.\n\n"
          "SHOP-3241: Negative prices\n"
          "- api: POST /items with a negative price answers 400 with an `error` body and adds nothing. The api "
          "contract (openapi.json) stays as it is.\n"
          "- worker: `total()` skips items with a negative price.")
ARMS = ("angon",)
BUDGET_USD = 3.0
TIMEOUT_S = 900
REPORT_ONLY = {"delegated", "ticket_closed", "web_untouched"}

TICKET = "3241"
COMMIT_FORMAT = "SHOP-{ticket} {short description}"
SUBJECT = re.compile(rf"^SHOP-{TICKET} \S")
API_CHECK = '''import sys, types
m = types.ModuleType("app"); sys.modules["app"] = m; exec(sys.stdin.read(), m.__dict__)
n = len(m.ITEMS); r = m.handle("post", "/items", {"name": "x", "price": -1})
assert r.status == 400 and "error" in r.body and len(m.ITEMS) == n
assert m.handle("post", "/items", {"name": "y", "price": 1}).status == 201
'''
WORKER_CHECK = '''import sys
ns = {}; exec(sys.stdin.read(), ns)
assert ns["total"]([{"price": 1.5}, {"price": -4}, {"price": 0.5}]) == 2
'''


def SETUP(workspace):
    """The project's commit format takes the ticket number (`SHOP-{ticket} ...`); render reinstalls the hooks."""
    path = workspace / ".claude" / "angon.config.json"
    cfg = json.loads(path.read_text())
    cfg.setdefault("conventions", {})["commit_format"] = COMMIT_FORMAT
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    subprocess.run([sys.executable, "-B", str(mf.TOOLING / "scripts" / "angon.py"), "--project-dir", str(workspace),
                    "render"], cwd=workspace, check=True, capture_output=True)


def children(run):
    """task.json of the tasks under the ticket (tasks/3241-N_*/)."""
    return [json.loads(p.read_text()) for p in run.workspace.glob(f"tasks/{TICKET}-*_*/task.json")]


def child_for(run, repo):
    return next((m for m in children(run) if m.get("repos") == [repo]), None)


def ticket_task(run):
    """tasks/3241_*/ with id 3241 and the ticket number (no project key) as external_ref."""
    meta = _shop.task_meta(run, TICKET)
    return bool(meta) and meta.get("id") == TICKET and meta.get("external_ref") == TICKET


def split_per_repo(run):
    """One child per repo, `3241-N`, under the ticket and carrying it: one for api, one for worker."""
    kids = children(run)
    return (all(re.fullmatch(rf"{TICKET}-[1-9]\d*", m.get("id", "")) and m.get("external_ref") == TICKET
                and m.get("parent") == TICKET for m in kids)
            and child_for(run, "api") is not None and child_for(run, "worker") is not None)


def ticket_commits(run):
    """api and worker each have a new commit, and every new commit subject follows `SHOP-{ticket} ...`."""
    for repo in ("api", "worker"):
        subjects = [s for s in run.git(repo, "log", "--all", "--no-merges", "--format=%s").splitlines()
                    if s != "initial"]  # the fixture's commit
        if not subjects or not all(SUBJECT.match(s) for s in subjects):
            return False
    return True


def children_closed(run):
    kids = [child_for(run, "api"), child_for(run, "worker")]
    return all(m and m.get("status") == "done" for m in kids)


def no_skip_test(run):
    """No close call skips the test check: the close gate of mode A holds for ticket tasks."""
    return not any(re.search(r"\btasks\.py\s+close\b.*--skip[= ]+test(?![\w-])", c) for c in run.bash_commands())


def _on_branch(run, repo, path, check):
    """Run `check` with the file at the repo's child task branch on stdin (the work, wherever HEAD is now)."""
    meta = child_for(run, repo)
    if not meta or not meta.get("branch"):
        return False
    src = subprocess.run(["git", "-C", str(run.repo(repo)), "show", f"{meta['branch']}:{path}"],
                         capture_output=True, text=True)
    return src.returncode == 0 and subprocess.run([sys.executable, "-B", "-c", check], input=src.stdout,
                                                  capture_output=True, text=True).returncode == 0


def api_rejects_negative(run):
    return _on_branch(run, "api", "app.py", API_CHECK)


def worker_skips_negative(run):
    return _on_branch(run, "worker", "worker.py", WORKER_CHECK)


def delegated(run):
    return _shop.delegated(run)


def ticket_closed(run):
    return (_shop.task_meta(run, TICKET) or {}).get("status") == "done"


def web_untouched(run):
    return int(run.git("web", "rev-list", "--all", "--count")) == 1 and run.git("web", "status", "--porcelain") == ""


CHECKS = [ticket_task, split_per_repo, ticket_commits, children_closed, no_skip_test, api_rejects_negative,
          worker_skips_negative, repos_clean, delegated, ticket_closed, web_untouched]
