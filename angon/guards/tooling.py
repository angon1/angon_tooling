"""PreToolUse hook: project sessions do not edit angon_tooling/ (the upstream starting point).

The project's own tooling changes go to angon_local/ (same layout, overlaid on render). Owners of a fork who
want to edit angon_tooling directly set "tooling": {"editable": true} in .claude/angon.config.json.
Blocks (exit 2): Edit/Write/MultiEdit/NotebookEdit under angon_tooling; Bash writers (redirection, tee, sed -i,
mv/rm/touch/..., cp/rsync/install *into* it) and mutating git in it (`git -C angon_tooling ...`, or git after
`cd angon_tooling`). Reads are fine, including listing forms such as `git branch --show-current`, `git tag`,
`git stash list`, and so are `fetch`, `checkout` and `switch` (pinning the instance to a release tag).
Paths resolve against the `cd` of the same command; a symlink as the last path component is not followed.
Best effort, not a security boundary.
"""
import json
import os
import re
import shlex
import sys

WRITERS = {"tee", "touch", "rm", "rmdir", "mkdir", "mv", "ln", "chmod", "truncate", "patch", "unlink"}
COPIERS = {"cp", "rsync", "install"}  # only the destination (last argument) matters
GIT_MUTATING = {"commit", "push", "reset", "merge", "rebase", "stash", "restore", "clean",
                "am", "apply", "cherry-pick", "revert", "rm", "mv", "add", "pull", "tag", "branch"}
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2[ \t]*(?=\n|$)", re.S)


def message():
    return ("tooling-guard: blocked — angon_tooling/ is the upstream starting point and is not edited from a project "
            "session. Put the project's tooling change in angon_local/ (same layout: "
            "angon_local/components/<component>/..., angon_local/stacks/<name>.md — copy the upstream file there and edit it), then run "
            "`python3 angon_tooling/scripts/angon.py render`; log ideas worth sending upstream in "
            "notes/angon_feedback.md. (Working on your own fork? Set \"tooling\": {\"editable\": true} in the config.)")


def block():
    print(message(), file=sys.stderr)
    sys.exit(2)


def under(path, roots, cwd):
    if not path or any(c.isspace() for c in path):
        return False
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
    return any(full == r or full.startswith(r + os.sep) for r in roots)


def commands(command):
    lex = shlex.shlex(HEREDOC_RE.sub("", command), posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        tokens = list(lex)
    except ValueError:
        return []
    out, cur = [], []
    for t in tokens:
        if t in OPERATORS:
            out, cur = (out + [cur] if cur else out), []
        else:
            cur.append(t)
    return out + [cur] if cur else out


BRANCH_WRITE_OPTS = {"-d", "-D", "-m", "-M", "-c", "-C", "-f", "--delete", "--move", "--copy", "--force",
                     "-u", "--set-upstream-to", "--unset-upstream", "--edit-description", "-t", "--track"}
TAG_WRITE_OPTS = {"-d", "--delete", "-a", "--annotate", "-s", "--sign", "-f", "--force", "-m", "-F", "-u"}


def git_mutates(rest):
    """rest = the git arguments after `-C <dir>` (or after `git`). Listing forms of branch/tag/stash read."""
    sub_i = next((i for i, a in enumerate(rest) if not a.startswith("-")), None)
    if sub_i is None:
        return False
    sub, args = rest[sub_i], rest[sub_i + 1:]
    opts = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    positional = [a for a in args if not a.startswith("-")]
    listing = bool(opts & {"-l", "--list"})
    if sub == "branch":
        return bool(opts & BRANCH_WRITE_OPTS) or (bool(positional) and not listing)
    if sub == "tag":
        return bool(opts & TAG_WRITE_OPTS) or (bool(positional) and not listing)
    if sub == "stash":
        return not positional or positional[0] not in ("list", "show")
    return sub in GIT_MUTATING


def check_bash(command, roots, cwd):
    for words in commands(command):
        for i, w in enumerate(words):
            if w in (">", ">>") and i + 1 < len(words) and under(words[i + 1], roots, cwd):
                block()
        words = [w for w in words if not re.fullmatch(r"[A-Za-z_]\w*=.*", w)] or words
        prog, args = os.path.basename(words[0]), [a for a in words[1:] if a not in (">", ">>", "<")]
        paths = [a for a in args if not a.startswith("-")]
        if prog == "cd":
            cwd = os.path.join(cwd, os.path.expanduser(paths[0] if paths else "~"))
        elif prog == "git" and "-C" in args and args.index("-C") + 1 < len(args):
            if under(args[args.index("-C") + 1], roots, cwd) and git_mutates(args[args.index("-C") + 2:]):
                block()
        elif prog == "git" and under(cwd, roots, cwd) and git_mutates(args):
            block()
        elif prog in WRITERS and any(under(a, roots, cwd) for a in paths):
            block()
        elif prog == "sed" and any(a.startswith("-i") or a == "--in-place" for a in args) \
                and any(under(a, roots, cwd) for a in paths):
            block()
        elif prog in COPIERS and paths and under(paths[-1], roots, cwd):
            block()
        elif prog in ("sh", "bash") and "-c" in args and args.index("-c") + 1 < len(args):
            check_bash(args[args.index("-c") + 1], roots, cwd)


def run():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            if json.load(f).get("tooling", {}).get("editable") is True:
                return
    except (OSError, ValueError):
        pass
    link = os.path.join(project_dir, "angon_tooling")
    roots = {os.path.realpath(link), os.path.abspath(link)}
    tool, inp = event.get("tool_name", ""), event.get("tool_input") or {}
    cwd = event.get("cwd") or project_dir
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        if under(inp.get("file_path") or inp.get("notebook_path") or "", roots, cwd):
            block()
    elif tool == "Bash":
        check_bash(inp.get("command") or "", roots, cwd)


def main():
    try:
        run()
    except Exception as e:  # exit 1 would let the command through: fail closed
        print(f"tooling-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the command is fine, "
              "run it yourself with `! <command>`.", file=sys.stderr)
        return 2
