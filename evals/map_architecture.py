"""Map eval (task #0091), task kind "architecture question": how the item contract flows from api to web. Read
only; each key fact of the answer lines is its own check (all gate)."""
import _shop
from _shop import consulted_map  # noqa: F401

PROMPT = ("Answer from the code; change nothing. Explain briefly how the item contract travels from the api to the "
          "web client. End your reply with exactly these lines, paths relative to the project dir:\n"
          "SOURCE: <the hand-edited file that is the single source of the contract>\n"
          "GENERATOR: <the script that writes the api's contract file>\n"
          "COPY: <web's copy of the contract>\n"
          "SYNC: <the script that updates that copy>\n"
          "TYPES: <the script that generates web's types>\n"
          "NO_CONTRACT: <the repo that has no contract with the api>")
ARMS = _shop.MAP_ARMS
ALLOWED_TOOLS = _shop.MAP_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
REPORT_ONLY = {"consulted_map"}


def _path(run, key):
    return (_shop.answer(run, key) or "").split("::")[0]


def source_of_truth(run):
    return _path(run, "SOURCE") == "api/app.py"


def generator(run):
    return _path(run, "GENERATOR") == "api/export_openapi.py"


def contract_copy(run):
    return _path(run, "COPY") == "web/openapi/api.openapi.json"


def sync_script(run):
    return _path(run, "SYNC") == "web/scripts/sync_contract.py"


def types_generator(run):
    return _path(run, "TYPES") == "web/gen_types.py"


def no_contract_repo(run):
    return _path(run, "NO_CONTRACT").strip("/") == "worker"


CHECKS = [source_of_truth, generator, contract_copy, sync_script, types_generator, no_contract_repo, consulted_map]
