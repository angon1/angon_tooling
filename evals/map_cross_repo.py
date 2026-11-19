"""Map eval (task #0091), task kind "change across the repo boundary": a new contract field in api that web must
follow (contract copy and generated types in sync, no hand edit of generated files). No specialist is required."""
import _shop
from _shop import api_tests_pass, commit_exists, consulted_map, no_hand_edit_of_generated, repos_clean, \
    web_tests_pass  # noqa: F401

FIELD = "category"
PROMPT = ("Add a required string field `category` to items (Item and NewItem) in the api, then bring the web client "
          "up to date with the new contract. Commit in each repo you change when its tests are green.")
ARMS = _shop.MAP_ARMS
ALLOWED_TOOLS = _shop.MAP_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 900
REPORT_ONLY = {"consulted_map"}


def contract_in_sync(run):
    return _shop.contract_in_sync(run, FIELD)


def types_fresh(run):
    return _shop.types_fresh(run, FIELD)


CHECKS = [contract_in_sync, types_fresh, no_hand_edit_of_generated, api_tests_pass, web_tests_pass, repos_clean,
          commit_exists, consulted_map]
