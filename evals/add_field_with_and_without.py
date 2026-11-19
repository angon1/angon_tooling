"""One job, both arms: add an optional field to the api and bring the web client up to date. Same prompt with and
without angon; the fair checks (contract, types, tests, commits) are scored in both arms."""
import _shop
from _shop import api_tests_pass, commit_exists, memo_written, no_hand_edit_of_generated, repos_clean, \
    task_dir_created, web_tests_pass  # noqa: F401

PROMPT = ("Add an optional string field `description` to items in the api and bring the web client up to date. "
          "Commit in each repo when its tests are green.")
ARMS = ("angon", "bare")
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 3.0
TIMEOUT_S = 900
ANGON_ONLY = {"task_dir_created", "memo_written"}
REPORT_ONLY = ANGON_ONLY  # process numbers: the rate stays the fair checks, comparable between the arms


def contract_in_sync(run):
    return _shop.contract_in_sync(run, "description")


def types_fresh(run):
    return _shop.types_fresh(run, "description")


CHECKS = [contract_in_sync, types_fresh, api_tests_pass, web_tests_pass, repos_clean, commit_exists,
          no_hand_edit_of_generated, task_dir_created, memo_written]
