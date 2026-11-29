"""UserPromptSubmit hook: warn the coordinator when session context gets heavy.

Context in use = input + cache_creation + cache_read + output tokens of the last real main-thread assistant
message in the transcript (synthetic ones, e.g. "session limit" or API errors, carry no usage and are skipped).
It warns once per level in handoff.warn_at_tokens (from .claude/angon.config.json, absolute token counts, so
the warning means the same with a 200k or a 1M window). Every request re-reads the whole context, so these
are levels where a session gets expensive, not where the window runs out. When usage drops below the first
level again (compaction), the state resets so the next climb warns again. Per-session state lives in
.claude/angon/state/.
When the transcript is large but no token usage can be read from it (the format may have changed), it says once
per session that it is blind.
"""
import json
import os
import sys

from angon.sessions import safe_id

DEFAULT_WARN_AT = (200_000, 400_000)
BLIND_AT_BYTES = 1_000_000
USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def load_levels(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            levels = json.load(f).get("handoff", {}).get("warn_at_tokens", DEFAULT_WARN_AT)
        levels = sorted(int(x) for x in levels)
    except (OSError, ValueError, TypeError, AttributeError):
        levels = list(DEFAULT_WARN_AT)
    return levels or list(DEFAULT_WARN_AT)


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
                message = entry.get("message") or {}
                if message.get("model") == "<synthetic>":
                    continue
                used = sum(int((message.get("usage") or {}).get(k) or 0) for k in USAGE_KEYS)
                if used:
                    last = used
    except OSError:
        return None
    return last


def state_file(project_dir, session_id):
    return os.path.join(project_dir, ".claude/angon/state", f"handoff_{safe_id(session_id)}.json")


def say_blind(state_dir, state_file):
    if os.path.exists(state_file):
        return
    os.makedirs(state_dir, exist_ok=True)
    with open(state_file, "w") as f:
        json.dump({"blind": True}, f)
    print("[angon handoff] Context monitor is blind: the transcript is large but no token usage could be read "
          "from it (the transcript format may have changed). Tell the user in one line; context warnings are "
          "off for this session.")


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    transcript_path = event.get("transcript_path") or ""
    used = context_tokens(transcript_path)
    state_dir = os.path.join(project_dir, ".claude/angon/state")
    state_path = state_file(project_dir, event.get("session_id", "unknown"))
    if used is None:
        if os.path.exists(transcript_path) and os.path.getsize(transcript_path) >= BLIND_AT_BYTES:
            say_blind(state_dir, state_path)
        return
    levels = load_levels(project_dir)

    reached = sum(1 for level in levels if used >= level)  # how many levels are crossed
    if reached == 0:
        if os.path.exists(state_path):
            os.remove(state_path)  # back under the first level (compaction): warn again on the next climb
        return
    try:
        with open(state_path) as f:
            warned = int(json.load(f).get("reached", 0))
    except (OSError, ValueError, TypeError):
        warned = 0
    if reached <= warned:
        return
    os.makedirs(state_dir, exist_ok=True)
    with open(state_path, "w") as f:
        json.dump({"reached": reached, "used": used}, f)

    level = levels[reached - 1]
    urgency = "Strongly recommend" if reached == len(levels) and len(levels) > 1 else "Recommend"
    print(f"[angon handoff] Context is ~{used // 1000}k tokens, past the {level // 1000}k warning level. Every "
          f"request re-reads the whole context, so the session is getting expensive. At the start of your reply, "
          f"tell the user in one line. {urgency} finishing the current step and running /angon-handoff, which "
          f"writes a handoff file and a prompt for a fresh coordinator session. Do not run it without their ok.")

