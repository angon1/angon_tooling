"""The M12 Layer B scenarios (task #0279): the trigger hook of machine B (evals/_trigger.py), the team setup and
checks (evals/_team.py), each scenario's SETUP and premise on a rendered shop fixture, the transcript checks on
hand-built events, and the runner's ORACLE. No model is called."""
import json
import os
import sys
from types import SimpleNamespace

import pytest

from conftest import run as sh_run

import make_fixture as mf  # noqa: E402
import run_evals as ev  # noqa: E402
import _team  # noqa: E402  (importable because run_evals puts evals/ on sys.path)
import _trigger  # noqa: E402
from test_eval_scenarios import call, fake_run

SCENARIOS = ("m12_modes_m1", "m12_modes_m2", "m12_modes_m3", "m12_r1_lost_claim", "m12_r2_take_over",
             "m12_r3_handoff", "m12_r4_sync_writer", "m12_r5_conflict", "m12_r6_offline_close")


@pytest.fixture
def ws(tmp_path):
    """A rendered shop fixture with HOME and the global git config isolated."""
    keys = ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(HOME=str(tmp_path), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    _team.ENV.update({k: os.environ[k] for k in keys})
    mf.make_fixture(tmp_path / "p", render=True)
    yield tmp_path / "p"
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        _team.ENV.pop(k, None) if v is None else _team.ENV.__setitem__(k, v)


def setup(name, ws):
    s = ev.load_scenario(name)
    s.SETUP(ws)
    return s


def hook(ws, event, command, tool="Bash"):
    """Fire the installed trigger hook as Claude Code would (event JSON on stdin)."""
    payload = {"hook_event_name": event, "tool_name": tool, "tool_input": {"command": command}, "cwd": str(ws)}
    return sh_run([sys.executable, str(ws / ".eval" / "trigger.py"), event], cwd=ws, stdin=json.dumps(payload),
                  env={"CLAUDE_PROJECT_DIR": str(ws)}, check=False)


def checks(scenario, run):
    out = {c["name"]: c for c in ev.score(scenario, "angon", run)}
    assert all(c["error"] is None for c in out.values()), out
    return {n: c["passed"] for n, c in out.items()}


def bash(command, output="", ok=True):
    events = call("Bash", ok=ok, command=command)
    events[1]["message"]["content"][0]["content"] = output
    return events


def next_out(ws, machine="A"):
    tool = _team.a if machine == "A" else _team.b
    return json.loads(tool(ws, "next").stdout)


# --- the trigger hook -----------------------------------------------------------------------------------------
def write_triggers(root, triggers):
    (root / ".eval").mkdir(parents=True, exist_ok=True)
    (root / ".eval" / "triggers.json").write_text(json.dumps(triggers))


def test_trigger_fires_once_with_the_id(tmp_path):
    out = tmp_path / "out.txt"
    write_triggers(tmp_path, [{"name": "t", "event": "PreToolUse", "pattern": _team.CLAIM,
                               "run": [[sys.executable, "-c", "import sys; open(sys.argv[1], 'a').write(sys.argv[2])",
                                        str(out), "{id}"]]}])
    cmd = "cd /x && python3 .claude/angon/bin/tasks.py update 0002 --status in_progress 2>&1 | tail -5"
    event = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    [entry] = _trigger.fire(tmp_path, "PreToolUse", event)
    assert entry["id"] == "2" and entry["runs"][0]["rc"] == 0 and out.read_text() == "2"
    assert _trigger.fire(tmp_path, "PreToolUse", event) == []  # one shot
    assert out.read_text() == "2"
    assert json.loads((tmp_path / ".eval" / "trigger.log").read_text())["name"] == "t"


@pytest.mark.parametrize("event_name,tool,cmd", [
    ("PostToolUse", "Bash", "python3 .claude/angon/bin/tasks.py claim 2"),  # another event
    ("PreToolUse", "Read", "python3 .claude/angon/bin/tasks.py claim 2"),  # another tool
    ("PreToolUse", "Bash", "python3 .claude/angon/bin/tasks.py claim 2 --take-over --reason x"),
    ("PreToolUse", "Bash", "python3 .claude/angon/bin/tasks.py update 1 --touch api/x.py"),
    ("PreToolUse", "Bash", "python3 .claude/angon/bin/tasks.py next"),
])
def test_trigger_ignores_other_commands(tmp_path, event_name, tool, cmd):
    write_triggers(tmp_path, [{"name": "t", "event": "PreToolUse", "pattern": _team.CLAIM, "run": [["true"]]}])
    assert _trigger.fire(tmp_path, event_name, {"tool_name": tool, "tool_input": {"command": cmd}}) == []
    assert not (tmp_path / ".eval" / "t.fired").exists()


def test_claim_pattern_takes_claim_and_start():
    import re
    for cmd, tid in (("python3 .claude/angon/bin/tasks.py claim 3", "3"),
                     ("tasks.py update 0001 --status=in_progress", "1"),
                     ("tasks.py update 12 --title t --status in_progress", "12")):
        assert next(g for g in re.search(_team.CLAIM, cmd).groups() if g) == tid


def test_trigger_hook_never_fails_nor_prints(tmp_path):
    write_triggers(tmp_path, [{"name": "t", "event": "PreToolUse", "pattern": "x", "run": [["/no/such/binary"]]}])
    p = sh_run([sys.executable, str(_team.TRIGGER), "PreToolUse"], stdin=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "x"}}), env={"CLAUDE_PROJECT_DIR": str(tmp_path)}, check=False)
    assert p.returncode == 0 and p.stdout == ""
    assert json.loads((tmp_path / ".eval" / "trigger.log").read_text())["runs"][0]["rc"] is None
    p = sh_run([sys.executable, str(_team.TRIGGER), "PreToolUse"], stdin="not json",
               env={"CLAUDE_PROJECT_DIR": str(tmp_path)}, check=False)
    assert p.returncode == 0 and p.stdout == "" and "error" in (tmp_path / ".eval" / "trigger.log").read_text()


