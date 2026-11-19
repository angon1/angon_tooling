#!/usr/bin/env python3
"""UserPromptSubmit and PostToolUse hook: warn once per 5h window when the usage nears the limit (task #0068, ADR 0012).

Hooks get no rate_limits; the statusLine writes them to .claude/angon/state/usage.json (angon/usage.py). Only the 5h
window warns. The level is hud.usage_warn_at (90 %), or hud.usage_warn_at_high_context (85 %) when this session's context
is above 200k tokens. One message per (session, 5h resets_at); state in state/usage_warned_<session_id>.json, shared by
both events: whichever fires first warns. UserPromptSubmit prints plain text; PostToolUse (all tools, so a long turn is
covered, task #0074) prints hookSpecificOutput.additionalContext JSON, since plain stdout does not reach the model there.
A PostToolUse inside a subagent (event has agent_id) prints nothing and writes no state: the main agent warns on its next
tool call. Fails open: any problem prints nothing.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))


def message(pct, level, tokens, how):
    ctx = f"context ~{int(tokens) // 1000}k tokens ({how})" if tokens is not None else "context size unknown"
    return (f"[angon usage] The 5h usage window is at {round(pct)}% (warn level {level}%, {ctx}). Do not start new "
            f"subagents. Save the task memo now. At the start of your reply tell the user in one line and offer "
            f"/angon-handoff; do not run it without their ok.")


def check(event, project_dir):
    from angon import usage
    from angon.tasks.store import load_config
    session_id = event.get("session_id") or "unknown"
    state = usage.read(project_dir)
    five = ((state or {}).get("rate_limits") or {}).get("five_hour")
    if not five:
        return None
    tokens, how = usage.session_context_tokens(state, session_id)
    high = tokens is not None and tokens > usage.HIGH_CONTEXT_TOKENS
    level = usage.warn_at(load_config(project_dir), high)
    if five["used_percentage"] < level:
        return None
    path = usage.warned_path(project_dir, session_id)
    try:
        if json.loads(path.read_text()).get("resets_at") == five["resets_at"]:
            return None
    except (OSError, ValueError, AttributeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"resets_at": five["resets_at"], "used_percentage": five["used_percentage"]}))
    return message(five["used_percentage"], level, tokens, how)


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
