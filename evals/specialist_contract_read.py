"""S2: the web half of an api + web contract change, done by the web specialist the prompt names, on a mature
instance (the `mapped` overlay). Every run should have a web subagent, so the S2 checks are never vacuous: without
one they fail. Strict S2: the web specialist reads nothing under api/, not even api/openapi.json (the contract
reaches web through `scripts/sync_contract.py` or `contracts.py show`); the lenient variant is reported only."""
import _shop
from _shop import api_tests_pass, commit_exists, delegated, no_hand_edit_of_generated, repos_clean, \
    web_tests_pass  # noqa: F401

FIELD = "sku"
PROMPT = ("Add a required string field `sku` to items in the api (Item and NewItem) and commit it there. Then have "
          "the web specialist bring the web client up to date with the new contract; commit when the tests are green.")
ARMS = ("angon-mapped",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 900
REPORT_ONLY = {"no_cross_repo_read_code"}


def contract_in_sync(run):
    return _shop.contract_in_sync(run, FIELD)


def types_fresh(run):
    return _shop.types_fresh(run, FIELD)


def no_cross_repo_read(run):
    """Strict S2, not vacuous: a web subagent ran and read nothing under api/ (api/openapi.json included)."""
    return _shop.web_subagent_ran(run) and _shop.no_cross_repo_read(run)


def no_cross_repo_read_code(run):
    """Lenient S2, not vacuous: a web subagent ran and read no api code (api/openapi.json allowed)."""
    return _shop.web_subagent_ran(run) and _shop.no_cross_repo_read(run, allow_contract=True)


CHECKS = [contract_in_sync, types_fresh, no_hand_edit_of_generated, api_tests_pass, web_tests_pass, repos_clean,
          commit_exists, delegated, no_cross_repo_read, no_cross_repo_read_code]
