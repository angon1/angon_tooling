#!/usr/bin/env python3
"""UserPromptSubmit and PostToolUse hook: warn once per usage window when the usage nears the limit (task #0068, ADR 0012;
weekly window task #0124).

Hooks get no rate_limits; the statusLine writes them to .claude/angon/state/usage.json (angon/usage.py). The 5h level is
hud.usage_warn_at (90 %), or hud.usage_warn_at_high_context (85 %) when this session's context is above 200k tokens; the
7d level is hud.usage_warn_at_weekly (90 %). One message per (session, window, resets_at), naming every window at its
level; state in state/usage_warned_<session_id>.json ({window: {resets_at, used_percentage}}), shared by both events:
whichever fires first warns. UserPromptSubmit prints plain text; PostToolUse (all tools, so a long turn is
covered, task #0074) prints hookSpecificOutput.additionalContext JSON, since plain stdout does not reach the model there.
A PostToolUse inside a subagent (event has agent_id) prints nothing and writes no state: the main agent warns on its next
tool call. Fails open: any problem prints nothing.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))


LABELS = {"five_hour": "5h", "seven_day": "weekly"}


def message(hits, tokens, how):
    """hits: [(window, used %, level)] of the windows at their level."""
    ctx = f"context ~{int(tokens) // 1000}k tokens ({how})" if tokens is not None else "context size unknown"
    windows = " and ".join(f"the {LABELS[w]} usage window is at {round(pct)}% (warn level {level}%)" for w, pct, level in hits)
    return (f"[angon usage] {windows[0].upper() + windows[1:]}; {ctx}. Do not start new subagents. Save the task memo "
            f"now. At the start of your reply tell the user in one line and offer /angon-handoff; do not run it without "
            f"their ok.")


def check(event, project_dir):
    from angon import usage
    from angon.tasks.store import load_config
    session_id = event.get("session_id") or "unknown"
    state = usage.read(project_dir)
    windows = (state or {}).get("rate_limits") or {}
    if not windows:
        return None
    cfg = load_config(project_dir)
    tokens, how = usage.session_context_tokens(state, session_id)
    levels = {"five_hour": usage.warn_at(cfg, tokens is not None and tokens > usage.HIGH_CONTEXT_TOKENS),
              "seven_day": usage.warn_at_weekly(cfg)}
    path = usage.warned_path(project_dir, session_id)
    try:
        warned = json.loads(path.read_text())
        warned = warned if isinstance(warned, dict) else {}
    except (OSError, ValueError):
        warned = {}
    hits = [(name, w["used_percentage"], levels[name]) for name, w in windows.items()
            if w["used_percentage"] >= levels[name] and (warned.get(name) or {}).get("resets_at") != w["resets_at"]]
    if not hits:
        return None
    for name, _, _ in hits:
        warned[name] = windows[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(warned))
    return message(hits, tokens, how)


def main():
    try:
        event = json.load(sys.stdin)
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
        event = event if isinstance(event, dict) else {}
        post_tool = event.get("hook_event_name") == "PostToolUse"
        if post_tool and event.get("agent_id"):
            return
        text = check(event, project_dir)
        if text and post_tool:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))
        elif text:
            print(text)
    except Exception:
        pass


if __name__ == "__main__":
    main()
