"""Usage state (angon.usage), the HUD usage text and the usage_guard hook (task #0068)."""
import json
import os
import subprocess
import sys

import pytest

from angon import hud, usage
from conftest import ALL_MODULES, run

NOW = 1_800_000_000


LEVELS = {"five_hour": 90, "seven_day": 90}


def rl(five=None, seven=None, reset5=NOW + 3600, reset7=NOW + 86400):
    out = {}
    if five is not None:
        out["five_hour"] = {"used_percentage": five, "resets_at": reset5}
    if seven is not None:
        out["seven_day"] = {"used_percentage": seven, "resets_at": reset7}
    return out


def stdin(five=None, seven=None, sid="s1", ctx=None, tokens=None, size=None, **kw):
    window = {"used_percentage": ctx}
    if tokens is not None:
        window["current_usage"] = {"input_tokens": tokens - 10, "cache_read_input_tokens": 10}
    if size:
        window["context_window_size"] = size
    return {"session_id": sid, "context_window": window, "rate_limits": rl(five, seven, **kw)}


# ---- state

def test_update_then_read_roundtrip(tmp_path):
    usage.update(tmp_path, stdin(72, 31, ctx=34, tokens=70_000, size=200_000), now=NOW)
    state = usage.read(tmp_path, now=NOW + 10)
    assert state["rate_limits"]["five_hour"]["used_percentage"] == 72 and state["rate_limits"]["seven_day"]["used_percentage"] == 31
    assert state["context"] == {"session_id": "s1", "used_percentage": 34, "window_size": 200_000, "tokens": 70_000}
    assert not list(usage.state_path(tmp_path).parent.glob("*.tmp"))


def test_read_missing_broken_and_stale(tmp_path):
    assert usage.read(tmp_path, now=NOW) is None
    p = usage.state_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("not json")
    assert usage.read(tmp_path, now=NOW) is None
    usage.update(tmp_path, stdin(50), now=NOW)
    assert usage.read(tmp_path, now=NOW + usage.MAX_AGE) is not None
    assert usage.read(tmp_path, now=NOW + usage.MAX_AGE + 1) is None


def test_read_drops_expired_windows(tmp_path):
    usage.update(tmp_path, stdin(50, 20, reset5=NOW + 100, reset7=NOW + 5000), now=NOW)
    assert set(usage.read(tmp_path, now=NOW + 200)["rate_limits"]) == {"seven_day"}


def test_update_without_rate_limits_keeps_earlier_windows(tmp_path):
    usage.update(tmp_path, stdin(50), now=NOW)
    usage.update(tmp_path, {"session_id": "s2"}, now=NOW + 5)
    state = usage.read(tmp_path, now=NOW + 6)
    assert state["rate_limits"]["five_hour"]["used_percentage"] == 50 and state["context"]["session_id"] == "s2"


def test_carried_windows_age_from_their_own_time(tmp_path):
    usage.update(tmp_path, stdin(50, 20, reset5=NOW + 10_000, reset7=NOW + 100_000), now=NOW)
    usage.update(tmp_path, {"session_id": "s2"}, now=NOW + usage.MAX_AGE)
    usage.update(tmp_path, {"session_id": "s2"}, now=NOW + usage.MAX_AGE + 1)
    state = usage.read(tmp_path, now=NOW + usage.MAX_AGE + 1)
    assert state["rate_limits"] == {} and state["context"]["session_id"] == "s2"


def test_update_never_raises(tmp_path):
    (tmp_path / ".claude").write_text("a file where a dir should be")
    usage.update(tmp_path, stdin(50), now=NOW)
    usage.update(tmp_path, {"rate_limits": "bad", "session_id": 3}, now=NOW)


def test_malformed_windows_ignored(tmp_path):
    usage.update(tmp_path, {"session_id": "s", "rate_limits": {"five_hour": {"used_percentage": "x", "resets_at": NOW + 1},
                                                              "seven_day": {"used_percentage": True, "resets_at": 1}}}, now=NOW)
    assert usage.read(tmp_path, now=NOW)["rate_limits"] == {}


# ---- thresholds

