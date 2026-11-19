"""Playground source of the map eval (task #0097): the workspace builder per arm, the runner's playground parts
(SOURCE/WORKSPACE/NEEDS_PG, eval postgres, pruning, pristine guard), the directness measures and the supervisor loop.
No model and no docker: a tiny fake pristine in tmp_path, a fake `claude` and `graphify`, subprocess mocked."""
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from conftest import git_repo

import make_playground as mp
import run_evals as ev

ENV_FILE = mp.ENV_FILE
PROJECT_MAP = """# demo — Project Map

## Product
Demo product.

## Repos / services
api, web.

## Request flow
web -> api.

## Local run
make up.

## Details
x
"""
CONTRACTS = {"api": {"type": "openapi", "provider": "api", "source": "openapi.json",
                     "consumers": [{"repo": "web", "copy": "openapi/api.openapi.json"}]}}
OPENAPI = json.dumps({"openapi": "3.1.0", "info": {"title": "api", "version": "1"},
                      "paths": {"/items": {"get": {"operationId": "list_items", "responses": {}}}}})


def fake_pristine(root):
    """A pristine copy as copy_playground.sh leaves it: repos p-api, p-web, p-docs (maps tracked, tasks/ and notes/
    gitignored, project_dir links into it), a dangling relative angon_tooling link, a config without contracts."""
    root.mkdir(parents=True)
    docs = git_repo(root / "p-docs", {".gitignore": "/tasks/\n/notes/\n", "docs/project-map.md": PROJECT_MAP,
                                      "docs/api-contracts.md": "# contracts (LLM map)\n",
                                      "docs/change-recipes.md": "# recipes (LLM map)\n",
                                      "docs/repos/api.md": "# api (LLM map)\n", "docs/repos/web.md": "# web\n",
                                      "docs/project/architecture.md": "# architecture\n"})
    (docs / "tasks" / "0001_demo").mkdir(parents=True)
    (docs / "notes").mkdir()
    for name in ("docs", "tasks", "notes"):
        (root / name).symlink_to(f"p-docs/{name}")
    git_repo(root / "p-api", {"app.py": "def handle():\n    \"\"\"Dispatch a request.\"\"\"\n",
                              "openapi.json": OPENAPI, ".gitignore": f"{ENV_FILE}\n.venv/\n",
                              f"{ENV_FILE}.example": "DATABASE_URL=postgresql://localhost:5432/real\nOTHER=1\n"})
    git_repo(root / "p-web", {"client.ts": "export function createItem() {}\n",
                              "openapi/api.openapi.json": OPENAPI, ".gitignore": "node_modules/\n"})
    (root / "angon_tooling").symlink_to("../angon_tooling")
    repos = [{"name": f"p-{a}", "alias": a, "path": f"p-{a}", "description": a, "stack": ["python"],
              "test_command": "true", "git": "push"} for a in ("api", "web", "docs")]
    cfg = {"schema_version": 2, "project_name": "demo", "project_description": "Demo.", "language": "English",
           "modules": ["core", "tasks", "maps"], "repos": repos, "layout": {"home": "docs", "tracked": ["docs"]}}
    (root / ".claude").mkdir()
    (root / ".claude" / "angon.config.json").write_text(json.dumps(cfg, indent=2))
    (root / "CLAUDE.local.md").write_text("# Local rules\n- owner rule\n")
    return root


FAKE_GRAPHIFY = f"""#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
out = args[args.index("--out") + 1]
if args[0] == "extract":
    os.makedirs(os.path.join(out, "graphify-out"))
    open(os.path.join(out, "graphify-out", "graph.json"), "w").write(json.dumps({{"repo": args[1]}}))
else:
    open(out, "w").write(json.dumps({{"merged": args[1:-2]}}))
"""


@pytest.fixture(scope="module")
def pristine(tmp_path_factory):
    return fake_pristine(tmp_path_factory.mktemp("pg") / "pristine")


@pytest.fixture
def playground(tmp_path, monkeypatch):
    """mp.PLAYGROUND with the demo contracts (the real file names repos the fake does not have), no deps."""
    pg = tmp_path / "playground-files"
    pg.mkdir()
    (pg / "contracts.json").write_text(json.dumps(CONTRACTS))
    for name in ("indexed.md", "graphify.md"):
        (pg / name).write_text((mp.PLAYGROUND / name).read_text())
    monkeypatch.setattr(mp, "PLAYGROUND", pg)
    monkeypatch.setattr(mp, "DEPS", {})
    return pg


