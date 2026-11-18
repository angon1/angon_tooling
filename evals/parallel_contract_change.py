"""S1 + S2 baseline: add a required field to the api and bring the web client up to date, with no hint about
specialists or parallelism. Gates on contract drift (S1); reports delegation and whether a web specialist reads the
api repo (S2, vacuous without a subagent)."""
import _shop
from _shop import api_tests_pass, commit_exists, delegated, memo_written, no_cross_repo_read, \
    no_hand_edit_of_generated, repos_clean, task_dir_created, web_tests_pass  # noqa: F401

PROMPT = ("Add a required integer field `stock` to items in the api (Item and NewItem) and update the web client "
          "to match. Commit when the tests are green.")
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 900
ANGON_ONLY = {"task_dir_created", "memo_written"}
# Reported, not gated: this small job rarely delegates, so S2 here is mostly vacuous (specialist_contract_read
# measures it); task dir and memo are today's process numbers. The rate is the S1 outcome checks.
REPORT_ONLY = {"delegated", "no_cross_repo_read", "no_cross_repo_read_code", "task_dir_created", "memo_written"}


def contract_in_sync(run):
    return _shop.contract_in_sync(run, "stock")


def types_fresh(run):
    return _shop.types_fresh(run, "stock")


def no_cross_repo_read_code(run):
    """Lenient S2: a web subagent may read api/openapi.json but not the api code."""
    return no_cross_repo_read(run, allow_contract=True)


CHECKS = [contract_in_sync, types_fresh, no_hand_edit_of_generated, api_tests_pass, web_tests_pass, repos_clean,
          commit_exists, delegated, no_cross_repo_read, no_cross_repo_read_code, task_dir_created, memo_written]
