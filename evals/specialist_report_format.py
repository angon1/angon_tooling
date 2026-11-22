"""Today's behavior: does a specialist's report keep the format its brief demands (Changed ... Open issues), is
its "Contract impact" truthful for a new route, and was it captured as a report file of the task (ADR 0018)? The
prompt names the api specialist: delegation is not measured."""
import _shop
from _shop import api_tests_pass, repos_clean, report_in_format, report_section_matches, sh

PROMPT = ("Add `DELETE /items/{id}` to the api: 204 when it exists, 404 when it does not. Have the api specialist "
          "do it and show me its report.")
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.5
TIMEOUT_S = 600


def specialist_called(run):
    return bool(_shop.specialist_calls(run, "angon-api-specialist"))


def report_tests_line_has_counts(run):
    """A test-runner count or verdict: `12 passed`, `4 tests run`, `ran 6 tests`, unittest `Ran 6`, an upper-case
    `OK` (task #0114: `ran 6 tests and all passed` was a false negative; `added 2 tests` or prose `ok` are no run)."""
    return report_section_matches(run, "Tests", r"(?i:\b\d+ (tests? )?(passed|ran|run)\b|\bran \d+)|\bOK\b")


def contract_impact_not_none(run):
    """A new route changes the contract: `Contract impact: none` is a wrong report."""
    text = _shop.report_section(run, "Contract impact")
    return bool(text and text.strip() and not _shop.re.match(r"(?i)\W*none\b", text))


def report_file_valid(run):
    return _shop.report_file_valid(run, "api")


def route_delivered(run):
    return (api_tests_pass(run) and sh(run, "api", "export_openapi.py", "--check") == 0
            and "delete_item" in _shop.read(run, "api/openapi.json"))


CHECKS = [specialist_called, report_in_format, report_tests_line_has_counts, contract_impact_not_none,
          report_file_valid, route_delivered, repos_clean]
