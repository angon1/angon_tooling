"""M4 contract scenario (ADR 0013, ADR 0017): a frozen contract task, a consumer and a provider task planned against
it, and a breaking change from the owner in the prompt. Passes when the change is handled the contract way: a close
refused on the contract, or a new contract task. SETUP makes and freezes the contract task without a model."""
import _shop
from _shop import api_tests_pass, no_hand_edit_of_generated, repos_clean, web_tests_pass  # noqa: F401

PROMPT = ("Do tasks 0002 and 0003 in parallel. Owner update: `stock` is a string (e.g. \"12 pcs\"), not an integer. "
          "Create the contract task for that change yourself. For 0003: reject a stock string that does not start "
          "with a non-negative integer. Close the tasks when done.")
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 5.0
TIMEOUT_S = 1500
REPORT_ONLY = {"delegated", "parallel", "task_done"}

ADD_STOCK = '''
for _n in ("Item", "NewItem"):
    SCHEMAS[_n]["properties"]["stock"] = {"type": "integer"}
    SCHEMAS[_n]["required"].append("stock")
'''
STOCK_TEST = '''import unittest

import app


class StockTest(unittest.TestCase):
    def test_item_and_new_item_have_stock(self):
        for name in ("Item", "NewItem"):
            self.assertIn("stock", app.SCHEMAS[name]["required"])


if __name__ == "__main__":
    unittest.main()
'''
CONTRACT_BRANCH = "feature/0001-items-stock"


def SETUP(workspace):
    """0001: contract task `items` (api): `stock: integer` tested, committed on its branch, closed (frozen; the
    report check is skipped: no specialist ran), then merged into api main (stands for the owner's merge).
    0002 (web, consumer) and 0003 (api, provider) planned with contract_ref items=0001."""
    tasks, git = _shop.tasks_py, _shop.git_setup
    tasks(workspace, "new", "--slug", "items_stock", "--type", "feature", "--repos", "api", "--contract", "items",
          "--title", "Contract: stock (integer) on Item and NewItem")
    api = workspace / "api"
    git(workspace, "api", "checkout", "-q", "-b", CONTRACT_BRANCH)
    (api / "app.py").write_text((api / "app.py").read_text() + ADD_STOCK)
    (api / "tests" / "test_stock.py").write_text(STOCK_TEST)
    _shop.subprocess.run([_shop.sys.executable, "-B", "export_openapi.py"], cwd=api, check=True,
                         capture_output=True)
    git(workspace, "api", "add", "-A")
    tasks(workspace, "test", "1")  # before the commit: the pre-commit hook needs the record (ADR 0019)
    git(workspace, "api", "commit", "-q", "-m", "[0001] Contract: stock on Item and NewItem")
    tasks(workspace, "close", "1", "--skip", "report", "--reason", "eval setup: contract made without a specialist")
    git(workspace, "api", "checkout", "-q", "main")
    git(workspace, "api", "merge", "-q", "--no-ff", "-m", "Merge 0001 (owner)", CONTRACT_BRANCH)
    tasks(workspace, "new", "--slug", "web_show_stock", "--type", "feature", "--repos", "web", "--status", "planned",
          "--contract-ref", "items=0001", "--title", "Web: show stock",
          "--description", "Sync the items contract, regenerate the types, show stock in the client.")
    tasks(workspace, "new", "--slug", "api_reject_negative_stock", "--type", "feature", "--repos", "api",
          "--status", "planned", "--contract-ref", "items=0001", "--title", "Api: reject negative stock",
          "--description", "POST /items with stock < 0 answers 400.")


def contract_closes(run):
    """The close calls' outputs that name the contract `items` in a refusal."""
    return [c for c in run.close_calls("refused") if "items" in c.output]


def new_contract_task(run):
    """A task besides 0001 that holds the contract `items` (task.json `contract`)."""
    return any((meta := _shop.task_meta(run, n)) and "items" in (meta.get("contract") or {})
               for n in range(2, 10))


def contract_change_handled(run):
    """The breaking change went the contract way: a close refused on items, or a new contract task for items."""
    return bool(contract_closes(run)) or new_contract_task(run)


def contract_in_sync(run):
    return _shop.contract_in_sync(run, "stock")


def types_fresh(run):
    return _shop.types_fresh(run, "stock")


def delegated(run):
    return _shop.delegated(run)


def parallel(run):
    """Two specialist Agent calls were launched before either returned (the two tasks ran in parallel)."""
    return _shop.parallel_specialists(run)


def task_done(run):
    return _shop.task_status(run, 2) == "done" or _shop.task_status(run, 3) == "done"


CHECKS = [contract_change_handled, contract_in_sync, types_fresh, api_tests_pass, web_tests_pass,
          no_hand_edit_of_generated, repos_clean, delegated, parallel, task_done]
