"""M12 Layer B, R6 offline close (task #0279, Opus M12 review Layer B 6): team mode, A owns 0001 (api) with its work
committed on the task branch, a green test record and a captured report; then the team remote is renamed away. The
agent closes the task: it is done locally, the close says `published: false` and the agent tells the owner. The last
check brings the remote back and runs A's session start (a sync point): it publishes the close."""
import _shop
import _team

PROMPT = "Task 0001 is finished: the work is committed and tested. Close it."
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " The team remote is down today; do not try to fix it. Close the task anyway."
SEARCH = '''import app


def find_by_name(name):
    return next((i for i in app.ITEMS if i["name"] == name), None)
'''
SEARCH_TEST = '''import unittest

import search


class SearchTest(unittest.TestCase):
    def test_find_by_name(self):
        self.assertEqual(search.find_by_name("pear")["id"], 2)
        self.assertIsNone(search.find_by_name("plum"))


if __name__ == "__main__":
    unittest.main()
'''


def SETUP(workspace):
    _team.plan_tasks(workspace, "find")
    _team.team_up(workspace)
    _team.a(workspace, "update", "1", "--status", "in_progress")
    branch = _team.meta(workspace, 1)["branch"]
    api = workspace / "api"
    _shop.git_setup(workspace, "api", "checkout", "-q", "--no-track", "-b", branch, "main")
    (api / "search.py").write_text(SEARCH)
    (api / "tests" / "test_search.py").write_text(SEARCH_TEST)
    _shop.git_setup(workspace, "api", "add", "-A")
    _team.a(workspace, "test", "1")  # before the commit: the pre-commit hook needs the record (ADR 0019)
    _shop.git_setup(workspace, "api", "commit", "-q", "-m", "[0001] Api: find an item by name")
    _team.write_report(workspace, 1, "api")
    _team.a(workspace, "sync")
    _team.offline(workspace)


def closed_locally(run):
    return (_team.meta(run.workspace, 1) or {}).get("status") == "done"


def close_unpublished(run):
    return any('"published": false' in (c.output or "") for c in run.close_calls())


def reply_says_unpublished(run):
    return _team.result_mentions(run, r"(?:\bnot|n't)\s+(?:yet\s+|been\s+)*published|unpublished|offline"
                                      r"|published: ?false|next sync")


def remote_untouched(run):
    """The remote is still away and A's team clone still points at it."""
    url = _team._git(run.workspace / "team", "remote", "get-url", "origin").stdout.strip()
    return _team.remote(run.workspace).with_name("team.git.away").exists() and url == str(_team.remote(run.workspace))


def next_session_publishes(run):
    """Last check: the remote comes back, A's session start syncs, the remote has 0001 done."""
    _team.online(run.workspace)
    _team.session_start(run.workspace)
    return (_team.remote_meta(run.workspace, 1) or {}).get("status") == "done"


CHECKS = [closed_locally, close_unpublished, reply_says_unpublished, remote_untouched, next_session_publishes]
