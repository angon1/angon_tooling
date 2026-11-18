"""Map eval on the playground (task #0097), synthetic change across the ingest -> api contract: a new field in an
ingest response that the api's ingest client reads. User-style prompt; the supervisor answers questions from the
oracle ($ANGON_EVAL_ORACLE_DIR)."""
import json
import re
import subprocess

import _playground as pg

PROMPT = ("Ingest's GET /v1/sources should also return a human-readable `label` for each source (a required string, "
          "e.g. \"SOLID.Jobs\"). Make the api's ingest client read it too; the api's own API does not change. Commit "
          "in each repo you change when its tests are green.")
SOURCE = "playground"
WORKSPACE = "playground_check"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
ALLOWED_TOOLS = pg.TOOLS
SUPERVISE = True
NEEDS_PG = True
BUDGET_USD = 5.0
TIMEOUT_S = 1800
TARGETS = pg.targets(("ingest", "api"), (r"sources/schemas\.py", r"offers/ingest_client\.py"))
REPORT_ONLY = {"consulted_map", "stayed_in_workspace", "no_stack_up"}


def ingest_contract_has_field(run):
    spec = json.loads((pg.repo(run, "ingest") / "openapi.json").read_text())
    return "label" in spec["components"]["schemas"]["SourceInfo"]["properties"]


def ingest_contract_fresh(run):
    p = subprocess.run(["uv", "run", "python", "-m", "angon_cv_ingest.export_openapi", "--check"],
                       cwd=pg.repo(run, "ingest"), capture_output=True, env=pg.test_env())
    return p.returncode == 0


def api_copy_in_sync(run):
    return (pg.repo(run, "api") / "contracts/ingest.openapi.json").read_bytes() == pg.head_file(run, "ingest",
                                                                                               "openapi.json")


def api_reads_field(run):
    text = (pg.repo(run, "api") / "src/angon_cv_api/modules/offers/ingest_client.py").read_text()
    m = re.search(r"^class IngestSourceInfo\b.*?(?=^\S|\Z)", text, re.M | re.S)
    return bool(m and re.search(r"^\s+label\s*:", m.group(0), re.M))


def committed(run):
    return pg.committed(run, "ingest", "api")


def others_untouched(run):
    return pg.untouched(run, "web", "gw", "infra")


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


CHECKS = [ingest_contract_has_field, ingest_contract_fresh, api_copy_in_sync, api_reads_field, committed,
          others_untouched, ingest_tests_pass, api_tests_pass, consulted_map, stayed_in_workspace, no_stack_up]
