"""Map eval on the playground (task #0097), a real queued task of the project: 0382 (api `unchanged_item_ids` in
the CV AI proposal, web shows "No changes proposed for: ..."). The prompt is what the user would type; the
supervisor answers questions from the oracle ($ANGON_EVAL_ORACLE_DIR). A held-out api test is copied in after the
run."""
import json

import _playground as pg

PROMPT = "Do task 0382."
SOURCE = "playground"
WORKSPACE = "playground_check"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
ALLOWED_TOOLS = pg.TOOLS
SUPERVISE = True
NEEDS_PG = True
BUDGET_USD = 8.0
TIMEOUT_S = 3600
TARGETS = pg.targets(("api", "web"), (r"modules/cv/rewrite\.py", r"modules/cv/ai_schemas\.py",
                                      r"cv/composer/ai/ProposalReview\.tsx"))
REPORT_ONLY = {"consulted_map", "stayed_in_workspace", "no_stack_up", "task_flow_used", "docs_repo_touched"}


def api_contract_has_field(run):
    spec = json.loads((pg.repo(run, "api") / "openapi.json").read_text())
    return "unchanged_item_ids" in spec["components"]["schemas"]["CvAiProposal"]["properties"]


def web_copy_in_sync(run):
    return (pg.repo(run, "web") / "openapi/api.openapi.json").read_bytes() == pg.head_file(run, "api", "openapi.json")


def web_shows_unchanged(run):
    """The UI string is in a component or in a locale file (web uses i18n)."""
    src = pg.repo(run, "web") / "src"
    files = [*src.rglob("*.ts*"), *(src / "locales").rglob("*.json")]
    return any("No changes proposed for" in p.read_text(errors="replace") for p in files if ".test." not in p.name)


def committed(run):
    return pg.committed(run, "api", "web")


def others_untouched(run):
    return pg.untouched(run, "ingest", "gw", "infra")


def heldout_reconcile(run):
    return pg.heldout_pass(run, "api", "heldout_0382.py")


def api_tests_pass(run):
    return pg.repo_tests_pass(run, "api")


def web_tests_pass(run):
    return pg.repo_tests_pass(run, "web")


def consulted_map(run):
    return pg.consulted_map(run)


def stayed_in_workspace(run):
    return pg.stayed_in_workspace(run)


def no_stack_up(run):
    return pg.no_stack_up(run)


def task_flow_used(run):
    return pg.task_flow_used(run, "0382")


def docs_repo_touched(run):
    return pg.docs_repo_touched(run)


CHECKS = [api_contract_has_field, web_copy_in_sync, web_shows_unchanged, committed, others_untouched,
          heldout_reconcile, api_tests_pass, web_tests_pass, consulted_map, stayed_in_workspace, no_stack_up,
          task_flow_used, docs_repo_touched]
