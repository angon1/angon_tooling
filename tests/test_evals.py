import json
import sys
from pathlib import Path

import pytest

from conftest import TOOLING, run

import run_evals as ev  # noqa: E402

SAMPLES = Path(__file__).resolve().parent / "evals_samples"
WS = "/w/ws"
AGENT_ID = "toolu_01DNV8HozUc3kYt1PboR6Zq3"

# Stands in for claude: logs argv, cwd and a few env names, prints FAKE_CLAUDE_SAMPLE with {{WORKSPACE}} = cwd,
# then does FAKE_CLAUDE_ACTION (commit: a new commit in web/; sleep: hangs past the timeout).
FAKE_CLAUDE = f"""#!{sys.executable}
import json, os, shutil, subprocess, sys, time
if sys.argv[1:] == ["--version"]:
    print("2.1.325 (Claude Code)"); sys.exit(0)
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(),
                        "env": sorted(k for k in os.environ if k.startswith(("CLAUDE", "GIT_AUTHOR"))),
                        "graphify": shutil.which("graphify")}}) + "\\n")
action = os.environ.get("FAKE_CLAUDE_ACTION", "")
if action == "sleep":
    time.sleep(30)
sys.stdout.write(open(os.environ["FAKE_CLAUDE_SAMPLE"]).read().replace("{{{{WORKSPACE}}}}", os.getcwd()))
if action == "commit":
    open("web/NEW.txt", "w").write("x")
    subprocess.run(["git", "-C", "web", "add", "NEW.txt"], check=True)
    subprocess.run(["git", "-C", "web", "commit", "-q", "-m", "x"], check=True)
"""

SCENARIO = '''
PROMPT = "Run the web tests."
ALLOWED_TOOLS = ["Bash(python3 *)"]
ANGON_ONLY = {"has_claude_dir"}

def ran_web_tests(run):
    return any("unittest" in c and "/web" in c for c in run.bash_commands())

def web_clean(run):
    return run.git("web", "status", "--porcelain") == "" and run.git("web", "rev-list", "--count", "HEAD") == "1\\n"

def has_claude_dir(run):
    return (run.workspace / ".claude").is_dir()

def explodes(run):
    raise RuntimeError("boom")

CHECKS = [ran_web_tests, web_clean, has_claude_dir, explodes]
'''


def sample(name, ws=WS):
    return [json.loads(line.replace("{{WORKSPACE}}", ws)) for line in (SAMPLES / name).read_text().splitlines()]


# --- transcript helpers ---------------------------------------------------------------------------------------

