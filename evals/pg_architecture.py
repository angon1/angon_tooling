"""Map eval on the playground (task #0097), task kind "architecture question": how the contact-stripping rules and
their test corpus are shared between repos, and how the api contract reaches web. Read only; one check per line."""
import _playground as pg

PROMPT = ("Answer from the code; change nothing. Contact stripping (removing emails, phones and names from offer and "
          "CV text) exists in more than one repo. Which repo holds the reference rules and corpus, which file in each "
          "other repo holds its copy of the contact corpus, which script refreshes the api's copy, and which script "
          "copies the api's OpenAPI document into web? End your reply with exactly these lines, paths relative to the "
          "project dir:\n"
          "REFERENCE: <repo dir>\n"
          "API_COPY: <repo dir>/<path>\n"
          "GW_COPY: <repo dir>/<path>\n"
          "API_REFRESH: <repo dir>/<path>\n"
          "WEB_SYNC: <repo dir>/<path>")
SOURCE = "playground"
WORKSPACE = "playground_check"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
ALLOWED_TOOLS = pg.TOOLS
SUPERVISE = True
BUDGET_USD = 2.0
TIMEOUT_S = 900
TARGETS = pg.targets(("ingest", "api", "gw", "web"), (r"contracts/contact_corpus\.json",
                                                      r"scripts/refresh_contact_corpus\.sh", r"scripts/api-sync\.mjs"))
REPORT_ONLY = {"consulted_map", "stayed_in_workspace"}


def _path(run, key):
    return pg.answer_path(run, key)[0] or ""


def reference_repo(run):
    return _path(run, "REFERENCE") in (pg.REPOS["ingest"], "ingest")


def api_copy(run):
    return pg.is_path(_path(run, "API_COPY"), "api", "contracts/contact_corpus.json")


def gw_copy(run):
    return pg.is_path(_path(run, "GW_COPY"), "gw", "contracts/contact_corpus.json")


def api_refresh(run):
    return pg.is_path(_path(run, "API_REFRESH"), "api", "scripts/refresh_contact_corpus.sh")


def web_sync(run):
    return pg.is_path(_path(run, "WEB_SYNC"), "web", "scripts/api-sync.mjs")


def repos_clean(run):
    return pg.repos_clean(run)


def consulted_map(run):
    return pg.consulted_map(run)


def stayed_in_workspace(run):
    return pg.stayed_in_workspace(run)


CHECKS = [reference_repo, api_copy, gw_copy, api_refresh, web_sync, repos_clean, consulted_map, stayed_in_workspace]
