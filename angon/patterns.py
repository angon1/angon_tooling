"""PostToolUse hook: count repeated Bash command prefixes and MCP servers under argument-light keys (ADR 0025).

A key is a program plus its next plain token (`npm run`, `make test-api`), a script's basename (`deploy.sh`, however
it is called) or `mcp__<server>`; nothing else of the call is stored. The plain token may still name a host or a file,
so `export` reduces each key to its program. Per key the state file keeps calls, distinct sessions (a ring of the last
RING short session ids), the first and last day seen and how often it was proposed (`shown`); at the top it keeps the
day it was created (`since`) and the distinct sessions that made a counted call (same ring).
No lock: parallel calls may lose an update. Never prints, always exits 0.
At session start `pattern_lines` proposes at most one key over its threshold; the answer (`cli`: decide
now|not-now|never) goes to the project-owned decisions file, which the 7-day state prune never touches.
"""
import json
import os
import re
import sys
import time

STATE_REL = ".claude/angon/state/patterns.json"
DECISIONS_REL = "notes/angon_patterns.json"
RING = 8
MAX_KEYS = 300
BASH_MIN_SESSIONS, BASH_MIN_CALLS, MCP_MIN_SESSIONS = 3, 10, 3
WINDOW_DAYS = 30  # a key last seen before this window does not count
ANSWERS = ("now", "not-now", "never")  # now = build it, not-now = ask again at the next crossing, never = final
CLI = "python3 .claude/angon/bin/patterns.py"
COME_BACK = f"they can come back to it by reviewing the saved patterns (`{CLI} show`) or by asking to show them"

TOKEN_RE = re.compile(r"[a-z][a-z0-9_.:-]*")
ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SPLIT_RE = re.compile(r"&&|\|\||;|\|")
INTERPRETER_RE = re.compile(r"(python|bash|sh|zsh|node|ruby|perl)[0-9.]*")  # the next token is the script
ANGON_PATHS = (".claude/angon/", "angon_tooling/", "angon-get-fresh-main.sh")  # angon itself and its generated scripts
STOP_PROGRAMS = frozenset((
    "cd pushd popd ls cat head tail less more grep egrep rg find fd echo printf pwd mkdir rmdir rm mv cp ln touch chmod "
    "chown sed awk sort uniq wc cut tr diff cmp which type command test true false sleep export source env xargs tee "
    "date stat file du df tree realpath basename dirname jq sudo time timeout nohup watch kill ps git gh "
    "for while until if case select function do then { [ [[").split())  # shell keywords: loops are not a command
OPS_TARGETS = "help up down restart logs ps status test fresh-main".split()  # the ops component's Makefile
STOP_KEYS = frozenset(["curl", "npm install", "pip install", "uv pip",
                      "pnpm install", "yarn install"] + [f"make {t}" for t in OPS_TARGETS])
MCP_SKIP = ("angon-", "ide", "claude_ai_")  # angon's own servers, the IDE and always-present claude.ai connectors


def state_path(project_dir):
    return os.path.join(project_dir, STATE_REL)


def _drop_assignments(tokens):
    while tokens and ASSIGN_RE.match(tokens[0]):
        tokens = tokens[1:]
    return tokens


def _is_script(prog):
    """`deploy.sh`, `x.py`: a file name with an extension; its key is the name alone."""
    return bool(os.path.splitext(prog)[1])