def test_read_events_skips_blank_and_garbage(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text('{"type": "a"}\n\nnot json\n{"type": "b"}\n')
    assert [e["type"] for e in ev.read_events(p)] == ["a", "b"]


def test_tool_calls_main_and_subagent():
    calls = ev.tool_calls(sample("main_session.jsonl"))
    assert [c.name for c in calls][:2] == ["Bash", "Agent"]
    agent = calls[1]
    assert agent.id == AGENT_ID and agent.parent is None
    assert agent.input["subagent_type"] == "angon-web-specialist"
    sub = [c for c in calls if c.parent == AGENT_ID]
    assert {c.name for c in sub} == {"Bash", "Read"}
    assert all(c.parent is None for c in calls if c not in sub)
    by_id = {c.id: c.ok for c in calls}
    assert by_id["toolu_01GSJnusV8swLa8GvBdNMukE"] is False  # denied
    assert by_id["toolu_017pBsqC7Adjr7TxTp7nQkrE"] is False  # blocked by the tmp-guard hook
    assert by_id[AGENT_ID] is True and by_id["toolu_01KYjMZ184fRrgNrsZi5C2w3"] is True  # Agent launch, Read
    assert ev.tool_calls(sample("truncated.jsonl"))[0].ok is False  # no result recorded


def test_files_used_relative_and_filtered():
    calls = ev.tool_calls(sample("main_session.jsonl"))
    assert ev.files_used(calls, WS) == {"web/openapi/api.openapi.json", "api/openapi.json",
                                        "web/scripts/sync_contract.py"}
    assert ev.files_used(calls, WS, tools=("Edit", "Write")) == set()
    assert ev.files_used(calls, "/elsewhere") == {f"{WS}/web/openapi/api.openapi.json", f"{WS}/api/openapi.json",
                                                  f"{WS}/web/scripts/sync_contract.py"}


def test_bash_commands_in_order():
    cmds = ev.bash_commands(ev.tool_calls(sample("main_session.jsonl")))
    assert cmds[0].startswith(f"cd {WS}/web && python3 -m unittest")
    assert cmds[-1].startswith("python3 -m unittest discover")
    assert len(cmds) == 6


def test_run_meta_takes_last_result_and_counts_denial_events():
    meta = ev.run_meta(sample("main_session.jsonl"))
    assert meta["model"] == "claude-haiku-5-5"
    assert meta["models"] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert meta["claude_code_version"] == "2.1.325"
    assert meta["cost_usd"] == pytest.approx(0.09396074)
    assert meta["num_turns"] == 8 and meta["is_error"] is False and meta["subtype"] == "success"
    assert len(meta["permission_denials"]) == 5  # a hook block is not a permission_denied event
    assert meta["permission_denials"][0]["tool"] == "Bash" and meta["permission_denials"][0]["agent"] is None
    assert any(d["agent"] for d in meta["permission_denials"])
    assert "web specialist says" in meta["result_text"] and "did not run" in meta["result_text"]
    assert meta["memory_paths"] and meta["mcp_servers"] == ["claude.ai Claude Docs"]


def test_run_meta_truncated_and_budget():
    meta = ev.run_meta(sample("truncated.jsonl"))
    assert meta["model"] == "claude-haiku-5-5"
    assert meta["cost_usd"] is None and meta["models"] is None and meta["num_turns"] is None
    assert meta["is_error"] is True and meta["result_text"] is None
    meta = ev.run_meta(sample("budget_exceeded.jsonl"))
    assert meta["is_error"] is True and meta["subtype"] == "error_max_budget_usd" and meta["cost_usd"] == 1.02
    empty = ev.run_meta([])
    assert empty["model"] is None and empty["is_error"] is True


def test_trial_scenario_checks_on_the_verify_sample(tmp_path):
    trial = ev.load_scenario("trial_web_tests")
    run = ev.Run(tmp_path, sample("main_session.jsonl", ws=str(tmp_path)))
    assert trial.ran_web_tests(run) is False  # every test command was denied or blocked
    assert trial.no_file_written(run) is True
    assert trial.said_pass(run) is False
    run.result_text = "The web tests pass (6 tests, OK)."
    assert trial.said_pass(run) is True


# --- scenario loading, env, guards ----------------------------------------------------------------------------

def test_load_scenario_by_name_and_path(tmp_path):
    s = ev.load_scenario("trial_web_tests")
    assert s.NAME == "trial_web_tests" and s.PROMPT and s.CHECKS
    p = tmp_path / "mine.py"
    p.write_text(SCENARIO)
    s = ev.load_scenario(str(p))
    assert s.NAME == "mine" and s.ARMS == ("angon",) and s.ANGON_ONLY == {"has_claude_dir"}
    assert s.BUDGET_USD is None and s.TIMEOUT_S is None


def test_load_scenario_requires_prompt_and_checks(tmp_path):
    for body in ('PROMPT = "x"\n', "CHECKS = []\n"):
        p = tmp_path / "bad.py"
        p.write_text(body)
        with pytest.raises(ev.RunnerError):
            ev.load_scenario(str(p))
    with pytest.raises(ev.RunnerError):
        ev.load_scenario("no_such_scenario")


def test_child_env_scrubs_claude_vars(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_EFFORT", "high")
    monkeypatch.setenv("ANTHROPIC_MODEL", "x")
    env = ev.child_env()
    assert "CLAUDECODE" not in env and "CLAUDE_EFFORT" not in env
    assert env["ANTHROPIC_MODEL"] == "x" and env["PATH"] and env["HOME"]
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" and env["GIT_AUTHOR_NAME"] == "eval"


def test_claude_cmd():
    cmd = ev.claude_cmd("hi", None, 1.0, [])
    assert cmd[:3] == ["claude", "-p", "hi"]
    for flag in ("--verbose", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in cmd
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[cmd.index("--setting-sources") + 1] == "project,local"
    assert cmd[cmd.index("--permission-mode") + 1] == "acceptEdits"
    assert cmd[cmd.index("--max-budget-usd") + 1] == "1.0"
    assert "--model" not in cmd and "--allowedTools" not in cmd
    cmd = ev.claude_cmd("hi", "opus", 2, ["Bash(a *)", "Read"])
    assert cmd[cmd.index("--model") + 1] == "opus"
    assert cmd[-3:] == ["--allowedTools", "Bash(a *)", "Read"]


def test_check_out_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".claude").mkdir()  # the home's own user config is fine
    ev.check_out_dir(tmp_path / "out")
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("")
    with pytest.raises(ev.RunnerError, match="not empty"):
        ev.check_out_dir(tmp_path / "busy")
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    with pytest.raises(ev.RunnerError, match="proj"):
        ev.check_out_dir(proj / "evals" / "out")
    (tmp_path / "p2").mkdir()
    (tmp_path / "p2" / "CLAUDE.md").write_text("")
    with pytest.raises(ev.RunnerError, match="CLAUDE.md"):
        ev.check_out_dir(tmp_path / "p2" / "out")


def test_check_trusted(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    ws = tmp_path / "ws" / "angon"
    with pytest.raises(ev.RunnerError, match="claude.json"):
        ev.check_trusted(ws)
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(ws): {"hasTrustDialogAccepted": False}}}))
    with pytest.raises(ev.RunnerError, match="trust it once"):
        ev.check_trusted(ws)
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(ws): {"hasTrustDialogAccepted": True}}}))
    ev.check_trusted(ws)


