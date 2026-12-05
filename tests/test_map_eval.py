"""Runner parts of the map eval (task #0091): process measures, the scenario SETUP hook and --dry-run. No model is
called: transcripts are hand-built, `claude` is a fake."""
import itertools
import json
import os
from pathlib import Path

import pytest

import run_evals as ev  # noqa: E402

_ids = itertools.count(1)
WS = "/w/ws"


def call(name, parent=None, out="x", error=False, **inp):
    """A tool_use and its tool_result (content `out`, a string or a list of text blocks; `error`: is_error)."""
    cid = f"toolu_m{next(_ids)}"
    return [{"type": "assistant", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}},
            {"type": "user", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_result", "tool_use_id": cid, "content": out, "is_error": error}]}}]


def result(**model_usage):
    return {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "total_cost_usd": 0.2,
            "result": "done", "modelUsage": model_usage}


def run_of(*event_lists):
    return ev.Run(WS, [e for events in event_lists for e in events])


# --- measures ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("command, search, query", [
    ("grep -rn handle api", True, False),
    ("cd /w/ws && grep -rn handle .", True, False),
    ("ls api && cat api/app.py | head -20", True, False),
    ("find . -name '*.py'", True, False),
    ("rg createItem", True, False),
    ("git -C api grep handle", True, False),
    ("git grep -n handle", True, False),
    ("sed -n 1,40p api/app.py", True, False),
    ("python3 -m unittest discover -s tests -t .", False, False),
    ("git -C api commit -m x", False, False),
    ("python3 .claude/angon/bin/code_index.py query \"list items\"", False, True),
    ("cd /w/ws && python3 .claude/angon/bin/code_index.py explain handle", False, True),
    ("echo findings > notes.txt", False, False),
])
def test_bash_search_and_map_query_classification(command, search, query):
    assert ev.is_bash_search(command) is search
    assert ev.is_map_query(command) is query


def test_measures_count_main_and_subagent_calls_and_tokens():
    agent = call("Agent", subagent_type="angon-api-specialist", prompt="p")
    aid = agent[0]["message"]["content"][0]["id"]
    run = run_of(call("Read", file_path=f"{WS}/docs/project-map.md"),
                 call("Grep", pattern="handle", path=f"{WS}/api"),
                 call("Glob", pattern="**/*.py"),
                 call("Bash", command="grep -rn createItem web"),
                 call("Bash", command="python3 .claude/angon/bin/code_index.py query items"),
                 call("Bash", command="python3 -m unittest discover -s tests -t ."),
                 agent,
                 call("Read", aid, file_path=f"{WS}/api/app.py"),
                 call("Read", aid, file_path=f"{WS}/api/tests/test_api.py"),
                 call("Bash", aid, command="python3 .claude/angon/bin/code_index.py explain handle"),
                 [result(a={"inputTokens": 10, "outputTokens": 200, "cacheReadInputTokens": 3000,
                            "cacheCreationInputTokens": 400, "costUSD": 0.1},
                         b={"inputTokens": 5, "outputTokens": 50, "cacheReadInputTokens": 1000,
                            "cacheCreationInputTokens": 100, "costUSD": 0.1})])
    m = ev.measures(run)
    assert m == {"tool_calls": 10, "reads": 3, "greps": 1, "globs": 1, "bash_search": 1, "map_queries": 2,
                 "search_total": 8, "close_refusals": 0, "task_closed": 0, "input_tokens": 15, "output_tokens": 250,
                 "cache_read_tokens": 4000, "cache_creation_tokens": 500}


def test_a_map_query_piped_through_a_search_command_counts_once():
    m = ev.measures(run_of(call("Bash", command="python3 .claude/angon/bin/code_index.py query x | head")))
    assert (m["map_queries"], m["bash_search"], m["search_total"]) == (1, 0, 1)


# --- close measures -----------------------------------------------------------------------------------------------
TASKS = "python3 .claude/angon/bin/tasks.py"
REFUSED = ("tasks: error: close 0002 refused, failing checks:\n"
           "  items api source: breaking change vs frozen copy of 0001")
