"""PreToolUse hook (Bash/Edit/Write, only with the `team` key): a task dir with an owner is written only by its owner.

ADR 0031 decision 5: a file-tool write into a task dir whose task.json `owner` is another developer (not the
`git config user.email` of the team clone) is blocked (exit 2). The path resolves against the event cwd, `..` is
normalised and symlinks are followed, so `tasks/<dir>/` and `team/tasks/<dir>/` match alike; the whole dir counts,
tmp/ too. A Bash command is blocked when its text names such a dir (`<dir name>` or `tasks/<id>_`, absolute paths
too) and carries a write marker: a `>`/`>>` redirect into the dir, `write_text`/`write_bytes`, `open(..., 'w'|'a')`,
`sed -i`, or `tee`/`cp`/`mv`/`rm`/`touch`/`mkdir` as a command (task #0284). Documented limits (ADR 0004): other
Bash forms (a path built in a variable, a write after `cd` into the dir) pass, publish keeps them out of the remote
(GitBackend.stage); a marker command that only reads the dir (`cp` out of it) is blocked too; an `owner` field
changed by hand. Registered by render only with `team` (angon/render/settings.py).
"""
import json
import os
import re
import sys
from pathlib import Path

from angon.tasks import team
from angon.tasks.store import TASK_DIR_RE, load_config, read_meta


def blocked(path: str, cwd: str, project_dir: str):
    """(task dir name, owner, task id) when `path` lies in a task dir another developer owns, else None."""
    tasks = os.path.realpath(os.path.join(project_dir, "tasks"))
    real = os.path.realpath(os.path.normpath(os.path.join(cwd, os.path.expanduser(path))))
    if not real.startswith(tasks + os.sep):
        return None
    name = os.path.relpath(real, tasks).split(os.sep)[0]
    if not TASK_DIR_RE.match(name):
        return None
    meta = read_meta(Path(tasks) / name) or {}
    owner = team.other_owner(Path(project_dir), meta)
    return (name, owner, meta.get("id") or name.split("_")[0]) if owner else None


WRITE_MARKER = re.compile(r"\bwrite_(?:text|bytes)\(|\bopen\([^)]*['\"][wa]b?\+?['\"]|\bsed\s+(?:-\S+\s+)*-i"
                          r"|(?:^|[;&|(\n])\s*(?:sudo\s+)?(?:tee|cp|mv|rm|touch|mkdir)\s")


def bash_blocked(command: str, project_dir: str):
    """(task dir name, owner, task id) when the command names a task dir another developer owns and writes to it,
    else None. A text match, not a shell parser (a documented limit)."""
    tasks = Path(os.path.realpath(os.path.join(project_dir, "tasks")))
    if not tasks.is_dir():
        return None
    for d in tasks.iterdir():
        m = TASK_DIR_RE.match(d.name)
        if not m:
            continue
        named = rf"(?:\btasks/{m.group(1)}_[\w-]*|\b{re.escape(d.name)}(?![\w-]))"
        if not re.search(named, command):
            continue
        if not (WRITE_MARKER.search(command) or re.search(rf">>?\|?\s*['\"]?[^\s;&|<>'\"]*{named}", command)):
            continue
        meta = read_meta(d) or {}
        owner = team.other_owner(Path(project_dir), meta)
        if owner:
            return d.name, owner, meta.get("id") or m.group(1)
    return None


def message(name: str, owner: str, tid: str) -> str:
    return (f"owner-guard: blocked — tasks/{name}/ is owned by {team.label(owner)} ({owner}); only its owner writes "
            f"its task dir (ADR 0031). Ask them, or take it over: tasks.py claim {tid} --take-over --reason \"...\". "
            f"Bash writes into it are blocked too: do not route around this (a write the guard misses is never "
            f"published).")


def run():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    tool, inp = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool not in ("Bash", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    cfg = load_config(Path(project_dir))
    target = inp.get("command") if tool == "Bash" else inp.get("file_path") or inp.get("notebook_path")
    if not cfg or not cfg.get("team") or not target:
        return
    if tool == "Bash":
        hit = bash_blocked(target, project_dir)
    else:
        hit = blocked(target, event.get("cwd") or project_dir, project_dir)
    if hit:
        print(message(*hit), file=sys.stderr)
        sys.exit(2)


def main():
    try:
        run()
    except SystemExit:
        raise
    except Exception as e:  # exit 1 would let the edit through: fail closed
        print(f"owner-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the edit is fine, make it "
              "yourself (a shell command: `! <command>`).", file=sys.stderr)
        return 2
    return 0
