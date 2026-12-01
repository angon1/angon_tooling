"""Cleanup candidates in project_dir (`tasks.py cleanup`): list them, delete only listed ones."""
import json
import re
import shutil
from pathlib import Path

from angon.tasks.worktree import SLOTS_DIR
from angon.tasks.store import CONFIG_REL, FINISHED, TaskError, all_meta, find_task, id_key, load_config

LARGE_LOGS = 5 * 1024 * 1024  # logs/ of a finished task above this size is a cleanup candidate
LOGS_KEEP = "KEEP"  # logs/KEEP (one line: why) marks a large logs/ as kept on purpose: never listed again
# worktrees/: the task slots (ADR 0029), never listed: removed only through `tasks.py worktree remove` or close
KEEP_IN_PROJECT_DIR = {"CLAUDE.md", "CLAUDE.local.md", "angon_tooling", "angon_local", "tasks", "notes", "docs",
                       SLOTS_DIR}


def by_hand(project_dir, path):
    """A top-level directory (a fresh clone, a data dir, the old envs/) is never deleted by cleanup."""
    path = path.rstrip("/")
    return "/" not in path and (path == "envs" or (project_dir / path).is_dir())


def layout_names(cfg, manifest):
    """Top-level names in project_dir that belong to the project layout: tooling dirs, rendered and seeded entries
    (setup scripts, the seeded Makefile), layout.keep_in_project_dir, the first path segment of every configured repo
    and of the team repo."""
    keep = KEEP_IN_PROJECT_DIR | set(manifest.get("root_entries", []))
    keep |= set((cfg.get("layout") or {}).get("keep_in_project_dir") or [])
    if isinstance(cfg.get("team"), dict):  # the team repo (ADR 0031)
        keep.add(Path(cfg["team"].get("path") or "team").parts[0])
    return keep | {Path(r.get("path", r["name"])).parts[0] for r in cfg.get("repos", [])}


def cleanup_candidates(tasks_root, project_dir):
    """Cleanup candidates as (path relative to project_dir, reason): unexpected top-level entries, old render
    backups, an applied config draft, notes/scratch files, tmp/ and large logs/ of finished tasks."""
    cfg = load_config(project_dir)
    manifest_path = project_dir / ".claude/angon/manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        manifest = {}
    rendered = manifest_path.stat().st_mtime if manifest_path.exists() else None
    keep = layout_names(cfg, manifest)
    out = []
    for p in sorted(project_dir.iterdir()):
        if p.name.startswith(".") or p.name in keep or re.fullmatch(r"setup_\w+\.sh", p.name):
            continue
        note = " (old env model: move the values into each repo's .env yourself first)" if p.name == "envs" else ""
        if by_hand(project_dir, p.name):
            note += "; not deleted by cleanup: decide by hand"
        out.append((f"{p.name}{'/' if p.is_dir() else ''}", f"not part of the project layout{note}"))
    backups = project_dir / "notes" / "angon_backup"
    if backups.is_dir() and rendered:
        out += [(f"notes/angon_backup/{p.name}{'/' if p.is_dir() else ''}", "backup from before the last render")
                for p in sorted(backups.iterdir()) if p.stat().st_mtime < rendered]
    draft, config_path = project_dir / "notes" / "angon.config.draft.json", project_dir / CONFIG_REL
    if draft.is_file() and config_path.is_file() and draft.read_bytes() == config_path.read_bytes():
        out.append(("notes/angon.config.draft.json", "already applied (identical to the config)"))
    scratch = project_dir / "notes" / "scratch"
    if scratch.is_dir():
        out += [(f"notes/scratch/{p.name}", "scratch file: delete, or move it into a task dir")
                for p in sorted(scratch.iterdir())]
    for tid, meta in sorted(all_meta(tasks_root).items(), key=lambda kv: id_key(kv[0])) if tasks_root.exists() else []:
        if meta.get("status") not in FINISHED:
            continue
        d = find_task(tasks_root, tid)
        tmp, logs = d / "tmp", d / "logs"
        if tmp.is_dir() and any(tmp.iterdir()):
            size = sum(f.stat().st_size for f in tmp.rglob("*") if f.is_file())
            out.append((f"{tmp.relative_to(project_dir)}/", f"tmp of a {meta['status']} task ({size // 1024} KB)"))
        size = sum(f.stat().st_size for f in logs.rglob("*") if f.is_file()) if logs.is_dir() else 0
        if size > LARGE_LOGS and not (logs / LOGS_KEEP).exists():
            out.append((f"{logs.relative_to(project_dir)}/", f"logs of a {meta['status']} task ({size // 1024} KB): "
                        f"delete, or keep on purpose → write the reason to logs/{LOGS_KEEP}"))
    return out


def delete_candidates(tasks_root, project_dir, paths):
    """Delete listed candidates, all or nothing: any path that is not a candidate, or a top-level directory,
    raises TaskError before anything is deleted. Returns one `removed <path>` line per deletion."""
    cands = {path.rstrip("/"): path for path, _ in cleanup_candidates(tasks_root, project_dir)}
    refused = [p for p in paths if p.rstrip("/") not in cands]
    if refused:
        raise TaskError(f"not cleanup candidates, nothing deleted: {', '.join(refused)}")
    refused = [p for p in paths if by_hand(project_dir, p)]
    if refused:
        raise TaskError(f"top-level directories are not deleted by cleanup, decide by hand (nothing deleted): "
                        f"{', '.join(refused)}")
    lines = []
    for p in paths:
        target = project_dir / p.rstrip("/")
        shutil.rmtree(target) if target.is_dir() and not target.is_symlink() else target.unlink()
        lines.append(f"removed {cands[p.rstrip('/')]}")
    return lines
