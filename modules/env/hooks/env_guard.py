#!/usr/bin/env python3
"""PreToolUse hook: keep env VALUES out of the agent's context and out of files.

Blocks (exit 2):
  - Read/Edit/Write/... on env files: `.env`, `*.env`, `.env.*` (except .env.example/.sample/.template), `.envrc`,
    `/proc/<pid>/environ`
  - Grep/Glob aimed at env files
  - Bash: any shell word that IS an env file path (redirections included); dumping the environment (`env`,
    `printenv`, `set`, `export`, `declare -p` without a command to run, also behind envrun); and printing a
    system env variable the project maps (`system_env`, remote databases), e.g. `echo $QA_DB_URL` or
    `printenv QA_DB_URL`; under `envrun <repo> --` the names in `<repo>/.env` count too. `docker compose
    config|convert` (also `docker-compose`) prints the resolved values and is blocked unless a names-only flag
    is given. Using one in a command (`curl -H "X-Key: $API_KEY"`) is fine. Prose inside quotes,
    heredoc bodies and grep/sed patterns that merely mention `.env` are not paths and pass (shlex-based;
    unparseable commands are checked strictly).
This is a guard against accidents, not a security boundary. Not covered: application or test output (tracebacks,
settings reprs), interpreters printing os.environ, container env (`docker inspect`, `docker compose exec <svc> env`).
"""
import json
import os
import re
import shlex
import sys

EXAMPLE_SUFFIXES = (".example", ".sample", ".template")
# an env-file token: .env, x.env, .env.local ... but not .env.example etc.
ENV_FILE_RE = re.compile(r"(?<![\w-])(?:[\w./-]*/)?(?:[\w-]*\.env|\.env(?:\.[\w-]+)?|\.envrc)(?![\w.-])")
PROC_ENVIRON_RE = re.compile(r"/proc/[^/\s]+/environ")
ENVRUN_RE = re.compile(r"(?:^|[\s;&|(])(?:\S*/)?envrun\b")
DUMP_CMDS = {"env", "printenv", "set", "export", "declare", "compgen"}
COMPOSE_NAMES_ONLY = {"--services", "--volumes", "--profiles", "--images", "-q", "--quiet"}
# commands that only name a path or look at its metadata: an env file path there exposes no value
NAMING_ONLY = {"ls", "stat", "test", "[", "realpath", "basename", "dirname"}
GIT_NAMING_ONLY = {"check-ignore", "ls-files", "status"}


def is_env_file(path):
    if PROC_ENVIRON_RE.fullmatch(path):
        return True
    name = os.path.basename(path.rstrip("/"))
    if name.endswith(EXAMPLE_SUFFIXES):
        return False
    return name in (".env", ".envrc") or name.endswith(".env") or name.startswith(".env.")


def secret_names(project_dir):
    """System env NAMES the project maps (system_env values, remote databases' variables)."""
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return set()
    names = set((cfg.get("system_env") or {}).values())
    for spec in (cfg.get("databases") or {}).values():
        if isinstance(spec, dict) and not spec.get("local"):
            names |= {v for k, v in spec.items() if k.endswith("_env") and isinstance(v, str)}
    return names


def repo_env_names(project_dir, repo_args):
    """Variable NAMES defined in the .env of the repos envrun is given (aliases or names from the config)."""
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            repos = json.load(f).get("repos") or []
    except (OSError, ValueError):
        return set()
    names = set()
    for r in repos:
        if not {r.get("alias"), r.get("name")} & set(repo_args):
            continue
        try:
            with open(os.path.join(project_dir, r.get("path", r["name"]), ".env")) as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            line = line[7:].lstrip() if line.startswith("export ") else line
            if "=" in line and not line.startswith("#"):
                names.add(line.split("=", 1)[0].strip())
    return names


def block(reason):
    print(f"env-guard: blocked — {reason} Env values must never enter your context or any file. Use "
          f"`.claude/angon/bin/envrun <repo> -- <command>` to run with a repo's .env, `envrun --names/--check "
          f"<repo>` to inspect names, and `envrun --system` to see which system env names are set. Ask the user "
          f"to set values themselves.", file=sys.stderr)
    sys.exit(2)


HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2[ \t]*(?=\n|$)", re.S)
SHELLS = {"sh", "bash", "zsh", "dash"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk"}  # first non-option arg is a pattern
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}


def env_path_token(token):
    """True if a whole shell word names an env file (not prose that mentions one)."""
    if not token or any(c.isspace() for c in token):
        return False
    token = token.split("=", 1)[1] if token.startswith("--") and "=" in token else token
    token = token.rsplit(":", 1)[-1]  # git's <rev>:<path> (git show HEAD:.env)
    if token.endswith(EXAMPLE_SUFFIXES):
        return False
    return bool(ENV_FILE_RE.fullmatch(token) or PROC_ENVIRON_RE.fullmatch(token))