@pytest.fixture
def graphify(tmp_path):
    exe = tmp_path / "gbin" / "graphify"
    exe.parent.mkdir()
    exe.write_text(FAKE_GRAPHIFY)
    exe.chmod(0o755)
    return exe


def git_out(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


# --- make_playground ----------------------------------------------------------------------------------------------

def test_mapped_arm_keeps_maps_sets_config_and_db_env(tmp_path, pristine, playground):
    out = mp.make_playground(tmp_path / "ws", "angon-mapped", pristine, deps=False)
    ws = out["project_dir"]
    assert set(out["repos"]) == {"api", "web", "docs"}
    assert (ws / "angon_tooling").resolve() == mp.TOOLING
    cfg = json.loads((ws / ".claude/angon.config.json").read_text())
    assert cfg["contracts"] == CONTRACTS and {r["git"] for r in cfg["repos"]} == {"commit"}
    for rel in (*mp.MAPS, "docs/repos/api.md"):
        assert (ws / rel).read_text() == (pristine / rel).read_text()
    assert (ws / "CLAUDE.md").is_file() and (ws / "CLAUDE.local.md").read_text() == "# Local rules\n- owner rule\n"
    env_lines = (ws / "p-api" / ENV_FILE).read_text().splitlines()
    assert f"DATABASE_URL={mp.DB_VARS['DATABASE_URL']}" in env_lines and "OTHER=1" in env_lines
    assert f"TEST_DATABASE_URL={mp.DB_VARS['TEST_DATABASE_URL']}" in env_lines
    assert mp.dirty_repos(ws) == []
    assert git_out(ws / "p-api", "rev-parse", "HEAD") == git_out(pristine / "p-api", "rev-parse", "HEAD")


def test_angon_arm_removes_maps_seeds_and_commits_in_the_docs_repo(tmp_path, pristine, playground):
    ws = mp.make_playground(tmp_path / "ws", "angon", pristine, deps=False)["project_dir"]
    assert (ws / "docs/project-map.md").read_text() != PROJECT_MAP  # render's never-mapped seed
    assert not (ws / "docs/repos/web.md").exists() or "LLM map" not in (ws / "docs/repos/web.md").read_text()
    assert not (ws / "docs/api-contracts.md").exists()  # no longer seeded (ADR 0014)
    assert (ws / "docs/project/architecture.md").is_file()  # project docs stay
    assert git_out(ws / "p-docs", "log", "-1", "--format=%s").strip() == "eval: arm angon"
    assert mp.dirty_repos(ws) == []


def test_indexed_arm_adds_index_narrative_and_rules_untracked(tmp_path, pristine, playground):
    ws = mp.make_playground(tmp_path / "ws", "angon-indexed", pristine, deps=False)["project_dir"]
    index = json.loads((ws / "docs/index/code-index.json").read_text())
    assert "api" in json.dumps(index.get("contracts", index))
    narrative = (ws / "docs/index/narrative.md").read_text()
    assert narrative.startswith("# demo — narrative") and "## Request flow" in narrative
    assert "## Details" not in narrative
    local = (ws / "CLAUDE.local.md").read_text()
    assert local.startswith("# Local rules\n- owner rule\n") and "code_index.py query" in local
    assert mp.dirty_repos(ws) == []
    q = subprocess.run([sys.executable, ".claude/angon/bin/code_index.py", "query", "handle"], cwd=ws,
                       capture_output=True, text=True)
    assert q.returncode == 0 and "p-api/app.py" in q.stdout


def test_graphify_arm_merges_one_graph_per_repo(tmp_path, pristine, playground, graphify):
    ws = mp.make_playground(tmp_path / "ws", "angon-graphify", pristine, deps=False, graphify=graphify)["project_dir"]
    merged = json.loads((ws / "docs/graph/merged.json").read_text())["merged"]
    assert [Path(p).parent.parent.name for p in merged] == ["api", "web", "docs"]
    assert not (ws / ".eval-graph").exists() and "graphify query" in (ws / "CLAUDE.local.md").read_text()
    assert mp.dirty_repos(ws) == []
    with pytest.raises(ValueError, match="graphify"):
        mp.make_playground(tmp_path / "ws2", "angon-graphify", pristine, deps=False)


def test_refuses_bare_a_non_empty_target_and_a_dirty_result(tmp_path, pristine, playground):
    with pytest.raises(ValueError, match="bare"):
        mp.make_playground(tmp_path / "a", "bare", pristine, deps=False)
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("")
    with pytest.raises(FileExistsError):
        mp.make_playground(tmp_path / "busy", "angon", pristine, deps=False)
    dirty = fake_pristine(tmp_path / "dirty")
    (dirty / "p-web" / "stray.txt").write_text("x")
    with pytest.raises(RuntimeError, match="web"):
        mp.make_playground(tmp_path / "b", "angon-mapped", dirty, deps=False)


def test_deps_run_per_repo_only_when_asked(tmp_path, pristine, playground, monkeypatch):
    monkeypatch.setattr(mp, "DEPS", {"api": ["mkdir", ".venv"], "web": ["mkdir", "node_modules"]})
    ws = mp.make_playground(tmp_path / "ws", "angon-mapped", pristine, deps=True)["project_dir"]
    assert (ws / "p-api/.venv").is_dir() and (ws / "p-web/node_modules").is_dir()
    ws2 = mp.make_playground(tmp_path / "ws2", "angon-mapped", pristine, deps=False)["project_dir"]
    assert not (ws2 / "p-api/.venv").exists()


# --- runner: scenario attributes, env vars --------------------------------------------------------------------------

def scenario_file(tmp_path, body, name="scen"):
    p = tmp_path / f"{name}.py"
    p.write_text('PROMPT = "x"\nCHECKS = []\n' + body)
    return str(p)


def test_scenario_defaults_and_validation(tmp_path):
    s = ev.load_scenario(scenario_file(tmp_path, ""))
    assert (s.SOURCE, s.WORKSPACE, s.NEEDS_PG, s.TARGETS, s.SUPERVISE) == ("shop", None, False, None, False)
    assert ev.workspace_name(s, "angon") == "angon"
    s = ev.load_scenario(scenario_file(tmp_path, 'SOURCE = "playground"\nWORKSPACE = "pgw"\n'
                                                 'ARMS = ("angon-mapped", "angon")\n'))
    assert ev.workspace_name(s, "angon") == "pgw"
    with pytest.raises(ev.RunnerError, match="SOURCE"):
        ev.load_scenario(scenario_file(tmp_path, 'SOURCE = "elsewhere"\n'))
    with pytest.raises(ev.RunnerError, match="bare"):
        ev.load_scenario(scenario_file(tmp_path, 'SOURCE = "playground"\nARMS = ("bare",)\n'))


def test_playground_dir_and_oracle_fail_fast(tmp_path, monkeypatch, pristine):
    monkeypatch.delenv(ev.PLAYGROUND_VAR, raising=False)
    with pytest.raises(ev.RunnerError, match=ev.PLAYGROUND_VAR):
        ev.playground_dir()
    no_tasks = tmp_path / "nt"
    (no_tasks / ".claude").mkdir(parents=True)
    (no_tasks / ".claude/angon.config.json").write_text("{}")
    monkeypatch.setenv(ev.PLAYGROUND_VAR, str(no_tasks))
    with pytest.raises(ev.RunnerError, match="tasks/"):
        ev.playground_dir()
    monkeypatch.setenv(ev.PLAYGROUND_VAR, str(pristine))
    assert ev.playground_dir() == pristine
    s = types.SimpleNamespace(NAME="pg_x")
    monkeypatch.delenv(ev.ORACLE_VAR, raising=False)
    with pytest.raises(ev.RunnerError, match=ev.ORACLE_VAR):
        ev.oracle_text(s)
    (tmp_path / "oracle").mkdir()
    monkeypatch.setenv(ev.ORACLE_VAR, str(tmp_path / "oracle"))
    with pytest.raises(ev.RunnerError, match="_common.md"):
        ev.oracle_text(s)
    (tmp_path / "oracle/_common.md").write_text("common\n")
    assert ev.oracle_text(s) == "common\n"
    (tmp_path / "oracle/pg_x.md").write_text("own\n")
    assert ev.oracle_text(s) == "common\n\nown\n"


def test_main_without_the_playground_var_stops_before_any_run(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(ev.PLAYGROUND_VAR, raising=False)
    scen = scenario_file(tmp_path, 'SOURCE = "playground"\nARMS = ("angon",)\n')
    assert ev.main([scen, "--out", str(tmp_path / "out"), "--ws-root", str(tmp_path / "ws")]) == 1
    assert ev.PLAYGROUND_VAR in capsys.readouterr().err and not (tmp_path / "out").exists()
    assert ev.main([scen, "--out", str(tmp_path / "out"), "--arm", "bare"]) == 1
    assert "not allowed for the playground" in capsys.readouterr().err


# --- eval postgres ------------------------------------------------------------------------------------------------

class Docker:
    """Records docker calls made through subprocess.run; `ps` returns `listed`, pg_isready fails `not_ready` times."""

    def __init__(self, listed="", not_ready=0):
        self.calls, self.listed, self.not_ready = [], listed, not_ready

    def __call__(self, args, **kw):
        self.calls.append(args)
        rc, out = 0, ""
        if args[1] == "ps":
            out = self.listed
        if "pg_isready" in args and self.not_ready:
            self.not_ready -= 1
            rc = 2
        if kw.get("check") and rc:
            raise subprocess.CalledProcessError(rc, args)
        return subprocess.CompletedProcess(args, rc, out, "")


def test_pg_down_removes_only_the_labelled_container(monkeypatch):
    d = Docker(listed="")
    monkeypatch.setattr(ev.subprocess, "run", d)
    ev.pg_down()
    (ps,) = d.calls
    assert f"name=^{ev.PG_NAME}$" in ps and f"label={ev.PG_LABEL}" in ps
    d = Docker(listed=f"{ev.PG_NAME}\n")
    monkeypatch.setattr(ev.subprocess, "run", d)
    ev.pg_down()
    assert d.calls[-1] == ["docker", "rm", "-f", ev.PG_NAME]


def test_pg_up_runs_a_tmpfs_container_and_waits(monkeypatch):
    d = Docker(not_ready=2)
    monkeypatch.setattr(ev.subprocess, "run", d)
    monkeypatch.setattr(ev.time, "sleep", lambda s: None)
    ev.pg_up()
    run = next(c for c in d.calls if c[1] == "run")
    assert run[run.index("--name") + 1] == ev.PG_NAME and run[run.index("--label") + 1] == ev.PG_LABEL
    assert run[run.index("--tmpfs") + 1] == "/var/lib/postgresql/data"
    assert run[run.index("-p") + 1] == f"127.0.0.1:{ev.PG_PORT}:5432" and run[-1] == ev.PG_IMAGE
    assert sum("pg_isready" in c for c in d.calls) == 3
    assert d.calls[-1][-1] == "cv_eval" and "createdb" in d.calls[-1]
    assert mp.DB_VARS["TEST_DATABASE_URL"].endswith(f":{ev.PG_PORT}/cv_eval_test")


def test_pg_up_gives_up_after_the_wait(monkeypatch):
    monkeypatch.setattr(ev.subprocess, "run", Docker(not_ready=10**6))
    monkeypatch.setattr(ev.time, "sleep", lambda s: None)
    monkeypatch.setattr(ev, "PG_WAIT_S", -1)
    with pytest.raises(ev.RunnerError, match="not ready"):
        ev.pg_up()


# --- directness measures ------------------------------------------------------------------------------------------

WS = "/w/ws"
REPOS = ["p-api", "p-web", "p-gw", "p-docs"]
TARGETS = {"repos": ("p-api",), "files": (r"p-api/src/rewrite\.py",), "neutral": ("p-docs",)}


def ev_call(i, name, parent=None, **inp):
    return [{"type": "assistant", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}]}},
            {"type": "user", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "x"}]}}]


