#!/usr/bin/env python3
"""PreToolUse hook: keep env VALUES out of the agent's context and out of files.

Blocks (exit 2):
  - Read/Edit/Write/... on env files: envs/**, `.env`, `*.env`, `.env.*` (except .env.example/.sample/.template)
  - Grep/Glob aimed at envs/ or at env files
  - Bash commands touching env files other than through `envrun`, `envrun --export`, and
    `envrun ... -- env|printenv|set|export|declare|compgen`
This is a guard against accidents, not a security boundary.
"""
import json
import os
import re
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


def check_bash(command, project_dir):
    if ENVRUN_RE.search(command):
        if re.search(r"envrun\b[^;&|\n]*--export", command):
            block("`envrun --export` prints values; it is for the user's own shell only.")
        m = re.search(r"envrun\b[^;&|\n]*?\s--\s+(\S+)", command)
        if m and os.path.basename(m.group(1)) in DUMP_CMDS:
            block(f"`envrun ... -- {m.group(1)}` would dump the values.")
        # the rest of an envrun line is fine, but other parts of the command line are still checked
        command = re.sub(r"(?:\S*/)?envrun\b[^;&|\n]*", " ", command)
    if re.search(r"(?<![\w.-])envs/", command) or f"{os.path.abspath(project_dir)}/envs" in command:
        block("the command touches envs/ directly.")
    for m in ENV_FILE_RE.finditer(command):
        token = m.group(0)
        if not token.endswith(EXAMPLE_SUFFIXES) and not token.startswith("--"):
            block(f"the command touches the env file `{token}`.")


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