def dumps_env(prog, args, secrets):
    """Why a command would print env values, or None."""
    if prog == "env" and all(a.startswith("-") or "=" in a for a in args):
        return "`env` without a command prints the whole environment."
    if prog == "printenv" and (not args or set(args) & secrets):
        return "`printenv` prints environment values."
    if (prog == "set" and not args) or (prog in ("export", "declare", "typeset")
                                        and all(a.startswith("-") for a in args)):
        return f"`{prog}` without names prints the environment."
    compose = args[args.index("compose") + 1:] if prog == "docker" and "compose" in args else \
        args if prog == "docker-compose" else []
    if {"config", "convert"} & set(compose) and not COMPOSE_NAMES_ONLY & set(compose):
        return "`compose config` prints the resolved values (the .env interpolated); `--services` etc. list names."
    if prog in ("echo", "printf") and secrets:
        refs = {m for a in args for m in re.findall(r"\$\{?([A-Za-z_]\w*)", a)}
        if refs & secrets:
            return f"printing {', '.join(sorted(refs & secrets))} would show a system env value."
    return None


def simple_commands(command):
    """Split a command line into simple commands (lists of words), heredoc bodies removed. None = unparseable."""
    command = HEREDOC_RE.sub("", command)
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        tokens = list(lex)
    except ValueError:
        return None
    out, cur = [], []
    for t in tokens:
        if t in OPERATORS:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def check_words(words, project_dir, secrets):
    i = 0
    while i < len(words) and re.fullmatch(r"[A-Za-z_]\w*=.*", words[i]):  # leading VAR=value assignments
        i += 1
    if i >= len(words):
        return
    prog = os.path.basename(words[i])
    args = words[i + 1:]
    if prog.startswith("python") and args and os.path.basename(args[0]) == "tasks.py":
        return  # task metadata (`--touch svc-api/.env` records a path, never reads it)
    if prog in NAMING_ONLY and not {">", ">>", "<"} & set(args):
        return
    if prog == "git" and next((a for a in args if not a.startswith("-") and a not in _git_c_dirs(args)), "") \
            in GIT_NAMING_ONLY:
        return
    if prog == "envrun":
        if "--" in args:
            sub = args[args.index("--") + 1:]
            if sub and os.path.basename(sub[0]) in DUMP_CMDS:
                block(f"`envrun ... -- {sub[0]}` would dump the values.")
            check_words(sub, project_dir, secrets | repo_env_names(project_dir, args[:args.index("--")]))
        return
    if prog in SHELLS and "-c" in args and args.index("-c") + 1 < len(args):
        check_bash(args[args.index("-c") + 1], project_dir, secrets)
        return
    reason = dumps_env(prog, args, secrets)
    if reason:
        block(reason)
    skip_pattern = prog in PATTERN_FIRST
    j = 0
    while j < len(args):
        a = args[j]
        if skip_pattern and a in ("-e", "--regexp", "-f"):
            j += 2
            continue
        if skip_pattern and not a.startswith("-"):
            skip_pattern = False  # this word is the pattern / script, not a path
            j += 1
            continue
        if env_path_token(a) or (a in ("<", ">", ">>") and j + 1 < len(args) and env_path_token(args[j + 1])):
            target = args[j + 1] if a in ("<", ">", ">>") else a
            block(f"the command touches the env file `{target}`.")
        j += 1


def _git_c_dirs(args):
    return {args[k + 1] for k, a in enumerate(args[:-1]) if a == "-C"}


def check_bash(command, project_dir, secrets):
    commands = simple_commands(command)
    if commands is None:  # unbalanced quotes etc.: fall back to the strict text scan
        if ENV_FILE_RE.search(command) or PROC_ENVIRON_RE.search(command):
            block("the command mentions an env file and could not be parsed.")
        return
    for words in commands:
        check_words(words, project_dir, secrets)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    tool = event.get("tool_name", "")
    inp = event.get("tool_input") or {}

    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        if path and is_env_file(path):
            block(f"`{path}` is an env file.")
    elif tool in ("Grep", "Glob"):
        for key in ("path", "glob", "pattern") if tool == "Glob" else ("path", "glob"):
            val = inp.get(key) or ""
            if not val:
                continue
            if (ENV_FILE_RE.search(val) and not val.endswith(EXAMPLE_SUFFIXES)) or PROC_ENVIRON_RE.search(val):
                block(f"`{val}` targets env files.")
    elif tool == "Bash":
        check_bash(inp.get("command") or "", project_dir, secret_names(project_dir))


if __name__ == "__main__":
    main()
