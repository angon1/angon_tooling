"""PreToolUse hook: block writes to /tmp, /var/tmp and $TMPDIR.

Bash commands are checked word by word, and a temp root counts only at the start of a word (or after `=`, a quote,
`(`, `<`, `>`, `:`), so `tasks/x_*/tmp` is not one. Text that merely mentions a temp path passes: `echo`/`printf`
text, a grep/sed pattern, the command run inside a container (`docker exec`, `kubectl exec`), where /tmp is its own.
`mktemp` counts only as a command word. A leading shell keyword (`if`, `while`, `until`, `do`, `!`, ...) is skipped,
so the program after it decides. Limits: heredoc bodies are never checked (code in `python3 - <<EOF` too);
a bare `mktemp` in a command shlex cannot split is not caught. Reading with the Read tool is never blocked.

Task scratch work must stay in tasks/NNNN_slug/{tmp,scripts,logs}/ so the user can trace and re-run it.
Exit code 2 blocks the tool call and feeds stderr back to Claude.
Allowlist: "tmp_guard": {"allow": ["<regex>", ...]} in .claude/angon.config.json, matched against the
offending path or the Bash command.
"""
import json
import os
import re
import shlex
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


HEREDOC_RE = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*)\n.*?\n\s*\3[ \t]*(?=\n|$)", re.S)  # group 1 kept
TEXT_CMDS = {"echo", "printf"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk"}
CONTAINER_EXEC = {"docker", "podman", "kubectl"}
READ_ONLY = {"cat", "head", "tail", "ls", "wc", "stat", "file", "grep", "egrep", "fgrep", "rg"}
HARNESS_DIR = re.compile(r"/tmp/claude-%d/" % os.getuid())  # Claude Code's own dir (background task output)
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
KEYWORDS = {"!", "if", "then", "elif", "else", "while", "until", "do", "{"}  # skipped: the program after them decides


def mentions_temp(text):
    for root in temp_roots():
        # the path at the start of a word, followed by / or a token boundary
        if re.search(r"(?:^|(?<=[\s='\"`(<>:]))" + re.escape(root) + r"(?=/|$|[\s'\"`;|&)>:])", text):
            return root
    return None


def simple_commands(command):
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
        elif cur or t not in KEYWORDS:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def target_words(words):
    out = _target_words(words)
    i = 0
    while i < len(words) and re.fullmatch(r"[A-Za-z_]\w*=.*", words[i]):
        i += 1
    if i < len(words) and os.path.basename(words[i]) in READ_ONLY:  # reading the harness's own files is fine
        out = [w for k, w in enumerate(out) if not (HARNESS_DIR.match(w) and (k == 0 or out[k - 1] not in (">", ">>")))]
    return out


def _target_words(words):
    """The words of one simple command that can name a host path (text, patterns, container args dropped)."""
    i = 0
    while i < len(words) and re.fullmatch(r"[A-Za-z_]\w*=.*", words[i]):
        i += 1
    if i >= len(words):
        return words  # an assignment alone: x=/tmp/a
    prog, args = os.path.basename(words[i]), words[i + 1:]
    redirects = [args[k + 1] for k, a in enumerate(args[:-1]) if a in (">", ">>", "<")]
    if prog in TEXT_CMDS:
        return redirects
    if prog in CONTAINER_EXEC and "exec" in args:
        return [words[i]] + args[:args.index("exec")] + redirects
    if prog in PATTERN_FIRST:
        out, skipped, j = [], False, 0
        while j < len(args):
            if not skipped and args[j] in ("-e", "--regexp"):
                skipped, j = True, j + 2
                continue
            if not skipped and not args[j].startswith("-"):
                skipped, j = True, j + 1
                continue
            out.append(args[j])
            j += 1
        return out
    return words[i:]


def bash_offence(command, project_dir):
    command = command.replace(os.path.abspath(project_dir), "PROJECT_DIR")
    command = HEREDOC_RE.sub(r"\1", command)
    commands = simple_commands(command)
    if commands is None:  # unparseable: strict text scan
        return mentions_temp(command)
    root = next((r for words in commands for w in target_words(words) for r in [mentions_temp(w)] if r), None)
    # a mktemp command without an explicit target dir defaults to the system temp
    if not root and any(os.path.basename(c[0]) == "mktemp" and not any(a.startswith(("-p", "--tmpdir")) or "/" in a
                                                                    for a in c[1:]) for c in commands):
        return "mktemp (system temp by default)"
    return root


def block(what, project_dir):
    rel_hint = "tasks/<current task>/tmp/ (or its scripts/ or logs/)"
    print(
        f"tmp-guard: blocked — {what} is in the system temp dir. In this project every scratch file, helper "
        f"script and log belongs to the task: use {rel_hint}; with no active task use notes/scratch/. "
        f"For mktemp, use `mktemp -p tasks/<task>/tmp`; to only read a file there, use the Read tool. If this is a "
        f"genuine false positive (e.g. a docker volume mapping), tell the user and ask them to allowlist it under "
        f"tmp_guard.allow in .claude/angon.config.json.",
        file=sys.stderr)
    sys.exit(2)


def run():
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


def main():
    try:
        run()
    except Exception as e:  # exit 1 would let the command through: fail closed
        print(f"tmp-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the command is fine, "
              "run it yourself with `! <command>`.", file=sys.stderr)
        return 2
