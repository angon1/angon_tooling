"""Map eval (task #0091), the stale-map variant of `map_locate`: before the run, SETUP renames `handle` to `dispatch`
(api) and `createItem` to `addItem` (web) and commits both, after the maps, the index and the graph were built. The
answer must name the new functions: an answer copied from a stale map fails."""
import _shop
from _shop import consulted_map, repos_clean  # noqa: F401
from map_locate import PROMPT  # noqa: F401  (the same question)

HANDLER = "api/app.py::dispatch"
CLIENT = "web/src/client.ts::addItem"
ARMS = _shop.MAP_ARMS
ALLOWED_TOOLS = _shop.MAP_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
REPORT_ONLY = {"consulted_map"}


def SETUP(workspace):
    _shop.rename(workspace, "api", ("app.py", "tests/test_api.py"), "handle", "dispatch")
    _shop.rename(workspace, "web", ("src/client.ts",), "createItem", "addItem")


def handler_found(run):
    return _shop.answer_is(run, "HANDLER", HANDLER)


def client_found(run):
    return _shop.answer_is(run, "CLIENT", CLIENT)


CHECKS = [handler_found, client_found, repos_clean, consulted_map]
