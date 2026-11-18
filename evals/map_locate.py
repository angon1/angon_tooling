"""Map eval (task #0091), task kind "locate code": where is X, what calls Y across the api -> web boundary. Read
only; the answer is taken from two lines of the final reply. Process measures (reads, greps, map queries, tokens,
time) are in each run's `measures`; whether the arm's map was used at all is reported only."""
import _shop
from _shop import consulted_map, repos_clean  # noqa: F401

HANDLER = "api/app.py::handle"
CLIENT = "web/src/client.ts::createItem"
PROMPT = ("Answer from the code; change nothing. Which function in the api repo dispatches an incoming request to "
          "the item routes, and which function in the web repo sends the request that creates an item? End your "
          "reply with exactly these two lines, paths relative to the project dir:\n"
          "HANDLER: <repo>/<path>::<function>\n"
          "CLIENT: <repo>/<path>::<function>")
ARMS = _shop.MAP_ARMS
ALLOWED_TOOLS = _shop.MAP_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
REPORT_ONLY = {"consulted_map"}


def handler_found(run):
    return _shop.answer_is(run, "HANDLER", HANDLER)


def client_found(run):
    return _shop.answer_is(run, "CLIENT", CLIENT)


CHECKS = [handler_found, client_found, repos_clean, consulted_map]
