"""PreToolUse hook (Edit/Write): the main checkout of a git root with repos[].worktrees stays on the base branch.

ADR 0029 decision 7: every task of such a root works in its slot `worktrees/<root>-<k>`, so a file-tool write into the
main checkout (the whole git root, parts and the rest) is blocked (exit 2). The path resolves against the event cwd,
`..` is normalised and symlinks are followed (also the last component: Edit/Write write through it); the root matches
by its path and by its real path. Exempt: `<repo path>/.env.local` of a configured repo (envrun reads it there), and
the hub repo (`layout.home`) root, whose tasks/, notes/, docs/ are reached through symlinks. Documented limits: Bash
writes (the hook sees file tools only), a write from one slot into another, the hub root. Registered by render only
when the project has a worktree root (angon/render/settings.py).
"""
import json
import os
import sys
from pathlib import Path

from angon.tasks import gate
from angon.tasks.store import load_config


def protected_roots(project_dir: str, cfg: dict) -> dict:
    """{root key: {absolute and real path of the root}} of the worktree roots, the hub (layout.home) root left out."""
    home = (cfg.get("layout") or {}).get("home")
    hub = {gate.root_key(cfg, r["name"]) for r in cfg.get("repos", []) if home and home in (r["name"], r.get("alias"))}
    out = {}
    for root in gate.worktree_roots(cfg):
        if root not in hub:
            full = os.path.join(project_dir, root)
            out[root] = {os.path.abspath(full), os.path.realpath(full)}
    return out


def within(path: str, dirs):
    """The dir of `dirs` that holds `path` (None when none does)."""
    return next((d for d in sorted(dirs) if path == d or path.startswith(d + os.sep)), None)


def blocked(path: str, cwd: str, project_dir: str, cfg: dict):
    """(root key, path inside the root) when `path` lies in the main checkout of a worktree root, else None."""
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    real = os.path.realpath(full)
    for root, dirs in protected_roots(project_dir, cfg).items():
        target = next((c for c in (full, real) if within(c, dirs)), None)
        if not target:
            continue
        env_local = {os.path.realpath(os.path.join(project_dir, r.get("path", r["name"]), ".env.local"))
                     for r in cfg["repos"] if gate.root_key(cfg, r["name"]) == root}
        return None if real in env_local else (root, os.path.relpath(target, within(target, dirs)))
    return None


def message(root: str, rel: str) -> str:
    return (f"worktree-guard: blocked — `{root}/` is the main checkout of a git root with parallel worktrees "
            f"(repos[].worktrees, ADR 0029); it stays on the base branch. Edit the file in the task's worktree "
            f"instead: worktrees/{os.path.basename(root)}-<k>/{rel} (`tasks.py show <id>` prints the task's slot). "
            f"Bash writes are not checked (a documented limit): do not route around this with them.")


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
    if not cfg or not path:
        return
    hit = blocked(path, event.get("cwd") or project_dir, project_dir, cfg)
    if hit:
        print(message(*hit), file=sys.stderr)
        sys.exit(2)


def main():
    try:
        run()
    except SystemExit:
        raise
    except Exception as e:  # exit 1 would let the edit through: fail closed
        print(f"worktree-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the edit is fine, make it "
              "yourself (a shell command: `! <command>`).", file=sys.stderr)
        return 2
    return 0
