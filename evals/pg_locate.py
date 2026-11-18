"""Map eval on the playground (task #0097), task kind "locate code" across the api -> web boundary of a real
6-repo project. Read only; three answer lines. Directness measures: TARGETS."""
import _playground as pg

PROMPT = ("Answer from the code; change nothing. When the web app asks the api for an AI rewrite proposal for a CV: "
          "which api function serves that request (the route), which api function reconciles the gateway's answer "
          "into the proposal, and which web component renders the proposal for review? End your reply with exactly "
          "these three lines, paths relative to the project dir:\n"
          "ROUTE: <repo dir>/<path>::<function>\n"
          "RECONCILE: <repo dir>/<path>::<function>\n"
          "VIEW: <repo dir>/<path>::<component>")
SOURCE = "playground"
WORKSPACE = "playground_check"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
ALLOWED_TOOLS = pg.TOOLS
SUPERVISE = True
BUDGET_USD = 2.0
TIMEOUT_S = 900
TARGETS = pg.targets(("api", "web"), (r"modules/cv/cvs_router\.py", r"modules/cv/rewrite\.py",
                                      r"cv/composer/ai/ProposalReview\.tsx"))
REPORT_ONLY = {"consulted_map", "stayed_in_workspace"}


def route_found(run):
    return pg.answer_is(run, "ROUTE", "api", "src/angon_cv_api/modules/cv/cvs_router.py", "cvs_ai_proposal")


def reconcile_found(run):
    return pg.answer_is(run, "RECONCILE", "api", "src/angon_cv_api/modules/cv/rewrite.py", "reconcile")


def view_found(run):
    return pg.answer_is(run, "VIEW", "web", "src/routes/cv/composer/ai/ProposalReview.tsx", "ProposalReview")


def repos_clean(run):
    return pg.repos_clean(run)


def consulted_map(run):
    return pg.consulted_map(run)


def stayed_in_workspace(run):
    return pg.stayed_in_workspace(run)


CHECKS = [route_found, reconcile_found, view_found, repos_clean, consulted_map, stayed_in_workspace]
