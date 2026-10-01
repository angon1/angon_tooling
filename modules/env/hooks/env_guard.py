#!/usr/bin/env python3
"""PreToolUse hook: keep env VALUES out of the agent's context and out of files.

Blocks (exit 2):
  - Read/Edit/Write/... on env files: envs/**, `.env`, `*.env`, `.env.*` (except .env.example/.sample/.template)
  - Grep/Glob aimed at envs/ or at env files
  - Bash: any shell word that IS an env file / envs/ path (redirections included), `envrun --export`, and
    `envrun ... -- env|printenv|set|export|declare|compgen`. Prose inside quotes, heredoc bodies and grep/sed
    patterns that merely mention `.env` are not paths and pass (shlex-based; unparseable commands are
    checked strictly).
This is a guard against accidents, not a security boundary.
"""
import json
import os
import re
import shlex
import sys

EXAMPLE_SUFFIXES = (".example", ".sample", ".template")
# an env-file token: .env, x.env, .env.local ... but not .env.example etc.
ENV_FILE_RE = re.compile(r"(?<![\w-])(?:[\w./-]*/)?(?:[\w-]*\.env|\.env(?:\.[\w-]+)?)(?![\w.-])")
ENVRUN_RE = re.compile(r"(?:^|[\s;&|(])(?:\S*/)?envrun\b")
DUMP_CMDS = {"env", "printenv", "set", "export", "declare", "compgen"}


def is_env_file(path):
    name = os.path.basename(path.rstrip("/"))
    if name.endswith(EXAMPLE_SUFFIXES):
        return False
    return name == ".env" or name.endswith(".env") or name.startswith(".env.")


def in_envs_dir(path, project_dir):
    p = os.path.abspath(os.path.join(project_dir, path))
    envs = os.path.join(os.path.abspath(project_dir), "envs")
    return p == envs or p.startswith(envs + "/")


def block(reason):
    print(f"env-guard: blocked — {reason} Env values must never enter your context or any file. Use "
          f"`.claude/angon/bin/envrun <alias> -- <command>` to run with them, and `envrun --names/--check "
          f"<alias>` to inspect names. Ask the user to set values themselves.", file=sys.stderr)
    sys.exit(2)


HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2[ \t]*(?=\n|$)", re.S)
SHELLS = {"sh", "bash", "zsh", "dash"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk"}  # first non-option arg is a pattern
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}


def env_path_token(token, project_dir):
    """True if a whole shell word names an env file or the envs/ dir (not prose that mentions one)."""
    if not token or any(c.isspace() for c in token):
        return False
    token = token.split("=", 1)[1] if token.startswith("--") and "=" in token else token
    if token.endswith(EXAMPLE_SUFFIXES):
        return False
    if re.fullmatch(r"(?:[\w.~/-]*/)?envs(?:/\S*)?", token) or in_envs_dir(token, project_dir) and "/" in token:
        return True
    return bool(ENV_FILE_RE.fullmatch(token))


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


def check_words(words, project_dir):
    i = 0
    while i < len(words) and re.fullmatch(r"[A-Za-z_]\w*=.*", words[i]):  # leading VAR=value assignments
        i += 1
    if i >= len(words):
        return
    prog = os.path.basename(words[i])
    args = words[i + 1:]
    if prog == "envrun":
        if "--export" in args:
            block("`envrun --export` prints values; it is for the user's own shell only.")
        if "--" in args:
            sub = args[args.index("--") + 1:]
            if sub and os.path.basename(sub[0]) in DUMP_CMDS:
                block(f"`envrun ... -- {sub[0]}` would dump the values.")
            check_words(sub, project_dir)
        return
    if prog in SHELLS and "-c" in args and args.index("-c") + 1 < len(args):
        check_bash(args[args.index("-c") + 1], project_dir)
        return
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
        if env_path_token(a, project_dir) or (a in ("<", ">", ">>") and j + 1 < len(args)
                                               and env_path_token(args[j + 1], project_dir)):
            target = args[j + 1] if a in ("<", ">", ">>") else a
            block(f"the command touches the env file or dir `{target}`.")
        j += 1


def check_bash(command, project_dir):
    commands = simple_commands(command)
    if commands is None:  # unbalanced quotes etc.: fall back to the strict text scan
        if re.search(r"(?<![\w.-])envs/", command) or ENV_FILE_RE.search(command):
            block("the command mentions an env file and could not be parsed.")
        return
    for words in commands:
        check_words(words, project_dir)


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
        if path and (is_env_file(path) or in_envs_dir(path, project_dir)):
            block(f"`{path}` is an env file.")
    elif tool in ("Grep", "Glob"):
        for key in ("path", "glob", "pattern") if tool == "Glob" else ("path", "glob"):
            val = inp.get(key) or ""
            if not val:
                continue
            if re.search(r"(^|/)envs(/|$)", val) or in_envs_dir(val, project_dir):
                block(f"`{val}` targets envs/.")
            if ENV_FILE_RE.search(val) and not val.endswith(EXAMPLE_SUFFIXES):
                block(f"`{val}` targets env files.")
    elif tool == "Bash":
        check_bash(inp.get("command") or "", project_dir)


if __name__ == "__main__":
    main()
