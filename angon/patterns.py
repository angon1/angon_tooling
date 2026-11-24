"""PostToolUse hook: count repeated Bash command prefixes and MCP servers under argument-free keys (ADR 0025).

A key is a program plus its next plain token (`npm run`, `make test-api`) or `mcp__<server>`; nothing else of the call
is stored. Per key the state file keeps calls, distinct sessions (a ring of the last RING short session ids), and the
first and last day seen. No lock: parallel calls may lose an update. Never prints, always exits 0.
"""
import json
import os
import re
import sys
import time

STATE_REL = ".claude/angon/state/patterns.json"
RING = 3
MAX_KEYS = 300

TOKEN_RE = re.compile(r"[a-z][a-z0-9_.:-]*")
ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SPLIT_RE = re.compile(r"&&|\|\||;|\|")
ANGON_PATHS = (".claude/angon/", "angon_tooling/")
STOP_PROGRAMS = frozenset((
    "cd pushd popd ls cat head tail less more grep egrep rg find fd echo printf pwd mkdir rmdir rm mv cp ln touch chmod "
    "chown sed awk sort uniq wc cut tr diff cmp which type command test true false sleep export source env xargs tee "
    "date stat file du df tree realpath basename dirname jq sudo time timeout nohup watch kill ps git gh").split())
OPS_TARGETS = "help up down restart logs ps status test fresh-main".split()  # the ops component's Makefile
STOP_KEYS = frozenset(["python", "python3", "node", "bash", "sh", "zsh"] + [f"make {t}" for t in OPS_TARGETS])


def state_path(project_dir):
    return os.path.join(project_dir, STATE_REL)


def _drop_assignments(tokens):
    while tokens and ASSIGN_RE.match(tokens[0]):
        tokens = tokens[1:]
    return tokens


def bash_key(command, skips=()):
    """The key of a Bash command, or None when it is not counted. `skips`: the repos' test and lint commands."""
    line = next((ln for ln in command.splitlines() if ln.strip()), "")
    segments = [s.split() for s in SPLIT_RE.split(line)]
    while segments and segments[0] and segments[0][0] in ("cd", "pushd"):
        segments = segments[1:]
    tokens = _drop_assignments(segments[0] if segments else [])
    if tokens and os.path.basename(tokens[0]) == "envrun":
        tokens = _drop_assignments(tokens[tokens.index("--") + 1:] if "--" in tokens else [])
    rest = " ".join(tokens)
    if not tokens or any(p in rest for p in ANGON_PATHS) or any(rest == s or rest.startswith(s + " ") for s in skips):
        return None
    prog = os.path.basename(tokens[0])
    if not TOKEN_RE.fullmatch(prog) or prog in STOP_PROGRAMS:
        return None
    key = f"{prog} {tokens[1]}" if len(tokens) > 1 and TOKEN_RE.fullmatch(tokens[1]) else prog
    return None if key in STOP_KEYS else key


def _repo_commands(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            repos = json.load(f).get("repos") or []
        return [" ".join(r[k].split()) for r in repos for k in ("test_command", "lint_command") if r.get(k)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def key_of(event, project_dir):
    """The key of a PostToolUse event, or None. The config is read only for a Bash call."""
    tool = event.get("tool_name") or ""
    if tool == "Bash":
        command = (event.get("tool_input") or {}).get("command")
        return bash_key(command, _repo_commands(project_dir)) if isinstance(command, str) else None
    if tool.startswith("mcp__"):
        server = tool[5:].split("__")[0]
        return f"mcp__{server}" if server and not server.startswith("angon-") else None
    return None


def _load(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("keys"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "keys": {}}


def record(path, key, session_id, today):
    """Count one call of `key` in session `session_id` on day `today` (YYYY-MM-DD); rewrite the file atomically."""
    data = _load(path)
    keys = data["keys"]
    entry = keys.get(key)
    if not isinstance(entry, dict):
        if len(keys) >= MAX_KEYS:
            del keys[min(keys, key=lambda k: (str((keys[k] or {}).get("last", "")), (keys[k] or {}).get("calls", 0)))]
        entry = keys[key] = {"calls": 0, "sessions": 0, "recent": [], "first": today, "last": today}
    sid = session_id[:8]
    entry["calls"] = entry.get("calls", 0) + 1
    if sid not in entry.get("recent", []):
        entry["sessions"] = entry.get("sessions", 0) + 1
        entry["recent"] = (entry.get("recent", []) + [sid])[-RING:]
    entry["last"] = today
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)


def main():
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            return 0
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
        key = key_of(event, project_dir)
        if key:
            record(state_path(project_dir), key, str(event.get("session_id") or "unknown"), time.strftime("%Y-%m-%d"))
    except Exception:
        pass
    return 0