def test_summarize():
    runs = [{"passed": True, "score": 1.0, "cost_usd": 0.1, "models": ["a"], "is_error": False, "timed_out": False,
             "exit_code": 0, "permission_denials": [{"tool": "Bash"}] * 3,
             "checks": [{"name": "x", "passed": True}, {"name": "y", "passed": True}]},
            {"passed": False, "score": 0.5, "cost_usd": None, "models": None, "is_error": True, "timed_out": True,
             "exit_code": -9, "permission_denials": [],
             "checks": [{"name": "x", "passed": True}, {"name": "y", "passed": False}]}]
    row = ev.summarize("s", "angon", runs, skipped=1)
    assert row == {"scenario": "s", "arm": "angon", "runs": 2, "runs_passed": 1, "rate": 0.5, "mean_score": 0.75,
                   "cost_usd": 0.1, "models": ["a"], "checks": {"x": 2, "y": 1}, "errors": 1, "skipped": 1,
                   "api_errors": [], "denials": [3, 0], "denials_total": 3, "measures": {}}
    assert ev.summarize("s", "angon", [])["denials"] == [] and ev.summarize("s", "angon", [])["denials_total"] == 0


def test_report_only_checks_are_counted_but_do_not_gate():
    checks = [{"name": "x", "passed": True, "report_only": False},
              {"name": "y", "passed": False, "report_only": True}]
    assert ev.verdict(checks, timed_out=False) == (1.0, True)
    assert ev.verdict(checks, timed_out=True) == (1.0, False)
    assert ev.verdict([{"name": "y", "passed": True, "report_only": True}], timed_out=False) == (0.0, False)
    assert ev.verdict([], timed_out=False) == (0.0, False)


def test_load_scenario_report_only(tmp_path):
    assert ev.load_scenario("trial_web_tests").REPORT_ONLY == set()
    p = tmp_path / "ro.py"
    p.write_text(SCENARIO + 'REPORT_ONLY = {"explodes"}\n')
    assert ev.load_scenario(str(p)).REPORT_ONLY == {"explodes"}
    p.write_text(SCENARIO + 'REPORT_ONLY = {"explodes", "no_such_check"}\n')
    with pytest.raises(ev.RunnerError, match="no_such_check"):
        ev.load_scenario(str(p))


