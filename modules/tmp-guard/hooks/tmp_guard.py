#!/usr/bin/env python3
"""PreToolUse hook: block writes to /tmp, /var/tmp and $TMPDIR.

Task scratch work must stay in tasks/NNNN_slug/{tmp,scripts,logs}/ so the user can trace and re-run it.
Exit code 2 blocks the tool call and feeds stderr back to Claude.
Allowlist: "tmp_guard": {"allow": ["<regex>", ...]} in .claude/angon.config.json, matched against the
offending path or the Bash command.
"""
import json
import os
import re
import sys

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}


def temp_roots():
    roots = ["/tmp", "/var/tmp"]
    env = os.environ.get("TMPDIR")
    if env and env.rstrip("/") not in roots:
        roots.append(env.rstrip("/"))
    return roots


def allowlist(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            return [re.compile(p) for p in json.load(f).get("tmp_guard", {}).get("allow", [])]
    except (OSError, ValueError):
        return []


def inside(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def under_temp(path, project_dir):
    path = os.path.abspath(path)
    if inside(path, os.path.abspath(project_dir)):  # the project itself may live under a temp dir
        return False
    return any(inside(path, r) for r in temp_roots())


def bash_offence(command, project_dir):
    command = command.replace(os.path.abspath(project_dir), "PROJECT_DIR")
    for root in temp_roots():
        # the path as a token: not preceded by a path/word char, followed by / or a token boundary
        m = re.search(r"(?<![\w./-])" + re.escape(root) + r"(?=/|$|[\s'\"`;|&)>])", command)
        if m:
            return root
    # mktemp without an explicit target dir defaults to the system temp
    if re.search(r"(?<![\w-])mktemp\b(?![^;|&\n]*(-p\s|--tmpdir=|\s\./|\s[\w.-]+/))", command):
        return "mktemp (system temp by default)"
    return None


def block(what, project_dir):
    rel_hint = "tasks/<current task>/tmp/ (or its scripts/ or logs/)"
    print(
        f"tmp-guard: blocked — {what} is in the system temp dir. In this project every scratch file, helper "
        f"script and log belongs to the task: use {rel_hint}; with no active task use notes/scratch/. "
        f"For mktemp, use `mktemp -p tasks/<task>/tmp`. If this is a genuine false positive (e.g. a docker "
        f"volume mapping), tell the user and ask them to allowlist it under tmp_guard.allow in "
        f".claude/angon.config.json.",
        file=sys.stderr)
    sys.exit(2)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input", {}) or {}
    allow = allowlist(project_dir)

    if tool in FILE_TOOLS:
        path = tool_input.get(FILE_TOOLS[tool]) or ""
        if path and under_temp(path, project_dir) and not any(a.search(path) for a in allow):
            block(f"`{path}`", project_dir)
    elif tool == "Bash":
        command = tool_input.get("command") or ""
        what = bash_offence(command, project_dir)
        if what and not any(a.search(command) for a in allow):
            block(f"this command references {what}", project_dir)


if __name__ == "__main__":
    main()