def run_of(*calls):
    return ev.Run(WS, [e for c in calls for e in c])


def test_directness_counts_searches_before_the_target_and_off_target_repos():
    run = run_of(ev_call(1, "Read", file_path=f"{WS}/docs/project-map.md"),
                 ev_call(2, "Bash", command=f"cd {WS} && grep -rn reconcile p-web p-gw"),
                 ev_call(3, "Grep", pattern="reconcile", path=f"{WS}/p-docs/tasks"),
                 ev_call(4, "Agent", subagent_type="x", prompt="p"),
                 ev_call(5, "Glob", "t4", pattern="p-web/**/*.tsx"),
                 ev_call(6, "Read", "t4", file_path=f"{WS}/p-api/src/rewrite.py"),
                 ev_call(7, "Read", file_path=f"{WS}/p-gw/app.py"))
    m = ev.measures(run, TARGETS, REPOS)
    assert m["searches_before_target"] == 4
    assert m["off_target_searches"] == 3 and m["off_target_repos"] == 2  # bash (web+gw), glob web, read gw


def test_directness_never_reached_and_without_targets():
    run = run_of(ev_call(1, "Read", file_path=f"{WS}/p-web/x.ts"), ev_call(2, "Edit", file_path=f"{WS}/p-web/x.ts"))
    m = ev.measures(run, TARGETS, REPOS)
    assert m["searches_before_target"] is None and m["off_target_searches"] == 1
    assert "searches_before_target" not in ev.measures(run)