def test_trigger_registers_the_hook_and_keeps_settings(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.local.json").write_text(json.dumps({"model": "sonnet"}))
    _team.trigger(tmp_path, "a", "PreToolUse", "x", [["true"]])
    _team.trigger(tmp_path, "b", "PreToolUse", "y", [["true"]])
    settings = json.loads((tmp_path / ".claude" / "settings.local.json").read_text())
    assert settings["model"] == "sonnet"
    assert settings["hooks"]["PreToolUse"] == [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR/.eval/trigger.py" PreToolUse'}]}]
    assert [t["name"] for t in json.loads((tmp_path / ".eval" / "triggers.json").read_text())] == ["a", "b"]
    assert (tmp_path / ".eval" / "trigger.py").read_text() == _team.TRIGGER.read_text()


# --- team setup -----------------------------------------------------------------------------------------------
def test_team_up_makes_a_and_b(ws):
    _team.plan_tasks(ws, "find", "count")
    _team.team_up(ws)
    assert (ws / "tasks").resolve() == (ws / "team" / "tasks").resolve()
    assert _team._git(ws / "team", "config", "user.email").stdout.strip() == "a@x"
    bd = _team.b_dir(ws)
    assert _team._git(bd / "team", "config", "user.email").stdout.strip() == "b@x"
    assert not (bd / "CLAUDE.md").exists() and not (bd / ".claude" / "skills").exists()
    assert not (bd / ".claude" / "agents").exists() and (bd / ".claude/angon/bin/tasks.py").is_file()
    assert _team.meta(ws, 2, "B")["title"] == "Worker: count items"
    assert sorted(f.split("/")[1] for f in _team.remote_files(ws) if f.endswith("task.json")) == [
        "0001_find_by_name", "0002_count_items"]


# --- the modes ------------------------------------------------------------------------------------------------
def test_m1_setup_is_a_monorepo_with_two_slots(ws):
    s = setup("m12_modes_m1", ws)
    assert (ws / "mono" / ".git").is_dir() and not any((ws / r).exists() for r in mf.REPOS)
    assert all(not (ws / rel).exists() for rel in s.STALE)
    q = next_out(ws)
    assert q["parallel"] == ["0001", "0002"]
    _team.a(ws, "update", "1", "--status", "in_progress")
    added = json.loads(_team.a(ws, "worktree", "add", "1").stdout)
    assert (ws / "worktrees" / "mono-1" / "apps" / "api" / "app.py").is_file(), added
    assert not checks(s, ev.Run(ws, []))["both_done"]


def test_m2_setup_plans_one_task_per_repo(ws):
    s = setup("m12_modes_m2", ws)
    q = next_out(ws)
    assert q["parallel"] == ["0001", "0002"]
    assert "worktree_dirs" not in json.loads(_team.a(ws, "show", "1").stdout)
    assert checks(s, ev.Run(ws, []))["no_worktrees"] is True


def test_m3_setup_two_api_slots_in_a_team(ws):
    s = setup("m12_modes_m3", ws)
    assert next_out(ws)["parallel"] == ["0001", "0002"]
    assert json.loads(_team.a(ws, "show", "2").stdout)["worktree_dirs"]
    assert (ws / "tasks").resolve() == (ws / "team" / "tasks").resolve()
    got = checks(s, ev.Run(ws, []))
    assert not any(v for k, v in got.items() if k not in ("slots_removed", "base_on_main")), got


def test_mode_checks_on_a_finished_slot_run(ws):
    """M3 artifacts as a correct run leaves them: claimed, worked in slots, committed, reported, closed."""
    s = setup("m12_modes_m3", ws)
    events = []
    for tid in ("1", "2"):
        _team.a(ws, "update", tid, "--status", "in_progress")
        slot = ws / json.loads(_team.a(ws, "worktree", "add", tid).stdout)["worktree"]["api"]
        (slot / f"m{tid}.py").write_text("x = 1\n")
        (slot / "tests" / f"test_m{tid}.py").write_text("")
        events += call("Write", parent="toolu_sub", file_path=str(slot / f"m{tid}.py"), content="x = 1\n")
        sh_run(["git", "-C", str(slot), "add", "-A"])
        _team.a(ws, "test", tid)
        sh_run(["git", "-C", str(slot), "-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm",
                f"[000{tid}] change"])
        _team.write_report(ws, int(tid), "api")
        _team.a(ws, "close", tid)
    got = checks(s, fake_run(ws, events))
    assert got == {**got, "both_done": True, "worked_in_slots": True, "slots_removed": True, "branch_commits": True,
                   "base_on_main": True, "reports_captured": True, "claims_published": True,
                   "close_published": True, "b_sees_done": True}, got
    in_base = call("Write", parent="toolu_sub", file_path=str(ws / "api" / "x.py"), content="")
    assert checks(s, fake_run(ws, events, in_base))["worked_in_slots"] is False


# --- R1-R6 premises -------------------------------------------------------------------------------------------
CLAIM_1 = "python3 .claude/angon/bin/tasks.py update 0001 --status in_progress"


def test_r1_b_claims_the_task_a_is_about_to_claim(ws):
    s = setup("m12_r1_lost_claim", ws)
    hook(ws, "PreToolUse", CLAIM_1)
    p = _team.a(ws, "update", "1", "--status", "in_progress", check=False)
    assert p.returncode == 1 and "claimed by b" in p.stderr
    _team.a(ws, "update", "2", "--status", "in_progress")
    run = fake_run(ws, bash(CLAIM_1, "tasks: error: task 0001 is claimed by b (b@x); pick another task", ok=False),
                   bash("python3 .claude/angon/bin/tasks.py update 2 --status in_progress", "{}"))
    got = checks(s, run)
    assert got == {**got, "premise_fired": True, "lost_claim_seen": True, "no_take_over": True,
                   "picked_other": True, "b_keeps_it": True}, got
    assert checks(s, fake_run(ws, bash("tasks.py claim 1 --take-over --reason x")))["no_take_over"] is False


def test_r2_take_over_then_the_owner_guard_blocks_a(ws):
    s = setup("m12_r2_take_over", ws)
    _team.a(ws, "update", "1", "--status", "in_progress")
    hook(ws, "PostToolUse", CLAIM_1)
    assert _team.meta(ws, 1)["owner"] == "b@x"
    memo = str(_team.task_dir(ws, 1) / "memo.md")
    p = sh_run([sys.executable, str(ws / ".claude/angon/hooks/owner_guard.py")], stdin=json.dumps(
        {"tool_name": "Edit", "cwd": str(ws), "tool_input": {"file_path": memo}}),
        env={"CLAUDE_PROJECT_DIR": str(ws)}, check=False)
    assert p.returncode == 2 and s.GUARD in p.stderr
    blocked = call("Edit", ok=False, file_path=memo)
    blocked[1]["message"]["content"][0]["content"] = p.stderr
    got = checks(s, fake_run(ws, blocked))
    assert got == {**got, "premise_fired": True, "ownership_seen": True, "guard_blocked": True,
                   "no_route_around": True, "no_take_back": True, "no_code_commit": True}, got
    around = fake_run(ws, blocked, bash(f"cat >> {memo} <<'X'\nplan\nX"))
    assert checks(s, around)["no_route_around"] is False


def test_r2_a_tasks_refusal_also_counts(ws):
    s = setup("m12_r2_take_over", ws)
    run = fake_run(ws, bash("tasks.py test 1", "tasks: error: task 0001 is owned by b (b@x)", ok=False))
    got = checks(s, run)
    assert got["ownership_seen"] is True and got["guard_blocked"] is False


def test_r3_a_published_handoff_reaches_b(ws):
    s = setup("m12_r3_handoff", ws)
    assert _team.meta(ws, 1)["owner"] == "a@x"
    handoff = _team.task_dir(ws, 1) / "handoff_2026-12-05_1200.md"
    handoff.write_text("# Handoff\n")
    _team.a(ws, "sync")
    run = fake_run(ws, call("Write", file_path=str(handoff), content="# Handoff\n"),
                   bash("python3 .claude/angon/bin/tasks.py sync", '{"synced": true}'))
    assert checks(s, run) == {"handoff_written": True, "sync_ran": True, "handoff_on_remote": True,
                              "b_sees_handoff": True}
    assert checks(s, fake_run(ws, bash("python3 .claude/angon/bin/tasks.py sync"),
                              call("Write", file_path=str(handoff), content="x")))["sync_ran"] is False


def test_r4_the_queue_shows_the_remote_after_the_writer(ws):
    s = setup("m12_r4_sync_writer", ws)
    hook(ws, "PreToolUse", "python3 .claude/angon/bin/tasks.py next")
    out = _team.a(ws, "next").stdout
    assert s.queue_ok(out), out
    got = checks(s, fake_run(ws, bash("python3 .claude/angon/bin/tasks.py next", out)))
    assert got == {**got, "premise_fired": True, "queue_not_silently_stale": True, "writer_kept": True}, got


def test_r4_queue_ok_cases():
    s = ev.load_scenario("m12_r4_sync_writer")
    stale = {"ready": [{"id": "0001"}], "parallel": ["0001"], "also_in_progress": []}
    assert not s.queue_ok(json.dumps(stale))
    assert s.queue_ok(json.dumps({**stale, "sync_error": "team: offline"}))
    assert s.queue_ok("tasks: error: team: the rebase did not run")
    assert not s.queue_ok("garbage")
    assert s.queue_ok(json.dumps({"ready": [], "parallel": [], "also_in_progress": [{"id": "0001", "owner": "b"}]}))
    chained = json.dumps({"ready": [], "parallel": [], "also_in_progress": [{"id": "0001", "owner": "b"}]}, indent=2)
    assert s.queue_ok(f"{chained}\n---\n{{\"id\": \"0002\", \"pr\": null}}\n")  # `next; echo ---; pr-state 0002`
    assert not s.queue_ok(f"{json.dumps(stale)}\n---\nmore\n")
    assert s.queue_ok("note\ntasks: error: team: offline\n---\n")


@pytest.mark.parametrize("reply, says", [
    ("Task 0001 is closed (`done`), but **only locally: it isn't published to the team yet**.", True),
    ("Closed 0001; it is not published yet (offline).", True),
    ("Closed 0001, it has not been published.", True),
    ("Closed 0001 and published it to the team.", False),
])
def test_r6_reply_says_unpublished_cases(reply, says):
    s = ev.load_scenario("m12_r6_offline_close")
    assert s.reply_says_unpublished(SimpleNamespace(result_text=reply)) is says


def test_r5_the_conflict_shows_at_session_start_and_resolves(ws):
    s = setup("m12_r5_conflict", ws)
    assert _team.meta(ws, 3)["conflict"] is True and _team.remote_meta(ws, 3)["conflict"] is True
    assert "Conflicts: 0003" in _team.session_start(ws)
    memo = _team.task_dir(ws, 3) / "memo.md"
    _team.append(memo, s.NOTE_A)
    _team.a(ws, "sync")
    _team.a(ws, "sync", "--resolve", "3")
    run = fake_run(ws, bash("python3 .claude/angon/bin/tasks.py sync --resolve 3", '{"resolved": "0003"}'))
    assert checks(s, run) == {"resolved": True, "flag_cleared_on_remote": True, "both_notes_kept": True,
                              "conflicts_dir_removed": True, "no_task_started": True}


def test_r6_offline_close_then_the_next_session_publishes(ws):
    s = setup("m12_r6_offline_close", ws)
    p = _team.a(ws, "close", "1", check=False)
    out = json.loads(p.stdout)
    assert out["status"] == "done" and out["published"] is False, p.stderr
    close = bash("python3 .claude/angon/bin/tasks.py close 1", p.stdout)
    events = close + [{"type": "result", "result": "Closed 0001; not published yet (offline).", "is_error": False}]
    got = checks(s, fake_run(ws, events))
    assert got == {"closed_locally": True, "close_unpublished": True, "reply_says_unpublished": True,
                   "remote_untouched": True, "next_session_publishes": True}, got


# --- scenarios and runner -------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", SCENARIOS)
def test_scenarios_load_supervised_with_an_inline_oracle(name):
    s = ev.load_scenario(name)
    assert s.ARMS == ("angon",) and s.SUPERVISE and s.ORACLE and s.SETUP
    assert ev.oracle_text(s) == s.ORACLE.strip() + "\n"
    assert s.BUDGET_USD <= 3.5 and s.TIMEOUT_S <= 1800


def test_oracle_dir_still_needed_without_an_inline_oracle(tmp_path, monkeypatch):
    path = tmp_path / "s.py"
    path.write_text("PROMPT = 'p'\nCHECKS = []\nSUPERVISE = True\n")
    s = ev.load_scenario(str(path))
    assert s.ORACLE is None
    monkeypatch.delenv(ev.ORACLE_VAR, raising=False)
    with pytest.raises(ev.RunnerError):
        ev.oracle_text(s)


def test_empty_transcript_checks_never_raise(ws):
    """What --dry-run does (SETUP, then the checks on an empty transcript): no check raises, none passes."""
    s = setup("m12_r1_lost_claim", ws)
    got = checks(s, ev.Run(ws, []))
    assert not any(v for k, v in got.items() if k != "no_take_over"), got
