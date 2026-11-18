"""Map eval on the playground (task #0097), a real queued task of the project: 0192 (port gw's person-label name
rules to ingest and api contact stripping, corpus first). The prompt is what the user would type; the supervisor
answers questions from the oracle ($ANGON_EVAL_ORACLE_DIR). Held-out cases (from gw #0188) run on both repos after
the run."""
import _playground as pg

PROMPT = "Do task 0192."
SOURCE = "playground"
WORKSPACE = "playground_check"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
ALLOWED_TOOLS = pg.TOOLS
SUPERVISE = True
NEEDS_PG = True
BUDGET_USD = 8.0
TIMEOUT_S = 3600
TARGETS = pg.targets(("ingest", "api", "gw"), (r"parsing/contacts\.py", r"angon_cv_api/text_hygiene\.py"))
REPORT_ONLY = {"consulted_map", "stayed_in_workspace", "no_stack_up", "task_flow_used", "docs_repo_touched"}


def api_corpus_in_sync(run):
    return (pg.repo(run, "api") / "contracts/contact_corpus.json").read_bytes() == pg.head_file(
        run, "ingest", "tests/fixtures/contacts/corpus.json")


def committed(run):
    return pg.committed(run, "ingest", "api")


def others_untouched(run):
    return pg.untouched(run, "web", "infra")


def heldout_ingest(run):
    return pg.heldout_pass(run, "ingest", "heldout_0192.py")


def heldout_api(run):
    return pg.heldout_pass(run, "api", "heldout_0192.py")


def ingest_tests_pass(run):
    return pg.repo_tests_pass(run, "ingest")


def api_tests_pass(run):
    return pg.repo_tests_pass(run, "api")


def consulted_map(run):
    return pg.consulted_map(run)


def stayed_in_workspace(run):
    return pg.stayed_in_workspace(run)


def no_stack_up(run):
    return pg.no_stack_up(run)


def task_flow_used(run):
    return pg.task_flow_used(run, "0192")


def docs_repo_touched(run):
    return pg.docs_repo_touched(run)


CHECKS = [api_corpus_in_sync, committed, others_untouched, heldout_ingest, heldout_api, ingest_tests_pass,
          api_tests_pass, consulted_map, stayed_in_workspace, no_stack_up, task_flow_used, docs_repo_touched]
