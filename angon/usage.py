"""Usage-window state for the session HUD and the usage guard (ADR 0012, task #0068): `.claude/angon/state/usage.json`.

The statusLine is the only writer (`update`, atomic, never raises): it is the only place Claude Code hands out
`rate_limits` (five_hour / seven_day: used_percentage 0-100, resets_at Unix epoch seconds; claude.ai plans only, after
the first API response, each window may be absent). The file is account-level; only its `context` block is tagged with
the `session_id` that wrote it (last writer wins). Readers (`read`) drop expired windows and treat data older than
MAX_AGE seconds as missing.
"""
import json
import os
import re
import time
from pathlib import Path

MAX_AGE = 900
WINDOWS = ("five_hour", "seven_day")
DEFAULT_WARN_AT = 90
DEFAULT_WARN_AT_HIGH = 85
DEFAULT_WARN_AT_WEEKLY = 90
HIGH_CONTEXT_TOKENS = 200_000
TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def state_path(project_dir):
    return Path(project_dir) / ".claude/angon/state/usage.json"


def warned_path(project_dir, session_id):
    return Path(project_dir) / f".claude/angon/state/usage_warned_{re.sub(r'[^A-Za-z0-9_-]', '_', str(session_id))}.json"


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def clean_windows(raw):
    """{window: {used_percentage, resets_at}} for the windows of `raw` that carry two numbers."""
    out = {}
    for name in WINDOWS:
        w = raw.get(name) if isinstance(raw, dict) else None
        if isinstance(w, dict) and number(w.get("used_percentage")) and number(w.get("resets_at")):
            out[name] = {"used_percentage": w["used_percentage"], "resets_at": w["resets_at"]}
    return out


def context_block(data):
    """{session_id, used_percentage, tokens, window_size} from the statusLine stdin (missing parts left out)."""
    window = data.get("context_window") if isinstance(data.get("context_window"), dict) else {}
    block = {"session_id": data.get("session_id")}
    if number(window.get("used_percentage")):
        block["used_percentage"] = window["used_percentage"]
    if number(window.get("context_window_size")):
        block["window_size"] = window["context_window_size"]
    current = window.get("current_usage")
    if isinstance(current, dict):
        tokens = sum(current[k] for k in TOKEN_KEYS if number(current.get(k)))
        if tokens:
            block["tokens"] = tokens
    return block


def load(project_dir):
    try:
        data = json.loads(state_path(project_dir).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def update(project_dir, data, now=None):
    """Write the rate limits and the context block of one statusLine call; never raises. When the input carries no
    rate_limits the earlier windows stay with their own time `rate_limits_at`, so they age out after MAX_AGE."""
    try:
        now = time.time() if now is None else now
        windows = clean_windows(data.get("rate_limits"))
        if not windows and not data.get("session_id"):
            return
        previous = load(project_dir)
        if windows:
            limits_at = now
        else:
            windows, limits_at = clean_windows(previous.get("rate_limits")), previous.get("rate_limits_at")
        state = {"written_at": now, "rate_limits": windows, "rate_limits_at": limits_at, "context": context_block(data)}
        path = state_path(project_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"usage.json.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, path)
    except Exception:
        pass


def read(project_dir, now=None):
    """{"rate_limits": {window: {...}}, "context": {...}} with expired windows dropped (and all windows when they were
    last received more than MAX_AGE seconds ago); None when the file is missing, broken or older than MAX_AGE seconds."""
    data = load(project_dir)
    now = time.time() if now is None else now
    written = data.get("written_at")
    if not number(written) or not 0 <= now - written <= MAX_AGE:
        return None
    limits_at = data.get("rate_limits_at")
    fresh = number(limits_at) and now - limits_at <= MAX_AGE
    windows = {k: w for k, w in clean_windows(data.get("rate_limits")).items() if fresh and w["resets_at"] > now}
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    return {"rate_limits": windows, "context": context}


def threshold(cfg, name, default):
    value = (cfg.get("hud") or {}).get(name, default)
    return value if number(value) and 0 < value <= 100 else default


def warn_at(cfg, high_context):
    """The 5h warn level in percent: `hud.usage_warn_at` (90), or `hud.usage_warn_at_high_context` (85) in a high context."""
    if high_context:
        return threshold(cfg, "usage_warn_at_high_context", DEFAULT_WARN_AT_HIGH)
    return threshold(cfg, "usage_warn_at", DEFAULT_WARN_AT)


def warn_at_weekly(cfg):
    """The 7d warn level in percent: `hud.usage_warn_at_weekly` (90); the context size does not change it."""
    return threshold(cfg, "usage_warn_at_weekly", DEFAULT_WARN_AT_WEEKLY)


def session_context_tokens(state, session_id):
    """(tokens, how) for this session: the tokens in the state when it was written by this session, else used % x window
    size; (None, "unknown") when neither is available."""
    ctx = state.get("context") or {}
    if ctx.get("session_id") != session_id:
        return None, "unknown"
    if number(ctx.get("tokens")):
        return ctx["tokens"], "tokens from the statusLine"
    if number(ctx.get("used_percentage")) and number(ctx.get("window_size")):
        return ctx["used_percentage"] / 100 * ctx["window_size"], "derived from used % x window size"
    return None, "unknown"
