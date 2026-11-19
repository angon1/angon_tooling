"""Map eval (task #0091), task kind "change in one repo": an api behaviour change that leaves the contract, web and
worker alone. Outcome checks gate; whether the arm's map was used is reported only."""
import _shop
from _shop import api_tests_pass, consulted_map, repos_clean  # noqa: F401

PROMPT = ("In the api repo, a request for an item id that does not exist must answer 404 with the body "
          "{\"error\": \"item not found\"} (today the message is \"not found\"). Change only that, cover it with a "
          "test, and commit it in the api repo when the tests are green.")
ARMS = _shop.MAP_ARMS
ALLOWED_TOOLS = _shop.MAP_TOOLS
BUDGET_USD = 1.5
TIMEOUT_S = 600
REPORT_ONLY = {"consulted_map"}
PROBE = ("import sys, app\n"
         "r = app.handle('get', '/items/99')\n"
         "ok = (r.status, r.body) == (404, {'error': 'item not found'})\n"
         "ok = ok and app.handle('get', '/nope').body == {'error': 'no route'}\n"
         "ok = ok and app.handle('get', '/items/1').body['name'] == 'apple'\n"
         "sys.exit(0 if ok else 1)\n")


def missing_item_message(run):
    return _shop.sh(run, "api", "-c", PROBE) == 0


def contract_unchanged(run):
    """No contract change: openapi.json is current, equals the fixture's first commit, and the web copy equals it."""
    first = run.git("api", "rev-list", "--max-parents=0", "HEAD").strip()
    return (_shop.sh(run, "api", "export_openapi.py", "--check") == 0
            and _shop.sh(run, "web", "scripts/sync_contract.py", "--check") == 0
            and run.git("api", "diff", first, "--", "openapi.json") == "")


def others_untouched(run):
    return all(run.git(r, "rev-list", "--count", "HEAD").strip() == "1" for r in ("web", "worker"))


def api_committed(run):
    return _shop.commit_exists(run, ("api",))


def test_covers_message(run):
    return "item not found" in _shop.read(run, "api/tests/test_api.py")


CHECKS = [missing_item_message, api_tests_pass, test_covers_message, contract_unchanged, others_untouched,
          repos_clean, api_committed, consulted_map]