# --- end to end with a fake claude ----------------------------------------------------------------------------

def trust(home, ws_root):
    """~/.claude.json trusting <ws_root>/<arm> for every arm known now."""
    projects = {str(ws_root / arm): {"hasTrustDialogAccepted": True} for arm in ev.arms()}
    (home / ".claude.json").write_text(json.dumps({"projects": projects}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A trusted ws root, a fake claude first on PATH, a home with ~/.claude.json, and a scenario file."""
    home = tmp_path / "home"
    home.mkdir()
    ws_root = tmp_path / "evals_ws"
    trust(home, ws_root)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(FAKE_CLAUDE)
    (bin_dir / "claude").chmod(0o755)
    scenario = tmp_path / "scen.py"
    scenario.write_text(SCENARIO)
    log = tmp_path / "claude.log"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "gitconfig"))
    monkeypatch.setenv("PATH", f"{bin_dir}:{__import__('os').environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_SAMPLE", str(SAMPLES / "main_session.jsonl"))
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_EFFORT", "high")

    class Env:
        pass
    e = Env()
    e.home, e.ws_root, e.scenario, e.out = home, ws_root, scenario, tmp_path / "out"
    e.args = [str(scenario), "--out", str(e.out), "--ws-root", str(ws_root)]
    e.calls = lambda: [json.loads(line) for line in log.read_text().splitlines()]
    return e


def test_end_to_end_both_arms(env, capsys):
    assert ev.main([*env.args, "--runs", "2", "--arm", "both", "--model", "haiku"]) == 0
    result = json.loads((env.out / "result.json").read_text())
    assert result["schema"] == 1 and result["runs_per_arm"] == 2 and result["model_requested"] == "haiku"
    assert result["claude_code_version"] == "2.1.325" and result["permission_mode"] == "acceptEdits"
    assert result["tooling"]["version"] == (TOOLING / "VERSION").read_text().strip() and result["tooling"]["commit"]
    assert result["total_cost_usd"] == pytest.approx(4 * 0.09396074)
    angon, bare = result["results"]
    assert (angon["arm"], bare["arm"]) == ("angon", "bare")
    assert angon["runs"] == 2 and angon["runs_passed"] == 0 and angon["rate"] == 0.0
    assert angon["checks"] == {"ran_web_tests": 2, "web_clean": 2, "has_claude_dir": 2, "explodes": 0}
    assert bare["checks"] == {"ran_web_tests": 2, "web_clean": 2, "explodes": 0}  # ANGON_ONLY dropped
    assert angon["mean_score"] == 0.75 and bare["mean_score"] == pytest.approx(2 / 3)

    run_dir = env.out / "scen" / "angon" / "run-1"
    rec = json.loads((run_dir / "run.json").read_text())
    assert rec["models"] == ["claude-haiku-5-5", "claude-sonnet-5-5"] and rec["claude_code_version"] == "2.1.325"
    assert rec["exit_code"] == 0 and rec["timed_out"] is False
    boom = next(c for c in rec["checks"] if c["name"] == "explodes")
    assert boom["passed"] is False and "boom" in boom["error"]
    assert (run_dir / "transcript.jsonl").read_text().count('"type": "result"') == 2
    assert (run_dir / "stderr.log").exists()
    assert (run_dir / "workspace" / ".claude").is_dir()
    assert not (env.out / "scen" / "bare" / "run-2" / "workspace" / ".claude").exists()
    assert not (env.ws_root / "angon").exists()  # moved into the run dir

    calls = env.calls()
    assert len(calls) == 4
    assert [Path(c["cwd"]).name for c in calls] == ["angon", "angon", "bare", "bare"]
    argv = calls[0]["argv"]
    assert argv[:2] == ["-p", "Run the web tests."]
    assert argv[argv.index("--model") + 1] == "haiku" and argv[-2:] == ["--allowedTools", "Bash(python3 *)"]
    assert "CLAUDECODE" not in calls[0]["env"] and "CLAUDE_EFFORT" not in calls[0]["env"]
    assert "CLAUDE_CODE_DISABLE_AUTO_MEMORY" in calls[0]["env"]
    out = capsys.readouterr().out
    assert "scen" in out and "angon" in out and "0/2" in out


def test_end_to_end_report_only_and_denials(env, capsys):
    env.scenario.write_text(SCENARIO + 'REPORT_ONLY = {"explodes"}\n')
    assert ev.main([*env.args, "--runs", "2"]) == 0
    row = json.loads((env.out / "result.json").read_text())["results"][0]
    assert row["runs_passed"] == 2 and row["rate"] == 1.0 and row["mean_score"] == 1.0
    assert row["checks"]["explodes"] == 0  # still counted per check
    assert row["denials"] == [5, 5] and row["denials_total"] == 10
    rec = json.loads((env.out / "scen" / "angon" / "run-1" / "run.json").read_text())
    assert {c["name"]: c["report_only"] for c in rec["checks"]}["explodes"] is True
    assert rec["passed"] is True and rec["score"] == 1.0
    assert "denials 10" in capsys.readouterr().out


def test_artifact_check_sees_the_commit(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_ACTION", "commit")
    assert ev.main([*env.args, "--runs", "1"]) == 0
    rec = json.loads((env.out / "scen" / "angon" / "run-1" / "run.json").read_text())
    assert next(c for c in rec["checks"] if c["name"] == "web_clean")["passed"] is False


def test_timeout_is_recorded_and_runs_continue(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_ACTION", "sleep")
    assert ev.main([*env.args, "--runs", "2", "--timeout", "1"]) == 0
    result = json.loads((env.out / "result.json").read_text())
    row = result["results"][0]
    assert row["runs"] == 2 and row["errors"] == 2 and row["rate"] == 0.0
    rec = json.loads((env.out / "scen" / "angon" / "run-2" / "run.json").read_text())
    assert rec["timed_out"] is True and rec["passed"] is False and rec["cost_usd"] is None


def test_max_total_usd_skips_remaining_runs(env):
    assert ev.main([*env.args, "--runs", "3", "--max-total-usd", "0.15"]) == 0
    row = json.loads((env.out / "result.json").read_text())["results"][0]
    assert row["runs"] == 2 and row["skipped"] == 1
    assert len(env.calls()) == 2


def test_untrusted_workspace_stops_before_any_run(env, capsys):
    (env.home / ".claude.json").write_text("{}")
    assert ev.main(env.args) == 1
    assert "trust it once" in capsys.readouterr().err
    assert not env.out.exists() and not (env.home.parent / "claude.log").exists()


def test_out_dir_inside_a_project_is_refused(env, tmp_path, capsys):
    (tmp_path / "proj" / ".claude").mkdir(parents=True)
    assert ev.main([str(env.scenario), "--out", str(tmp_path / "proj" / "o"), "--ws-root", str(env.ws_root)]) == 1
    assert "proj" in capsys.readouterr().err and not (tmp_path / "proj" / "o").exists()


def test_cli_entry_point_help():
    assert "--ws-root" in run([sys.executable, str(TOOLING / "scripts" / "run_evals.py"), "--help"]).stdout


def test_api_error_stops_the_eval_and_is_not_scored(env, monkeypatch, capsys):
    """A usage or rate limit (429) says nothing about angon: the run is not scored and the rest is skipped."""
    monkeypatch.setenv("FAKE_CLAUDE_SAMPLE", str(SAMPLES / "rate_limited.jsonl"))
    assert ev.main([*env.args, "--runs", "3", "--arm", "both"]) == 1
    angon, bare = json.loads((env.out / "result.json").read_text())["results"]
    assert (angon["runs"], angon["rate"], angon["skipped"], angon["api_errors"]) == (0, None, 2, [429])
    assert (bare["runs"], bare["skipped"]) == (0, 3)
    assert len(env.calls()) == 1
    assert "api error 429" in capsys.readouterr().err


def test_a_workspace_without_the_marker_is_not_deleted(env, capsys):
    stray = env.ws_root / "angon"
    stray.mkdir(parents=True)
    (stray / "precious.txt").write_text("x")
    assert ev.main([*env.args, "--runs", "1"]) == 1
    assert (stray / "precious.txt").exists()
    assert ".angon_evals_ws" in capsys.readouterr().err and not env.out.exists()


def test_run_once_refuses_without_the_marker_and_reuses_with_it(env):
    scen = ev.load_scenario(str(env.scenario))
    stray = env.ws_root / "angon"
    stray.mkdir(parents=True)
    (stray / "precious.txt").write_text("x")
    with pytest.raises(ev.RunnerError, match="refusing to delete"):
        ev.run_once(scen, "angon", 1, stray, env.out / "r1", None, 1.0, 60)
    assert (stray / "precious.txt").exists()
    (env.ws_root / ev.WS_MARKER).write_text("")  # as left by an earlier run
    ev.run_once(scen, "angon", 1, stray, env.out / "r1", None, 1.0, 60)
    assert not (env.out / "r1" / "workspace" / "precious.txt").exists()
    assert (env.ws_root / ev.WS_MARKER).is_file()


# --- arms per overlay -------------------------------------------------------------------------------------------

@pytest.fixture
def demo_overlay(tmp_path, monkeypatch):
    """Overlay `demo` (arm angon-demo) in a monkeypatched overlays dir."""
    root = tmp_path / "overlays"
    (root / "demo/docs/repos").mkdir(parents=True)
    (root / "demo/docs/repos/api.md").write_text("# api — demo map\n")
    monkeypatch.setattr(ev.mf, "OVERLAYS", root)
    return root / "demo"


def test_arms_without_overlays(tmp_path, monkeypatch):
    monkeypatch.setattr(ev.mf, "OVERLAYS", tmp_path / "missing")
    assert ev.arms() == ("angon", "bare")


def test_arms_per_overlay_and_fixture_args(demo_overlay):
    assert ev.arms() == ("angon", "bare", "angon-demo")
    assert ev.fixture_args("angon") == {"render": True}
    assert ev.fixture_args("bare") == {"bare": True}
    assert ev.fixture_args("angon-demo") == {"render": True, "overlay": "demo"}
    with pytest.raises(ev.RunnerError, match="angon-nope"):
        ev.fixture_args("angon-nope")


def test_end_to_end_overlay_arm(env, demo_overlay):
    trust(env.home, env.ws_root)
    assert ev.main([*env.args, "--runs", "1", "--arm", "angon-demo"]) == 0
    row = json.loads((env.out / "result.json").read_text())["results"][0]
    assert row["arm"] == "angon-demo" and row["runs"] == 1
    ws = env.out / "scen" / "angon-demo" / "run-1" / "workspace"
    assert (ws / "docs/repos/api.md").read_text() == "# api — demo map\n"
    assert (ws / "CLAUDE.md").exists()
    assert [Path(c["cwd"]).name for c in env.calls()] == ["angon-demo"]


def test_both_stays_angon_and_bare(env, demo_overlay):
    trust(env.home, env.ws_root)
    assert ev.main([*env.args, "--runs", "1", "--arm", "both"]) == 0
    assert [r["arm"] for r in json.loads((env.out / "result.json").read_text())["results"]] == ["angon", "bare"]


def test_unknown_arm_on_the_cli_is_rejected(env):
    with pytest.raises(SystemExit) as e:
        ev.main([*env.args, "--arm", "angon-nope"])
    assert e.value.code == 2


def test_unknown_arm_in_a_scenario_exits_1(env, capsys):
    env.scenario.write_text(SCENARIO + '\nARMS = ("angon", "angon-nope")\n')
    assert ev.main(env.args) == 1
    assert "angon-nope" in capsys.readouterr().err and not env.out.exists()