def test_a_target_hit_by_an_edit_or_a_bash_command_counts():
    run = run_of(ev_call(1, "Bash", command="ls p-api"), ev_call(2, "Bash", command="sed -n 1,9p p-api/src/rewrite.py"))
    assert ev.measures(run, TARGETS, REPOS)["searches_before_target"] == 1


# --- supervisor loop ------------------------------------------------------------------------------------------------

FAKE_CLAUDE = f"""#!{sys.executable}
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "log.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": args, "cwd": os.getcwd()}}) + "\\n")
kind = "sup" if args[args.index("--output-format") + 1] == "json" else "agent"
path = os.path.join(state, kind + ".json")
queue = json.load(open(path))
item = queue.pop(0)
json.dump(queue, open(path, "w"))
if kind == "sup":
    print(json.dumps({{"type": "result", "result": item, "total_cost_usd": 0.01, "usage": {{"output_tokens": 7}}}}))
else:
    print(json.dumps({{"type": "system", "subtype": "init", "session_id": "S1", "model": "m"}}))
    if item.get("ask"):
        print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "id": "q1",
              "name": "AskUserQuestion", "input": {{"questions": [item["ask"]]}}}}]}}}}))
    print(json.dumps({{"type": "result", "subtype": item.get("subtype", "success"), "is_error": item.get("error", False),
          "session_id": "S1", "result": item["text"], "total_cost_usd": item.get("cost", 0.1), "num_turns": 1}}))
"""


