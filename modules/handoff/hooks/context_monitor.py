#!/usr/bin/env python3
"""UserPromptSubmit hook: warn the coordinator when session context gets heavy.

Context in use = input + cache_creation + cache_read + output tokens of the last main-thread assistant
message in the transcript. Above handoff.threshold × handoff.context_window (from .claude/angon.config.json)
it prints a reminder, which Claude Code adds to the model's context. It warns once per 10% step, so it does
not nag on every prompt. Per-session state lives in .claude/angon/state/.
"""
import json
import os
import sys

DEFAULT_WINDOW = 200_000
DEFAULT_THRESHOLD = 0.5
STEP = 0.10


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            cfg = json.load(f).get("handoff", {})
    except (OSError, ValueError):
        cfg = {}
    return int(cfg.get("context_window", DEFAULT_WINDOW)), float(cfg.get("threshold", DEFAULT_THRESHOLD))


def context_tokens(transcript_path):
    last = None
    try:
        with open(transcript_path) as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("type") != "assistant" or entry.get("isSidechain"):
                    continue
                usage = (entry.get("message") or {}).get("usage")
                if usage:
                    last = usage
    except OSError:
        return None
    if not last:
        return None
    return sum(int(last.get(k) or 0) for k in
               ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    used = context_tokens(event.get("transcript_path") or "")
    if used is None:
        return
    window, threshold = load_config(project_dir)
    ratio = used / window
    if ratio < threshold:
        return

    bucket = int((ratio - threshold) / STEP)
    state_dir = os.path.join(project_dir, ".claude/angon/state")
    state_file = os.path.join(state_dir, f"handoff_{event.get('session_id', 'unknown')}.json")
    try:
        with open(state_file) as f:
            warned = json.load(f).get("bucket", -1)
    except (OSError, ValueError):
        warned = -1
    if bucket <= warned:
        return
    os.makedirs(state_dir, exist_ok=True)
    with open(state_file, "w") as f:
        json.dump({"bucket": bucket, "used": used, "window": window}, f)

    print(f"[angon handoff] Context usage is ~{ratio:.0%} ({used // 1000}k of {window // 1000}k tokens), above the "
          f"{threshold:.0%} threshold. At the start of your reply, tell the user in one line. Recommend finishing "
          f"the current step and running /angon-handoff, which writes a handoff file and a prompt for a fresh "
          f"coordinator session. Do not run it without their ok.")


if __name__ == "__main__":
    main()
