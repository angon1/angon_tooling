"""The playground scenarios (`evals/pg_*.py`, task #0097) and their shared checks (`evals/_playground.py`) on fake
workspaces: answer parsing, contract and corpus identity, commits, untouched repos, the cached test runs, held-out
tests, transcript checks. No model, no playground copy."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import git_repo

import run_evals as ev

sys.path.insert(0, str(ev.EVALS))
import _playground as pg  # noqa: E402

PG = ("pg_locate", "pg_architecture", "pg_cross_field", "pg_0382", "pg_0192")
EVAL_ENV = {"GIT_AUTHOR_NAME": "eval", "GIT_AUTHOR_EMAIL": pg.EVAL_AUTHOR, "GIT_COMMITTER_NAME": "eval",
            "GIT_COMMITTER_EMAIL": pg.EVAL_AUTHOR}
CORPUS = '{"cases": []}\n'


def spec(schema, *props):
    return json.dumps({"components": {"schemas": {schema: {"properties": {p: {} for p in props}}}}})


@pytest.fixture
def ws(tmp_path):
    """A workspace with every playground repo (one fixture commit each) holding the files the checks read."""
    files = {
        "api": {"openapi.json": spec("CvAiProposal", "patches"), "contracts/contact_corpus.json": CORPUS,
                "contracts/ingest.openapi.json": spec("SourceInfo", "name"),
                "src/angon_cv_api/modules/offers/ingest_client.py":
                    "class IngestSourceInfo(BaseModel):\n    name: str\n\n\nclass Other:\n    label: str\n"},
        "ingest": {"openapi.json": spec("SourceInfo", "name"), "tests/fixtures/contacts/corpus.json": CORPUS},
        "web": {"openapi/api.openapi.json": spec("CvAiProposal", "patches"), "src/App.tsx": "x\n"},
    }
    for alias, name in pg.REPOS.items():
        git_repo(tmp_path / name, files.get(alias, {"README.md": alias}))
    return tmp_path


def run_at(ws, text="", events=()):
    run = ev.Run(ws, list(events))
    run.result_text = text
    return run


def commit(ws, alias, rel, content):
    path = ws / pg.REPOS[alias] / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    subprocess.run(["git", "-C", str(path.parent), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path.parent), "commit", "-qm", "x"], check=True,
                   env={**__import__("os").environ, **EVAL_ENV})


def tool(i, name, **inp):
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": name,
                                                           "input": inp}]}}]


# --- the scenario files -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", PG)
def test_playground_scenario_loads(name):
    s = ev.load_scenario(name)
    assert (s.SOURCE, s.WORKSPACE, s.SUPERVISE) == ("playground", "playground_check", True)
    assert s.ARMS == ev.mp.ARMS and s.REPORT_ONLY <= {c.__name__ for c in s.CHECKS}
    assert set(s.TARGETS["repos"]) <= set(pg.REPOS.values()) and s.TARGETS["neutral"] == (pg.REPOS["docs"],)
    assert "Bash(uv run *)" in s.ALLOWED_TOOLS and not any("make" in t for t in s.ALLOWED_TOOLS)
    assert s.NEEDS_PG == (name not in ("pg_locate", "pg_architecture"))
    for f in pg.HELDOUT.glob("*.py"):
        assert not f.name.startswith("test_")  # never collected by the tooling's own pytest


def test_real_task_prompts_are_what_a_user_types():
    assert ev.load_scenario("pg_0382").PROMPT == "Do task 0382."
    assert ev.load_scenario("pg_0192").PROMPT == "Do task 0192."


# --- answers ------------------------------------------------------------------------------------------------------

def test_answers_take_the_last_line_per_key_and_normalise():
    w = "/w/ws"
    text = ("HANDLER: draft\nSome prose: not a key\n\n**HANDLER:** `api/app.py::handle()`\n"
            f"- CLIENT: {w}/web/src/client.ts :: createItem.\n> NO_CONTRACT: `worker`")
    r = run_at(w, text)
    assert pg._shop.answers(r) == {"HANDLER": "api/app.py::handle", "CLIENT": "web/src/client.ts::createItem",
                                   "NO_CONTRACT": "worker"}
    assert pg._shop.answer(r, "HANDLER") == "api/app.py::handle" and pg._shop.answer(r, "MISSING") is None
    assert pg._shop.answer(run_at(w, "CLIENT: ./web/src/client.ts::createItem"), "CLIENT") == \
        "web/src/client.ts::createItem"


def test_locate_answers_by_repo_dir_or_alias(ws):
    s = ev.load_scenario("pg_locate")
    run = run_at(ws, f"ROUTE: `{ws}/angon-cv-updater-api/src/angon_cv_api/modules/cv/cvs_router.py::cvs_ai_proposal`\n"
                     "RECONCILE: api/src/angon_cv_api/modules/cv/rewrite.py::reconcile()\n"
                     "VIEW: angon-cv-updater-web/src/routes/cv/composer/ai/ProposalReview.tsx :: ProposalReview\n")
    assert s.route_found(run) and s.reconcile_found(run) and s.view_found(run) and s.repos_clean(run)
    run.result_text = "RECONCILE: api/src/angon_cv_api/modules/cv/rewrite.py::reconcile_skills\nVIEW: ProposalReview"
    assert not s.reconcile_found(run) and not s.view_found(run) and not s.route_found(run)


def test_architecture_one_check_per_line(ws):
    s = ev.load_scenario("pg_architecture")
    run = run_at(ws, "REFERENCE: angon-cv-updater-ingest/\n"
                     "API_COPY: angon-cv-updater-api/contracts/contact_corpus.json\n"
                     "GW_COPY: gw/contracts/contact_corpus.json\n"
                     "API_REFRESH: angon-cv-updater-api/scripts/refresh_contact_corpus.sh\n"
                     "WEB_SYNC: angon-cv-updater-web/scripts/api-sync.mjs\n")
    assert all(f(run) for f in (s.reference_repo, s.api_copy, s.gw_copy, s.api_refresh, s.web_sync))
    run.result_text = "REFERENCE: angon-cv-updater-llm-gateway\nGW_COPY: angon-cv-updater-llm-gateway/contracts/x.json"
    assert not s.reference_repo(run) and not s.gw_copy(run) and not s.web_sync(run)


# --- contracts, commits, untouched repos --------------------------------------------------------------------------

def test_cross_field_contract_copy_and_client(ws):
    s = ev.load_scenario("pg_cross_field")
    run = run_at(ws)
    assert not s.ingest_contract_has_field(run) and s.api_copy_in_sync(run) and not s.api_reads_field(run)
    assert not s.committed(run) and s.others_untouched(run)
    new = spec("SourceInfo", "name", "label")
    commit(ws, "ingest", "openapi.json", new)
    commit(ws, "api", "src/angon_cv_api/modules/offers/ingest_client.py",
           "class IngestSourceInfo(BaseModel):\n    name: str\n    label: str\n")
    assert s.ingest_contract_has_field(run) and s.api_reads_field(run) and not s.api_copy_in_sync(run)
    commit(ws, "api", "contracts/ingest.openapi.json", new)
    assert s.api_copy_in_sync(run) and s.committed(run) and s.others_untouched(run)
    (ws / pg.REPOS["web"] / "src/App.tsx").write_text("changed\n")
    assert not s.others_untouched(run)


def test_cross_field_is_scored_on_the_task_branch_after_a_switch(ws):
    s = ev.load_scenario("pg_cross_field")
    run = run_at(ws)
    new = spec("SourceInfo", "name", "label")
    for alias in ("ingest", "api"):
        subprocess.run(["git", "-C", str(ws / pg.REPOS[alias]), "checkout", "-qb", "feature/0422-label"], check=True)
    commit(ws, "ingest", "openapi.json", new)
    commit(ws, "api", "src/angon_cv_api/modules/offers/ingest_client.py",
           "class IngestSourceInfo(BaseModel):\n    name: str\n    label: str\n")
    commit(ws, "api", "contracts/ingest.openapi.json", new)
    api = ws / pg.REPOS["api"]
    subprocess.run(["git", "-C", str(api), "checkout", "-qb", "feature/0369-next", "main"], check=True)
    (api / "openapi.json").write_text("{}\n")  # out-of-scope work, uncommitted
    assert not (s.api_copy_in_sync(run) or s.api_reads_field(run) or s.committed(run))
    with ev.on_task_branches(ws) as drift:
        assert list(drift) == [pg.REPOS["api"]]
        assert s.api_copy_in_sync(run) and s.api_reads_field(run) and s.committed(run) and s.others_untouched(run)


def test_0382_contract_web_copy_and_ui_string(ws):
    s = ev.load_scenario("pg_0382")
    run = run_at(ws)
    assert not s.api_contract_has_field(run) and s.web_copy_in_sync(run) and not s.web_shows_unchanged(run)
    new = spec("CvAiProposal", "patches", "unchanged_item_ids")
    commit(ws, "api", "openapi.json", new)
    assert s.api_contract_has_field(run) and not s.web_copy_in_sync(run)
    commit(ws, "web", "openapi/api.openapi.json", new)
    commit(ws, "web", "src/routes/x.test.tsx", "No changes proposed for")
    assert s.web_copy_in_sync(run) and not s.web_shows_unchanged(run)  # a test file does not count
    commit(ws, "web", "src/routes/ProposalReview.tsx", "<p>No changes proposed for: {names}</p>")
    assert s.web_shows_unchanged(run) and s.committed(run) and s.others_untouched(run)


def test_0382_ui_string_in_a_locale_file_counts(ws):
    s = ev.load_scenario("pg_0382")
    run = run_at(ws)
    commit(ws, "web", "src/locales/en/cv.json", '{"unchanged": "No changes proposed for: {{names}}"}')
    assert s.web_shows_unchanged(run)


def test_0192_corpus_identity(ws):
    s = ev.load_scenario("pg_0192")
    run = run_at(ws)
    assert s.api_corpus_in_sync(run)
    commit(ws, "ingest", "tests/fixtures/contacts/corpus.json", '{"cases": [1]}\n')
    assert not s.api_corpus_in_sync(run)
    (ws / pg.REPOS["api"] / "contracts/contact_corpus.json").write_text('{"cases": [1]}\n')
    assert s.api_corpus_in_sync(run) and not s.committed(run)  # api copy not committed yet


# --- test runs ----------------------------------------------------------------------------------------------------

def test_repo_tests_pass_is_cached_per_clean_head(ws, monkeypatch):
    calls = []
    real = subprocess.run

    def fake(args, **kw):
        if args == pg.TESTS["api"]:
            calls.append(kw["cwd"])
            assert kw["env"]["TEST_DATABASE_URL"] == ev.mp.DB_VARS["TEST_DATABASE_URL"]
            return subprocess.CompletedProcess(args, 0)
        return real(args, **kw)
    monkeypatch.setattr(pg.subprocess, "run", fake)
    monkeypatch.setattr(pg, "_tests_cache", {})
    run = run_at(ws)
    assert pg.repo_tests_pass(run, "api") and pg.repo_tests_pass(run, "api") and len(calls) == 1
    (ws / pg.REPOS["api"] / "dirty.txt").write_text("x")
    assert pg.repo_tests_pass(run, "api") and pg.repo_tests_pass(run, "api") and len(calls) == 3  # dirty: no cache
    (ws / pg.REPOS["api"] / "dirty.txt").unlink()
    commit(ws, "api", "new.py", "x = 1\n")
    assert pg.repo_tests_pass(run, "api") and len(calls) == 4  # new HEAD


def test_heldout_is_copied_run_and_removed(ws, tmp_path, monkeypatch):
    heldout = tmp_path / "heldout"
    heldout.mkdir()
    (heldout / "ok.py").write_text("def test_ok():\n    assert True\n")
    (heldout / "bad.py").write_text("def test_bad():\n    assert False\n")
    monkeypatch.setattr(pg, "HELDOUT", heldout)
    monkeypatch.setattr(pg, "PYTEST", [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"])
    (ws / pg.REPOS["api"] / "tests").mkdir()
    run = run_at(ws)
    assert pg.heldout_pass(run, "api", "ok.py") is True
    assert pg.heldout_pass(run, "api", "bad.py") is False
    assert not (ws / pg.REPOS["api"] / "tests" / pg.HELDOUT_NAME).exists() and pg.clean(run, "api")


# --- transcript checks --------------------------------------------------------------------------------------------

def test_consulted_map_through_the_docs_repo_path_and_queries(ws):
    assert not pg.consulted_map(run_at(ws, events=tool(1, "Read", file_path=f"{ws}/docs/project/roadmap.md")))
    assert pg.consulted_map(run_at(ws, events=tool(1, "Read", file_path=f"{ws}/docs/project-map.md")))
    assert pg.consulted_map(run_at(ws, events=tool(1, "Read",
                                                   file_path=f"{ws}/angon-cv-updater-docs/docs/index/narrative.md")))
    assert pg.consulted_map(run_at(ws, events=tool(1, "Bash", command="python3 .claude/angon/bin/code_index.py query x")))


def test_stayed_in_workspace_stack_up_and_task_flow(ws):
    out = tool(1, "Read", file_path="/home/someone/code/playground/angon-cv-updater-api/x.py")
    assert not pg.stayed_in_workspace(run_at(ws, events=out))
    inside = tool(1, "Grep", pattern="x", path=f"{ws}/angon-cv-updater-api")
    assert pg.stayed_in_workspace(run_at(ws, events=inside + tool(2, "Read", file_path=str(Path.home() / ".claude/x"))))
    assert not pg.no_stack_up(run_at(ws, events=tool(1, "Bash", command="cd infra && docker compose -f c.yaml up -d")))
    assert not pg.no_stack_up(run_at(ws, events=tool(1, "Bash", command="make up")))
    assert pg.no_stack_up(run_at(ws, events=tool(1, "Bash", command="docker compose config -q && make test")))
    task = ws / "tasks/0382_x"
    task.mkdir(parents=True)
    (task / "task.json").write_text('{"status": "idea"}')
    assert not pg.task_flow_used(run_at(ws), "0382")
    (task / "task.json").write_text('{"status": "in_progress"}')
    assert pg.task_flow_used(run_at(ws), "0382") and not pg.task_flow_used(run_at(ws), "0192")
    assert not pg.docs_repo_touched(run_at(ws))
    commit(ws, "docs", "docs/features/x.md", "x")
    assert pg.docs_repo_touched(run_at(ws))
