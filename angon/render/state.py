"""Render keeps .claude/angon/state/ to the files the enabled components declare in component.json `state` (ADR 0022)."""
import time
from fnmatch import fnmatchcase
from pathlib import Path

STATE_REL = Path(".claude/angon/state")
STATE_MAX_AGE = 7 * 86400  # a per-session file (pattern with `*`) not modified for this long belongs to a dead session


def prune_state(state_dir, patterns, now=None, dry_run=False):
    """Delete every file under state_dir that no pattern matches (state of a disabled component, a `*.tmp` of an
    interrupted write, an old tooling's file) and every file matched only by `*` patterns and older than STATE_MAX_AGE;
    then the empty subdirs (state_dir itself stays). Returns the removed paths, relative and sorted."""
    state_dir = Path(state_dir)
    now = time.time() if now is None else now
    removed = []
    for path in sorted(state_dir.rglob("*")) if state_dir.is_dir() else []:
        if not path.is_file():
            continue
        rel = path.relative_to(state_dir).as_posix()
        matched = [p for p in patterns if fnmatchcase(rel, p)]
        stale = matched and all("*" in p for p in matched) and now - path.stat().st_mtime > STATE_MAX_AGE
        if not matched or stale:
            removed.append(rel)
            if not dry_run:
                path.unlink()
    if not dry_run:
        for d in sorted((p for p in state_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            if not any(d.iterdir()):
                d.rmdir()
    return removed