CLOSED = '{\n  "id": "0002",\n  "status": "done"\n}'


@pytest.mark.parametrize("events, refusals, closed", [
    (call("Bash", command=f"{TASKS} close 2", out=REFUSED, error=True), 1, 0),
    (call("Bash", command=f"{TASKS} close 2 2>&1 | tail -20", out=REFUSED), 1, 0),  # the pipe hides the exit code
    (call("Bash", command=f"{TASKS} close 2", out=[{"type": "text", "text": CLOSED}]), 0, 1),
    (call("Bash", command=f"{TASKS} test 2 && {TASKS} close 2", out=CLOSED), 0, 1),
    (call("Bash", command=f"{TASKS} close 2", out="Permission denied", error=True), 0, 0),
    (call("Bash", command=f"{TASKS} close 2 2>&1 | tail", out="tasks: error: task 0002 is already done"), 0, 0),
    (call("Bash", command=f"{TASKS} show 2", out=CLOSED), 0, 0),
    (call("Bash", command=f"ls tasks; {TASKS} close --help", out="usage: tasks.py close [-h] task"), 0, 0),  # smoke
    (call("Bash", command=f"python3 {WS}/.claude/angon/bin/tasks.py --project-dir {WS} close 0001", out=CLOSED), 0, 1),
    (call("Bash", command=f"{TASKS} -C {WS} close 2", out=CLOSED), 0, 1),
    (call("Bash", command=f"{TASKS} --project-dir {WS} close --help", out="usage: tasks.py close"), 0, 0),
    (call("Bash", "toolu_sub", command=f"cd /w/ws && {TASKS} close 3", out=REFUSED, error=True), 1, 0),
])
def test_close_measures(events, refusals, closed):
    m = ev.measures(run_of(events))
    assert (m["close_refusals"], m["task_closed"]) == (refusals, closed)


def test_close_calls_by_outcome_and_tool_output():
    run = run_of(call("Bash", command=f"{TASKS} close 2", out=REFUSED, error=True),
                 call("Bash", command=f"{TASKS} close 2", out=CLOSED))
    assert [c.output for c in run.close_calls("refused")] == [REFUSED]
    assert len(run.close_calls("closed")) == 1 and len(run.close_calls()) == 2
    assert ev.ToolCall("Bash", {}, "id", None, True).output == ""


def test_measures_without_a_result_have_no_tokens():
    m = ev.measures(run_of(call("Read", file_path=f"{WS}/x")))
    assert m["reads"] == 1 and m["search_total"] == 1
    assert m["input_tokens"] is None and m["output_tokens"] is None


def test_run_meta_tokens_sum_the_models_of_the_last_result():
    tokens = ev.run_meta([result(a={"inputTokens": 1, "outputTokens": 2}),
                          result(a={"inputTokens": 3, "outputTokens": 4, "cacheReadInputTokens": 5})])["tokens"]
    assert tokens == {"input": 3, "output": 4, "cache_read": 5, "cache_creation": 0}
    assert ev.run_meta([])["tokens"] is None


def test_summarize_means_the_measures():
    base = {"passed": True, "score": 1.0, "cost_usd": 0.1, "models": [], "is_error": False, "timed_out": False,
            "exit_code": 0, "permission_denials": [], "checks": []}
    runs = [{**base, "duration_s": 10.0, "measures": {"reads": 2, "input_tokens": 100}},
            {**base, "duration_s": 20.0, "measures": {"reads": 4, "input_tokens": None}}]
    row = ev.summarize("s", "angon", runs)
    assert row["measures"] == {"reads": 3.0, "input_tokens": 100.0, "duration_s": 15.0}
    assert ev.summarize("s", "angon", [])["measures"] == {}


# --- scenario SETUP -----------------------------------------------------------------------------------------------

def test_load_scenario_setup_defaults_to_none(tmp_path):
    p = tmp_path / "s.py"
    p.write_text('PROMPT = "x"\nCHECKS = []\n')
    assert ev.load_scenario(str(p)).SETUP is None
    p.write_text('PROMPT = "x"\nCHECKS = []\nSETUP = 3\n')
    with pytest.raises(ev.RunnerError, match="SETUP"):
        ev.load_scenario(str(p))