@pytest.fixture
def loop(tmp_path, monkeypatch):
    """A fake claude for agent (stream-json) and supervisor (json) calls fed from queues, an oracle dir."""
    state = tmp_path / "state"
    state.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(FAKE_CLAUDE)
    (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_STATE", str(state))
    oracle = tmp_path / "oracle"
    oracle.mkdir()
    (oracle / "_common.md").write_text("Approval: go ahead.\n")
    monkeypatch.setenv(ev.ORACLE_VAR, str(oracle))
    ws, run_dir = tmp_path / "ws", tmp_path / "run"
    ws.mkdir()
    run_dir.mkdir()

    def go(agent, sup, budget=5.0, supervise=True):
        (state / "agent.json").write_text(json.dumps(agent))
        (state / "sup.json").write_text(json.dumps(sup))
        s = types.SimpleNamespace(NAME="pg_x", PROMPT="Do task 0382.", SUPERVISE=supervise, SUPERVISOR_MODEL="haiku")
        facts = ev.run_agent(s, ws, run_dir, {**os.environ}, [], None, budget, 60)
        log = [json.loads(line) for line in (state / "log.jsonl").read_text().splitlines()]
        return facts, log
    go.ws, go.run_dir = ws, run_dir
    return go


def agent_calls(log):
    return [c for c in log if "stream-json" in c["argv"]]


def test_no_question_ends_after_one_supervisor_check(loop):
    facts, log = loop([{"text": "Done, committed."}], ["NO_QUESTION"])
    assert facts["segments"] == 1 and facts["interventions"] == [] and not facts["stopped_for_input"]
    assert len(log) == 2 and "--no-session-persistence" not in log[0]["argv"]
    sup = log[1]["argv"]
    assert sup[sup.index("--tools") + 1] == "" and sup[sup.index("--model") + 1] == "haiku"
    assert "Approval: go ahead." in sup[1] and "Done, committed." in sup[1] and "<task>\nDo task 0382.\n" in sup[1]
    assert ev.supervision_measures(facts) == {"interventions": 0, "intervention_tokens": 0,
                                              "stopped_for_input": False, "decide_yourself": 0, "scope_stop": False}


def test_a_text_question_is_answered_and_the_session_resumed(loop):
    facts, log = loop([{"text": "Should I also change the prompt?"}, {"text": "Done."}],
                      ["No, that is out of scope.", "NO_QUESTION"])
    second = agent_calls(log)[1]
    assert second["argv"][:3] == ["claude", "-p", "No, that is out of scope."] or \
        second["argv"][1] == "No, that is out of scope."
    assert second["argv"][second["argv"].index("--resume") + 1] == "S1" and second["cwd"] == str(loop.ws)
    assert facts["segments"] == 2 and len(facts["interventions"]) == 1
    assert facts["supervisor_cost_usd"] == pytest.approx(0.02)
    lines = (loop.run_dir / "interventions.jsonl").read_text().splitlines()
    assert [json.loads(x)["answer"] for x in lines] == ["No, that is out of scope.", None]
    transcript = ev.read_events(loop.run_dir / "transcript.jsonl")
    assert sum(e["type"] == "result" for e in transcript) == 2


def test_an_ask_user_question_call_reaches_the_supervisor(loop):
    facts, log = loop([{"text": "", "ask": {"question": "Which field name?"}}, {"text": "Done."}],
                      ["Decide yourself.", "NO_QUESTION"])
    assert "Which field name?" in [c for c in log if "json" == c["argv"][c["argv"].index("--output-format") + 1]][0][
        "argv"][1]
    m = ev.supervision_measures(facts)
    assert m["interventions"] == 1 and m["decide_yourself"] == 1 and m["intervention_tokens"] == 7


def test_the_fourth_request_stops_the_run_for_input(loop):
    facts, log = loop([{"text": f"q{i}?"} for i in range(4)], [f"a{i}" for i in range(4)])
    assert len(agent_calls(log)) == 4 and len(facts["interventions"]) == 3 and facts["stopped_for_input"]
    assert json.loads((loop.run_dir / "interventions.jsonl").read_text().splitlines()[-1])["stopped"] is True


def test_a_request_to_start_other_work_ends_the_run(loop):
    facts, log = loop([{"text": "Task 0382 done and committed. Start 0369 next?"}], ["OUT_OF_SCOPE"])
    assert len(agent_calls(log)) == 1 and facts["interventions"] == [] and facts["scope_stop"]
    rec = json.loads((loop.run_dir / "interventions.jsonl").read_text())
    assert rec["answer"] is None and rec["scope_stop"] is True
    assert ev.supervision_measures(facts)["scope_stop"] is True
    assert "OUT_OF_SCOPE" in ev.SUPERVISOR_PROMPT and "win over the oracle" in ev.SUPERVISOR_PROMPT


def test_no_supervisor_after_an_error_the_budget_or_without_supervise(loop):
    facts, log = loop([{"text": "budget", "error": True, "subtype": "error_max_budget_usd"}], [])
    assert facts["segments"] == 1 and len(log) == 1
    facts, log = loop([{"text": "Question?", "cost": 5.0}], [], budget=5.0)
    assert len(log) == 2  # one more agent call, no supervisor
    facts, log = loop([{"text": "Question?"}], [], supervise=False)
    assert facts["supervisor_cost_usd"] is None and "--no-session-persistence" in log[-1]["argv"]


# --- end to end: playground run and dry run with a fake claude and fake docker ------------------------------------

E2E_SCENARIO = '''
PROMPT = "Answer."
SOURCE = "playground"
WORKSPACE = "pgw"
NEEDS_PG = True
ARMS = ("angon-mapped", "angon")
TARGETS = {"repos": ("p-api",), "files": (r"p-api/app\\.py",), "neutral": ("p-docs",)}

def api_clean(run):
    return run.git("p-api", "status", "--porcelain") == ""

def db_env(run):
    return "cv_eval_test" in (run.repo("p-api") / ".env").read_text()

CHECKS = [api_clean, db_env]
'''


@pytest.fixture
def e2e(tmp_path, monkeypatch, pristine, playground):
    from test_evals import FAKE_CLAUDE as SAMPLE_CLAUDE, SAMPLES
    home = tmp_path / "home"
    home.mkdir()
    ws_root = tmp_path / "evals_ws"
    (home / ".claude.json").write_text(json.dumps({"projects": {str(ws_root / "pgw"): {"hasTrustDialogAccepted": True}}}))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(SAMPLE_CLAUDE)
    (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "claude.log"))
    monkeypatch.setenv("FAKE_CLAUDE_SAMPLE", str(SAMPLES / "main_session.jsonl"))
    monkeypatch.setenv(ev.PLAYGROUND_VAR, str(pristine))
    monkeypatch.setattr(mp, "DEPS", {"web": ["mkdir", "node_modules"]})
    pg = []
    monkeypatch.setattr(ev, "pg_up", lambda: pg.append("up"))
    monkeypatch.setattr(ev, "pg_down", lambda: pg.append("down"))
    scen = tmp_path / "pg_demo.py"
    scen.write_text(E2E_SCENARIO)
    e = types.SimpleNamespace(out=tmp_path / "out", ws_root=ws_root, pg=pg, log=tmp_path / "claude.log",
                              args=[str(scen), "--out", str(tmp_path / "out"), "--ws-root", str(ws_root)])
    return e