def test_warn_at_defaults_and_config():
    assert usage.warn_at({}, False) == 90 and usage.warn_at({}, True) == 85
    cfg = {"hud": {"usage_warn_at": 80, "usage_warn_at_high_context": 70}}
    assert usage.warn_at(cfg, False) == 80 and usage.warn_at(cfg, True) == 70
    assert usage.warn_at({"hud": {"usage_warn_at": "x", "usage_warn_at_high_context": 0}}, True) == 85
    assert usage.warn_at_weekly({}) == 90 and usage.warn_at_weekly({"hud": {"usage_warn_at_weekly": 75}}) == 75
    assert usage.warn_at_weekly({"hud": {"usage_warn_at_weekly": 101}}) == 90


def test_session_context_tokens(tmp_path):
    usage.update(tmp_path, stdin(50, sid="a", ctx=50, tokens=100_000, size=200_000), now=NOW)
    state = usage.read(tmp_path, now=NOW)
    assert usage.session_context_tokens(state, "a") == (100_000, "tokens from the statusLine")
    assert usage.session_context_tokens(state, "other") == (None, "unknown")
    usage.update(tmp_path, stdin(50, sid="a", ctx=50, size=1_000_000), now=NOW)
    tokens, how = usage.session_context_tokens(usage.read(tmp_path, now=NOW), "a")
    assert tokens == 500_000 and "derived" in how


# ---- HUD text

def test_usage_text_and_colors(tmp_path):
    state = {"rate_limits": rl(72, 31, reset5=NOW)}
    local = __import__("time").strftime("%H:%M", __import__("time").localtime(NOW))
    assert hud.usage_text(state, LEVELS, color=False) == f"5h 72% ↻{local} · 7d 31%"
    D, R = "\033[2m", "\033[0m"
    assert hud.usage_text(state, LEVELS) == (f"{D}5h {R}\033[33m72%{R}{D} ↻{local}{R}{D} · {R}{D}7d {R}{D}31%{R}")
    assert f"{D}5h {R}\033[1;31m95%{R}" in hud.usage_text({"rate_limits": rl(95)}, LEVELS)
    calm = hud.usage_text({"rate_limits": rl(40, 50)}, LEVELS)
    assert "\033[32m40%" in calm and f"{D}7d {R}{D}50%{R}" in calm
    assert f"{D}7d {R}\033[33m75%{R}" in hud.usage_text({"rate_limits": rl(40, 75)}, LEVELS)


@pytest.mark.parametrize("state", [None, {}, {"rate_limits": {}}])
def test_usage_text_absent_shows_nothing(state):
    assert hud.usage_text(state, LEVELS) == ""
    assert "\033[1;31m65%" in hud.usage_text({"rate_limits": rl(40, 65)}, {"five_hour": 90, "seven_day": 60})


def test_render_appends_usage_to_model_line(tmp_path):
    import time
    data = {"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34}, "session_id": "s",
            "rate_limits": rl(72, 31, reset5=time.time() + 3600, reset7=time.time() + 9999)}
    line = hud.render(data, tmp_path, 100, color=False)[0]
    assert line.startswith("Opus · ctx 34% · 5h 72% ↻") and line.endswith(" · 7d 31%")
    data.pop("rate_limits")
    # earlier windows stay in the state, so the line keeps them until they expire
    assert "5h 72%" in hud.render(data, tmp_path, 100, color=False)[0]