def bash_key(command, skips=()):
    """The key of a Bash command, or None when it is not counted. `skips`: the repos' test and lint commands; their
    keys are not counted, so a narrowed test run (`… pytest -q tests/x.py`) is not counted either."""
    line = next((ln for ln in command.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    segments = [s.split() for s in SPLIT_RE.split(line)]
    while segments and segments[0] and segments[0][0] in ("cd", "pushd"):
        segments = segments[1:]
    tokens = _drop_assignments(segments[0] if segments else [])
    if tokens and os.path.basename(tokens[0]) == "envrun":
        tokens = _drop_assignments(tokens[tokens.index("--") + 1:] if "--" in tokens else [])
    rest = " ".join(tokens)
    if not tokens or any(p in rest for p in ANGON_PATHS):
        return None
    prog = os.path.basename(tokens[0])
    if INTERPRETER_RE.fullmatch(prog):  # `python3 scripts/x.py`: the script is the program; `-m`, `-c`, `-`: none
        prog = os.path.basename(tokens[1]) if len(tokens) > 1 and not tokens[1].startswith("-") else ""
        tokens = [prog]
    if not TOKEN_RE.fullmatch(prog) or prog in STOP_PROGRAMS:
        return None
    second = len(tokens) > 1 and not _is_script(prog) and TOKEN_RE.fullmatch(tokens[1])
    key = f"{prog} {tokens[1]}" if second else prog
    return None if key in STOP_KEYS or key in {bash_key(s) for s in skips} else key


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
        return f"mcp__{server}" if server and not server.startswith(MCP_SKIP) else None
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
    data.setdefault("since", today)
    for counter in (entry, data):
        if sid not in counter.get("recent", []):
            counter["sessions"] = counter.get("sessions", 0) + 1
            counter["recent"] = (counter.get("recent", []) + [sid])[-RING:]
    entry["last"] = today
    _write(path, data)


def _write(path, data, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False, separators=None if indent else (",", ":"))
        f.write("\n" if indent else "")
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


def load_decisions(project_dir):
    """{key: {answer, date}}; {} when the file is missing. ValueError when it is not valid."""
    try:
        with open(os.path.join(project_dir, DECISIONS_REL)) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"{DECISIONS_REL} is not valid: {exc}") from None
    if not (isinstance(data, dict) and isinstance(data.get("decisions"), dict)
            and all(isinstance(v, dict) and v.get("answer") in ANSWERS and isinstance(v.get("date", ""), str)
                    for v in data["decisions"].values())):
        raise ValueError(f'{DECISIONS_REL} is not valid: expected {{"version": 1, "decisions": {{<key>: '
                         f'{{"answer": "now|not-now|never", "date": "YYYY-MM-DD"}}}}}}')
    return data["decisions"]


def _cutoff(today):
    import datetime
    return (datetime.date.fromisoformat(today) - datetime.timedelta(days=WINDOW_DAYS)).isoformat()


def _over(key, e, cutoff):
    try:
        if str(e.get("last", "")) < cutoff:
            return False
        sessions = MCP_MIN_SESSIONS if key.startswith("mcp__") else BASH_MIN_SESSIONS
        return e["sessions"] >= sessions and e["calls"] >= BASH_MIN_CALLS
    except (AttributeError, KeyError, TypeError):
        return False


def pattern_lines(project_dir, today=None):
    """[] or [the one proposal line]: the undecided Bash/MCP key over its threshold with the most sessions (then
    calls, then name); counts it as `shown`, so call it once per session start. ValueError on a broken decisions
    file."""
    today = today or time.strftime("%Y-%m-%d")
    decisions = load_decisions(project_dir)
    path = state_path(project_dir)
    data = _load(path)
    keys, cutoff = data["keys"], _cutoff(today)
    ok = [(k, e) for k, e in keys.items()
          if (decisions.get(k) or {}).get("answer") not in ("now", "never") and _over(k, e, cutoff)]
    if not ok:
        return []
    key, e = min(ok, key=lambda ke: (-ke[1]["sessions"], -ke[1]["calls"], ke[0]))
    e["shown"] = e.get("shown", 0) + 1
    _write(path, data)
    if key.startswith("mcp__"):
        head = (f"Pattern: MCP server `{key[5:]}` was used {e['calls']} times in {e['sessions']} sessions. Ask the "
                f"user once whether to make a project skill around it (recipe: "
                f"angon_tooling/recipes/mcp-skill/README.md); ")
    else:
        head = (f"Pattern: `{key}` ran {e['calls']} times in {e['sessions']} sessions. Ask the user once whether "
                f"to make it a project skill (recipe: angon_tooling/recipes/command-skill/README.md); ")
    return [head + f"record the answer: `{CLI} decide \"{key}\" now|not-now|never` (now = build it, not-now = ask "
            f"again when it crosses the threshold again, never = do not propose it again; after never tell the user "
            f"{COME_BACK})."]


def decide(project_dir, key, answer, today=None):
    """Record the user's answer; `not-now` also resets the key's counters. Returns the confirmation line."""
    decisions = load_decisions(project_dir)
    decisions[key] = {"answer": answer, "date": today or time.strftime("%Y-%m-%d")}
    _write(os.path.join(project_dir, DECISIONS_REL), {"version": 1, "decisions": decisions}, indent=2)
    out = f"recorded: {key} → {answer}"
    path = state_path(project_dir)
    data = _load(path)
    if key in data["keys"] and answer == "not-now":
        del data["keys"][key]
        _write(path, data)
        out += "; counters reset"
    elif key not in data["keys"]:
        out += f"; note: no counters for {key}"
    if answer == "never":
        out += f"; tell the user {COME_BACK}"
    return out


def _program(key):
    """`ssh prod-db.acme.com` → {"key": "ssh", "has_second": True}; `mcp__x` → {"key": "mcp__x", "has_second": False};
    a script `deploy-acme.sh` → {"key": "*.sh", "has_second": False} (its name may name a client)."""
    prog, _, second = key.partition(" ")
    if _is_script(prog):
        prog = "*" + os.path.splitext(prog)[1]
    return {"key": prog, "has_second": bool(second)}


def export(project_dir):
    """The `patterns` block of `tasks.py stats --json`: since when the state file counts and in how many sessions, and
    counters and decisions per program-level key (the second token, which may name a host or a file, is reduced to a
    flag); no session ids."""
    def order(row):
        return (row["key"], not row["has_second"], -(row.get("calls") or 0))
    data = _load(state_path(project_dir))
    keys = sorted(({**_program(k), **{f: e.get(f) for f in ("calls", "sessions", "first", "last")},
                    "shown": e.get("shown", 0)}
                   for k, e in data["keys"].items() if isinstance(e, dict)), key=order)
    head = {"since": data.get("since"), "sessions": data.get("sessions")}
    try:
        decisions = sorted(({**_program(k), "answer": v["answer"], "date": v.get("date")}
                            for k, v in load_decisions(project_dir).items()), key=order)
    except ValueError as exc:
        return {**head, "keys": keys, "decisions": None, "error": str(exc)}
    return {**head, "keys": keys, "decisions": decisions}


def cli(argv=None):
    import argparse
    parser = argparse.ArgumentParser(prog="patterns.py", description="Pattern proposals (ADR 0025).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide", help="record the user's answer to a proposal")
    d.add_argument("key")
    d.add_argument("answer", choices=ANSWERS)
    sub.add_parser("show", help="counters, decisions and what is over its threshold (read-only)")
    args = parser.parse_args(argv)
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        if args.cmd == "decide":
            print(decide(project_dir, args.key, args.answer))
            return 0
        decisions = load_decisions(project_dir)
    except ValueError as exc:
        print(f"patterns.py: {exc}", file=sys.stderr)
        return 1
    cutoff = _cutoff(time.strftime("%Y-%m-%d"))
    for k, e in sorted(_load(state_path(project_dir))["keys"].items()):
        if not isinstance(e, dict):
            continue
        answer = (decisions.get(k) or {}).get("answer", "-")
        print(f"{'*' if _over(k, e, cutoff) else ' '} {k}: calls {e.get('calls')}, sessions {e.get('sessions')}, "
              f"{e.get('first')}..{e.get('last')}, decision {answer}")
    for k, v in sorted(decisions.items()):
        print(f"  decided {k}: {v['answer']} ({v.get('date', '?')})")
    return 0