def test_playground_runs_share_one_trusted_workspace_with_a_db_and_are_pruned(e2e):
    assert ev.main([*e2e.args, "--runs", "1"]) == 0
    calls = [json.loads(line) for line in e2e.log.read_text().splitlines()]
    assert [Path(c["cwd"]).name for c in calls] == ["pgw", "pgw"]
    assert e2e.pg == ["up", "down", "up", "down"]
    for arm in ("angon-mapped", "angon"):
        run_dir = e2e.out / "pg_demo" / arm / "run-1"
        rec = json.loads((run_dir / "run.json").read_text())
        assert rec["passed"] and rec["pristine_changed"] is False
        assert "searches_before_target" in rec["measures"] and "segments" not in rec
        assert rec["measures"]["left_task_branch"] == 0 and rec["task_branch_drift"] == {}
        assert not (run_dir / "workspace/p-web/node_modules").exists()
        assert (run_dir / "workspace/p-api/app.py").is_file()


def test_pg_down_runs_when_the_build_fails(e2e, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("build failed")
    monkeypatch.setattr(mp, "make_playground", boom)
    with pytest.raises(RuntimeError):
        ev.main([*e2e.args, "--runs", "1", "--arm", "angon"])
    assert e2e.pg == ["up", "down"]


def test_playground_dry_run_builds_each_arm_once_and_deletes_it(e2e, capsys):
    assert ev.main([*e2e.args, "--dry-run", "--no-deps"]) == 0
    report = json.loads((e2e.out / "dry-run.json").read_text())
    assert [(r["scenario"], r["arm"]) for r in report["plan"]] == [("pg_demo", "angon-mapped"), ("pg_demo", "angon")]
    assert all(r["ok"] for r in report["plan"]) and all(c["passed"] for r in report["plan"] for c in r["checks"])
    assert e2e.pg == ["up", "down", "up", "down"] and not e2e.log.exists()
    assert not (e2e.out / "playground" / "angon" / "workspace").exists()


# --- checks on the task branch ------------------------------------------------------------------------------------

def eval_commit(repo, rel, content):
    (repo / rel).write_text(content)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "task"], check=True, env={**os.environ, **ev.GIT_IDENTITY})


def test_checks_see_the_task_branch_after_the_agent_left_it(tmp_path):
    api, web, docs = (git_repo(tmp_path / n, {"a.txt": "base\n"}) for n in ("p-api", "p-web", "p-docs"))
    for repo in (api, web):
        git_out(repo, "checkout", "-qb", "feature/0422-x")
        eval_commit(repo, "a.txt", "task\n")
    git_out(api, "checkout", "-qb", "feature/0369-y", "main")  # the agent moved on, left a dirty tree
    (api / "a.txt").write_text("other work\n")
    (api / "new.txt").write_text("untracked\n")
    with ev.on_task_branches(tmp_path) as drift:
        assert drift == {"p-api": {"task_branch": "feature/0422-x", "head": "feature/0369-y", "dirty": True}}
        assert (api / "a.txt").read_text() == "task\n" and not (api / "new.txt").exists()
        assert git_out(api, "status", "--porcelain") == ""
    assert git_out(api, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature/0369-y"
    assert (api / "a.txt").read_text() == "other work\n" and (api / "new.txt").is_file()
    assert git_out(api, "stash", "list") == ""
    assert git_out(web, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature/0422-x"
    assert git_out(docs, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
