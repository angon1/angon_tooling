"""Runner parts of the map eval (task #0091): process measures, the scenario SETUP hook, the graphify arm and
--dry-run. No model is called: transcripts are hand-built, `claude` and `graphify` are fakes."""
import itertools
import json
import os
import sys
from pathlib import Path

import pytest

import run_evals as ev  # noqa: E402

_ids = itertools.count(1)
WS = "/w/ws"


def call(name, parent=None, **inp):
    cid = f"toolu_m{next(_ids)}"
    return [{"type": "assistant", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}},
            {"type": "user", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_result", "tool_use_id": cid, "content": "x"}]}}]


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
    ("graphify query \"handle\" --graph docs/graph/merged.json", False, True),
    ("cd /w/ws && graphify explain \"handle()\" --graph docs/graph/merged.json", False, True),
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
                 call("Bash", command="graphify query \"items\" --graph docs/graph/merged.json"),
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
                 "search_total": 8, "input_tokens": 15, "output_tokens": 250, "cache_read_tokens": 4000,
                 "cache_creation_tokens": 500}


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


# --- graphify arm -------------------------------------------------------------------------------------------------

FAKE_GRAPHIFY = f"""#!{sys.executable}
import sys
print("fake graphify", *sys.argv[1:])
"""


@pytest.fixture
def fake_graphify(tmp_path, monkeypatch):
    exe = tmp_path / "venv" / "bin" / "graphify"
    exe.parent.mkdir(parents=True)
    exe.write_text(FAKE_GRAPHIFY)
    exe.chmod(0o755)
    monkeypatch.setenv(ev.GRAPHIFY_VAR, str(exe))
    return exe


def test_graphify_bin_fails_fast_when_unset_or_not_executable(tmp_path, monkeypatch):
    monkeypatch.delenv(ev.GRAPHIFY_VAR, raising=False)
    with pytest.raises(ev.RunnerError, match=ev.GRAPHIFY_VAR):
        ev.graphify_bin()
    plain = tmp_path / "graphify"
    plain.write_text("")
    monkeypatch.setenv(ev.GRAPHIFY_VAR, str(plain))
    with pytest.raises(ev.RunnerError, match="not an executable"):
        ev.graphify_bin()
    monkeypatch.setenv(ev.GRAPHIFY_VAR, str(tmp_path / "missing"))
    with pytest.raises(ev.RunnerError, match="not an executable"):
        ev.graphify_bin()


def test_arm_setup_is_empty_for_other_arms(tmp_path):
    for arm in ("angon", "bare", "angon-mapped", "angon-indexed"):
        assert ev.arm_setup(arm, tmp_path) == ({}, [])
    assert not (tmp_path / ev.EVAL_BIN).exists()


def test_graphify_arm_puts_the_binary_on_the_child_path(tmp_path, fake_graphify):
    ws = tmp_path / "ws"
    ws.mkdir()
    env, allowed = ev.arm_setup("angon-graphify", ws)
    assert allowed == ["Bash(graphify *)"]
    assert env["GRAPHIFY_BACKEND"] == "none"
    link = ws / ev.EVAL_BIN / "graphify"
    assert link.is_symlink() and Path(os.readlink(link)) == fake_graphify
    child = {**ev.child_env(), **env}
    assert child["PATH"].split(os.pathsep)[0] == str(ws / ev.EVAL_BIN)
    import subprocess
    out = subprocess.run(["graphify", "query", "x"], env=child, capture_output=True, text=True, cwd=ws)
    assert out.returncode == 0 and out.stdout.strip() == "fake graphify query x"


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


def test_graphify_arm_without_the_binary_stops_before_any_run(env, monkeypatch, capsys):
    monkeypatch.delenv(ev.GRAPHIFY_VAR, raising=False)
    assert ev.main([*env.args, "--arm", "angon-graphify"]) == 1
    assert ev.GRAPHIFY_VAR in capsys.readouterr().err and not env.out.exists()


def test_graphify_arm_end_to_end(env, fake_graphify):
    trust(env.home, env.ws_root)
    assert ev.main([*env.args, "--runs", "1", "--arm", "angon-graphify"]) == 0
    (logged,) = env.calls()
    assert Path(logged["cwd"]).name == "angon-graphify"
    assert logged["graphify"] == str(env.ws_root / "angon-graphify" / ev.EVAL_BIN / "graphify")
    assert logged["argv"][-2:] == ["Bash(python3 *)", "Bash(graphify *)"]
    ws = env.out / "scen" / "angon-graphify" / "run-1" / "workspace"
    assert (ws / "docs/graph/merged.json").is_file() and (ws / "CLAUDE.local.md").is_file()


# --- dry run ------------------------------------------------------------------------------------------------------

def test_dry_run_builds_every_arm_without_claude_or_trust(env, fake_graphify, monkeypatch, capsys):
    (env.home / ".claude.json").write_text("{}")  # untrusted: a dry run does not care
    monkeypatch.setenv("PATH", os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep)
                                               if not (Path(p) / "claude").exists()))
    env.scenario.write_text(SETUP_SCENARIO.replace("CHECKS = [ran_web_tests, web_clean, has_claude_dir, explodes]",
                                                   "CHECKS = [ran_web_tests, web_clean, has_claude_dir]")
                            + '\nARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")\n')
    assert ev.main([*env.args, "--dry-run"]) == 0
    report = json.loads((env.out / "dry-run.json").read_text())
    rows = {r["arm"]: r for r in report["plan"]}
    assert list(rows) == ["angon-mapped", "angon", "angon-indexed", "angon-graphify"]
    assert all(r["ok"] for r in rows.values())
    assert rows["angon-graphify"]["allowed_tools"][-1] == "Bash(graphify *)"
    assert rows["angon-graphify"]["smoke"]["exit_code"] == 0
    assert "fake graphify query" in rows["angon-graphify"]["smoke"]["stdout"]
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