def test_render_without_rate_limits_shows_nothing(tmp_path):
    out = hud.render({"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34}, "session_id": "s"},
                     tmp_path, 100, color=False)
    assert out == ["Opus · ctx 34%"]


# ---- the hook (rendered, by subprocess)

@pytest.fixture
def rendered(project):
    project.config(modules=ALL_MODULES + ["hud"], repos=[])
    project.angon("render")
    return project


def write_state(project, five, sid="s1", tokens=None, resets=None, age=0, size=None, ctx=None):
    now = __import__("time").time()
    data = stdin(five, sid=sid, tokens=tokens, size=size, ctx=ctx, reset5=resets or int(now) + 3600)
    usage.update(project.root, data, now=now - age)


def prompt(project, sid="s1"):
    return project.hook("usage_guard.py", {"session_id": sid, "prompt": "hi"})


def test_hook_registered_next_to_context_monitor(rendered):
    groups = json.loads(rendered.read(".claude/settings.json"))["hooks"]["UserPromptSubmit"]
    commands = [h["command"] for g in groups for h in g["hooks"]]
    assert any("context_monitor.py" in c for c in commands) and any("usage_guard.py" in c for c in commands)
    assert rendered.exists(".claude/angon/hooks/usage_guard.py")


def test_hook_not_rendered_without_hud(project):
    project.config(modules=ALL_MODULES, repos=[])
    project.angon("render")
    assert not project.exists(".claude/angon/hooks/usage_guard.py")
    commands = [h["command"] for g in json.loads(project.read(".claude/settings.json"))["hooks"]["UserPromptSubmit"] for h in g["hooks"]]
    assert not any("usage_guard" in c for c in commands) and any("context_monitor" in c for c in commands)


@pytest.mark.parametrize("pct,warns", [(89, False), (89.9, False), (90, True), (97, True)])
def test_hook_threshold(rendered, pct, warns):
    write_state(rendered, pct)
    proc = prompt(rendered)
    assert proc.returncode == 0
    assert (proc.stdout.startswith("[angon usage] ")) is warns
    if warns:
        assert "subagents" in proc.stdout and "memo" in proc.stdout and "/angon-handoff" in proc.stdout
        assert "context size unknown" in proc.stdout


def test_hook_high_context_uses_lower_threshold(rendered):
    write_state(rendered, 87, tokens=250_000)
    out = prompt(rendered).stdout
    assert "warn level 85%" in out and "250k tokens (tokens from the statusLine)" in out


def test_hook_high_context_derived_from_percent(rendered):
    write_state(rendered, 87, ctx=50, size=1_000_000)
    assert "derived from used % x window size" in prompt(rendered).stdout


def test_hook_low_context_keeps_default_threshold(rendered):
    write_state(rendered, 87, tokens=100_000)
    assert prompt(rendered).stdout == ""


def test_hook_other_sessions_context_does_not_lower_threshold(rendered):
    write_state(rendered, 87, sid="other", tokens=250_000)
    assert prompt(rendered, "s1").stdout == ""


def test_hook_config_threshold(rendered):
    cfg = json.loads(rendered.read(".claude/angon.config.json"))
    cfg["hud"] = {"usage_warn_at": 50}
    (rendered.root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    write_state(rendered, 55)
    assert "warn level 50%" in prompt(rendered).stdout


def test_hook_missing_or_stale_state_is_silent(rendered):
    assert prompt(rendered).stdout == ""
    write_state(rendered, 99, age=usage.MAX_AGE + 5)
    assert prompt(rendered).stdout == ""


def test_hook_expired_window_is_silent(rendered):
    write_state(rendered, 99, resets=int(__import__("time").time()) - 5)
    assert prompt(rendered).stdout == ""


def write_weekly(project, seven, five=None, reset7=None):
    now = int(__import__("time").time())
    usage.update(project.root, stdin(five, seven, reset5=now + 3600, reset7=reset7 or now + 86400), now=now)


@pytest.mark.parametrize("pct,warns", [(89.9, False), (90, True)])
def test_hook_weekly_window_warns_at_its_level(rendered, pct, warns):
    write_weekly(rendered, pct)
    out = prompt(rendered).stdout
    assert out.startswith("[angon usage] The weekly usage window is at") is warns
    if warns:
        assert "warn level 90%" in out and "5h" not in out and "/angon-handoff" in out


def test_hook_weekly_level_ignores_high_context(rendered):
    write_state(rendered, 10, tokens=250_000)
    write_weekly(rendered, 87)
    assert prompt(rendered).stdout == ""


def test_hook_weekly_config_threshold(rendered):
    cfg = json.loads(rendered.read(".claude/angon.config.json"))
    cfg["hud"] = {"usage_warn_at_weekly": 60}
    (rendered.root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    write_weekly(rendered, 65, five=95)
    out = prompt(rendered).stdout
    assert "The 5h usage window is at 95% (warn level 90%) and the weekly usage window is at 65% (warn level 60%)" in out


def test_hook_weekly_once_per_window_independent_of_five_hour(rendered):
    now = int(__import__("time").time())
    write_weekly(rendered, 95, reset7=now + 86400)
    assert "weekly" in prompt(rendered).stdout
    write_weekly(rendered, 96, five=50, reset7=now + 86400)
    assert prompt(rendered).stdout == ""
    write_weekly(rendered, 96, five=92, reset7=now + 86400)  # the 5h window crosses: warns for 5h only
    out = prompt(rendered).stdout
    assert out.startswith("[angon usage] The 5h usage window") and "weekly" not in out
    write_weekly(rendered, 91, reset7=now + 86400 * 7)  # a new weekly window
    assert "weekly" in prompt(rendered).stdout


def test_hook_once_per_crossing_then_rearmed(rendered):
    now = int(__import__("time").time())
    write_state(rendered, 91, resets=now + 3600)
    assert prompt(rendered).stdout.startswith("[angon usage]")
    write_state(rendered, 93, resets=now + 3600)
    assert prompt(rendered).stdout == ""
    assert prompt(rendered, "s2").stdout.startswith("[angon usage]")  # another session has its own state
    write_state(rendered, 92, resets=now + 3600 + 18000)  # a new 5h window
    assert prompt(rendered).stdout.startswith("[angon usage]")
    assert rendered.exists(".claude/angon/state/usage_warned_s1.json")


def test_hook_fails_open(rendered):
    for stdin_text in ("", "not json", "[]", "{}"):
        proc = subprocess.run([sys.executable, str(rendered.root / ".claude/angon/hooks/usage_guard.py")], input=stdin_text,
                              capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(rendered.root)})
        assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    usage.state_path(rendered.root).parent.mkdir(parents=True, exist_ok=True)
    usage.state_path(rendered.root).write_text('{"written_at": "x", "rate_limits": 5}')
    assert prompt(rendered).stdout == ""


def post_tool(project, sid="s1", **kw):
    return project.hook("usage_guard.py", {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash", **kw})


def test_hook_registered_on_post_tool_use_for_all_tools(rendered):
    groups = json.loads(rendered.read(".claude/settings.json"))["hooks"]["PostToolUse"]
    assert any("usage_guard.py" in h["command"] for g in groups for h in g["hooks"])
    assert all("matcher" not in g for g in groups if any("usage_guard.py" in h["command"] for h in g["hooks"]))


def test_post_tool_use_warns_with_additional_context_json(rendered):
    write_state(rendered, 91)
    proc = post_tool(rendered)
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith("[angon usage] ") and "/angon-handoff" in ctx
    assert ctx == usage_message(91)


def usage_message(pct):
    import importlib.util
    spec = importlib.util.spec_from_file_location("usage_guard", os.path.join(os.path.dirname(__file__), "..", "components/hud/hooks/usage_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.message([("five_hour", pct, 90)], None, "")


def test_post_tool_use_below_level_is_silent(rendered):
    write_state(rendered, 80)
    assert post_tool(rendered).stdout == ""


def test_post_tool_use_in_subagent_prints_nothing_and_writes_no_state(rendered):
    write_state(rendered, 95)
    assert post_tool(rendered, agent_id="a1", agent_type="Explore").stdout == ""
    assert not rendered.exists(".claude/angon/state/usage_warned_s1.json")
    assert json.loads(post_tool(rendered).stdout)["hookSpecificOutput"]["additionalContext"].startswith("[angon usage]")


def test_post_tool_use_and_prompt_share_once_per_window(rendered):
    write_state(rendered, 95)
    assert post_tool(rendered).stdout != ""
    assert post_tool(rendered).stdout == "" and prompt(rendered).stdout == ""
    write_state(rendered, 95, sid="s2")
    assert prompt(rendered, "s2").stdout.startswith("[angon usage]")
    assert post_tool(rendered, "s2").stdout == ""


def test_user_prompt_submit_event_name_stays_plain_text(rendered):
    write_state(rendered, 95)
    out = rendered.hook("usage_guard.py", {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "hi"}).stdout
    assert out.startswith("[angon usage] ")
