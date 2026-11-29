"""`angon.py uninstall`: remove the instance from a project_dir; a plan without --yes (task #0176).

Removed: every file the manifest lists, the generated task views, `.claude/angon/` and our git hooks (a hook of the
project's that ours chained is restored). Restored: the files render --adopt backed up to notes/angon_backup/ (the
newest copy), only where nothing else stays at that path. Kept: tasks/, notes/, docs/, angon_local/, the config,
seeded and project-owned files. angon_tooling/ itself is left for the user to delete.
"""
import json
import os
import shutil
from pathlib import Path

from angon.config.base import CONFIG_REL, MANIFEST_REL, die
from angon.render.commands import remove_generated
from angon.render.githooks import GIT_HOOKS, hooks_dir, inside_project, uninstall_git_hook
from angon.tasks.mapfile import DEFAULT_STATUS_PAGE, ROADMAP_HTML, TASKS_MAP

BACKUP_DIR = Path("notes/angon_backup")
TASK_VIEWS = (f"tasks/{TASKS_MAP}", f"tasks/{ROADMAP_HTML}")  # plus layout.status_page; written by tasks.py build-map


def task_views(project_dir):
    """The generated task views that exist; none under a layout symlink (they live in a repo then: not ours to touch)."""
    cfg_path = project_dir / CONFIG_REL
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    page = (cfg.get("layout") or {}).get("status_page") or DEFAULT_STATUS_PAGE
    return [rel for rel in (page, *TASK_VIEWS)
            if (project_dir / rel).is_file() and not (project_dir / Path(rel).parts[0]).is_symlink()]


def backups(project_dir, removed):
    """{rel: newest backup copy} of the files to restore: those removed now or no longer present."""
    newest = {}
    root = project_dir / BACKUP_DIR
    for stamp in sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []:
        for f in sorted(stamp.rglob("*")):  # oldest stamp first: the newest copy wins
            if f.is_file():
                newest[f.relative_to(stamp).as_posix()] = f
    return {rel: f for rel, f in sorted(newest.items()) if rel in removed or not (project_dir / rel).exists()}


def git_hook_actions(project_dir, repos, dry_run):
    """[(hook path relative to project_dir, "removed" | "restored")] for our hooks in the manifest's repos."""
    out = []
    for path in repos:
        hooks, _ = hooks_dir(project_dir / path)
        if hooks is None:
            continue
        for name in GIT_HOOKS:
            done = uninstall_git_hook(hooks, name, dry_run)
            if done:
                out.append((os.path.relpath(hooks / name, project_dir), done))
    return out


def cmd_uninstall(args):
    project_dir = Path(args.project_dir).resolve()
    manifest_path = project_dir / MANIFEST_REL
    if not manifest_path.is_file():
        die(f"no angon instance in {project_dir}: {MANIFEST_REL} is missing")
    manifest = json.loads(manifest_path.read_text())
    files = [rel for rel in manifest.get("files", []) if inside_project(rel) and (project_dir / rel).is_file()]
    removed = files + task_views(project_dir)
    restore = backups(project_dir, set(removed))
    repos = [p for p in manifest.get("git_hooks", []) if inside_project(p)]
    hooks = git_hook_actions(project_dir, repos, dry_run=not args.yes)

    if args.yes:
        for rel in removed:
            if (project_dir / rel).exists():  # a removed script's dir may have gone with an earlier file
                remove_generated(project_dir, rel)
        instance = project_dir / MANIFEST_REL.parent
        if instance.exists():
            shutil.rmtree(instance)
        parent = instance.parent
        while parent != project_dir and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
        for rel, src in restore.items():
            (project_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, project_dir / rel)

    print("angon uninstall: done" if args.yes else
          "angon uninstall: plan (nothing changed: run again with --yes to do it)")
    print("remove:")
    for rel in removed:
        print(f"  - {rel}")
    print(f"  - {MANIFEST_REL.parent}/ (instance code, state and manifest)")
    for rel, done in hooks:
        note = "; original restored" if done == "restored" else ""
        print(f"  - {rel} (git {Path(rel).name} hook{note})")
    if restore:
        print(f"restore (render --adopt backups, {BACKUP_DIR}/ stays):")
        for rel, src in restore.items():
            print(f"  < {rel} (from {src.relative_to(project_dir)})")
    print(f"keep: tasks/ notes/ docs/ angon_local/ {CONFIG_REL}, seeded and your own files (Makefile, CLAUDE.local.md, "
          ".claude/settings.local.json)")
    print("last step, yourself, when you are done with it: rm -rf angon_tooling")