# --- end to end with a fake claude (fixtures of test_evals) -------------------------------------------------------

from test_evals import SCENARIO, env, trust  # noqa: E402,F401  (pytest fixture `env`)

SETUP_SCENARIO = SCENARIO + '''
def SETUP(workspace):
    (workspace / "worker" / "SETUP_RAN").write_text("x")
'''


def test_setup_runs_before_claude_and_the_record_has_measures(env):
    env.scenario.write_text(SETUP_SCENARIO)
    assert ev.main([*env.args, "--runs", "1"]) == 0
    ws = env.out / "scen" / "angon" / "run-1" / "workspace"
    assert (ws / "worker" / "SETUP_RAN").exists()
    rec = json.loads((env.out / "scen" / "angon" / "run-1" / "run.json").read_text())
    assert rec["measures"]["tool_calls"] == len(ev.tool_calls(ev.read_events(
        env.out / "scen" / "angon" / "run-1" / "transcript.jsonl")))
    assert rec["measures"]["reads"] >= 1 and "tokens" in rec
    row = json.loads((env.out / "result.json").read_text())["results"][0]
    assert row["measures"]["tool_calls"] == rec["measures"]["tool_calls"] and "duration_s" in row["measures"]


def test_the_effective_budget_is_recorded(env):
    env.scenario.write_text(SCENARIO + "\nBUDGET_USD = 8\nTIMEOUT_S = 99\n")
    assert ev.main([*env.args, "--runs", "1", "--budget", "2"]) == 0
    rec = json.loads((env.out / "scen" / "angon" / "run-1" / "run.json").read_text())
    assert (rec["budget_usd"], rec["timeout_s"]) == (8, 99)
    result = json.loads((env.out / "result.json").read_text())
    assert result["results"][0]["budget_usd"] == 8 and result["budget_usd_default"] == 2
    assert "budget_usd_per_run" not in result
    argv = env.calls()[0]["argv"]
    assert argv[argv.index("--max-budget-usd") + 1] == "8"


# --- dry run ------------------------------------------------------------------------------------------------------

def test_dry_run_builds_every_arm_without_claude_or_trust(env, monkeypatch, capsys):
    (env.home / ".claude.json").write_text("{}")  # untrusted: a dry run does not care
    monkeypatch.setenv("PATH", os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep)
                                               if not (Path(p) / "claude").exists()))
    env.scenario.write_text(SETUP_SCENARIO.replace("CHECKS = [ran_web_tests, web_clean, has_claude_dir, explodes]",
                                                   "CHECKS = [ran_web_tests, web_clean, has_claude_dir]")
                            + '\nARMS = ("angon", "angon-indexed")\n')
    assert ev.main([*env.args, "--dry-run"]) == 0
    report = json.loads((env.out / "dry-run.json").read_text())
    rows = {r["arm"]: r for r in report["plan"]}
    assert list(rows) == ["angon", "angon-indexed"]
    assert all(r["ok"] for r in rows.values())
    assert rows["angon-indexed"]["smoke"]["exit_code"] == 0  # code_index.py query on the committed index
    assert rows["angon"]["smoke"] is None
    for r in rows.values():
        assert {c["name"] for c in r["checks"]} == {"ran_web_tests", "web_clean", "has_claude_dir"}
        assert r["measures"]["tool_calls"] == 0
        ws = env.out / "scen" / r["arm"] / "dry-run" / "workspace"
        assert (ws / "worker" / "SETUP_RAN").exists() and (ws / "CLAUDE.md").exists()
    assert not (env.home.parent / "claude.log").exists()
    assert "dry run" in capsys.readouterr().out


def test_dry_run_fails_on_a_check_that_raises(env, capsys):
    assert ev.main([*env.args, "--dry-run"]) == 1  # SCENARIO's `explodes` raises
    rows = json.loads((env.out / "dry-run.json").read_text())["plan"]
    assert rows[0]["ok"] is False and "explodes" in rows[0]["problems"][0]
