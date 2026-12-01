"""PreToolUse hook (Edit/Write, only with the `team` key): a task dir with an owner is written only by its owner.

ADR 0031 decision 5: a file-tool write into a task dir whose task.json `owner` is another developer (not the
`git config user.email` of the team clone) is blocked (exit 2). The path resolves against the event cwd, `..` is
normalised and symlinks are followed, so `tasks/<dir>/` and `team/tasks/<dir>/` match alike; the whole dir counts,
tmp/ too. Documented limits (ADR 0004): Bash writes (the hook sees file tools only; publish keeps them out of the
remote, GitBackend.stage) and an `owner` field changed by hand. Registered by render only with `team`
(angon/render/settings.py).
"""
import json
import os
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


def message(name: str, owner: str, tid: str) -> str:
    return (f"owner-guard: blocked — tasks/{name}/ is owned by {team.label(owner)} ({owner}); only its owner writes "
            f"its task dir (ADR 0031). Ask them, or take it over: tasks.py claim {tid} --take-over --reason \"...\". "
            f"Bash writes are not checked (a documented limit) and are never published: do not route around this "
            f"with them.")


def run():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    tool, inp = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool not in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    cfg = load_config(Path(project_dir))
    path = inp.get("file_path") or inp.get("notebook_path") or ""
    if not cfg or not cfg.get("team") or not path:
        return
    hit = blocked(path, event.get("cwd") or project_dir, project_dir)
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
