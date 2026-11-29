"""Coordinator session heartbeats (task #0109): one empty file `.claude/angon/state/sessions/<session_id>` per session,
its mtime the session's last sign of life. The statusLine (each turn and every refreshInterval) and session status touch
their own id; session status warns when another id was seen within ACTIVE_SECONDS, and SessionEnd deletes its own file
(task #0187). Files older than PRUNE_SECONDS are
deleted by `touch`. Nothing here raises: a heartbeat must never break the session.
"""
import os
import re
import time
from pathlib import Path

DIR_REL = ".claude/angon/state/sessions"
ACTIVE_SECONDS = 120  # the statusLine touches every 30 s; a short window keeps a quick restart from warning
PRUNE_SECONDS = 86400
SHORT = 8


def safe_id(session_id):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(session_id))


def touch(project_dir, session_id, now=None):
    """Mark `session_id` active now and delete heartbeats older than a day; no id: nothing happens."""
    if not session_id:
        return
    now = time.time() if now is None else now
    try:
        d = Path(project_dir) / DIR_REL
        d.mkdir(parents=True, exist_ok=True)
        (d / safe_id(session_id)).touch()
        for p in d.iterdir():
            if now - p.stat().st_mtime > PRUNE_SECONDS:
                p.unlink()
    except OSError:
        pass


def end(project_dir, session_id):
    """Delete `session_id`'s heartbeat (SessionEnd): the next session must not take it for a live one."""
    if not session_id:
        return
    try:
        (Path(project_dir) / DIR_REL / safe_id(session_id)).unlink(missing_ok=True)
    except OSError:
        pass


def others(project_dir, session_id, now=None):
    """[(short id, minutes since last seen)] of the other sessions seen within ACTIVE_SECONDS, most recent first."""
    now = time.time() if now is None else now
    d = Path(project_dir) / DIR_REL
    mine = safe_id(session_id) if session_id else None
    try:
        ages = [(now - p.stat().st_mtime, p.name) for p in d.iterdir() if p.name != mine]
    except OSError:
        return []
    return [(name[:SHORT], int(age // 60)) for age, name in sorted(ages) if age <= ACTIVE_SECONDS]


def warning(project_dir, session_id, now=None):
    """The session-status line about the most recent other active session, or None."""
    found = others(project_dir, session_id, now)
    if not found:
        return None
    short, minutes = found[0]
    more = f" and {len(found) - 1} more" if len(found) > 1 else ""
    return (f"⚠ Another coordinator session is active in this project_dir ({short}, {minutes} min ago{more}): two "
            "writers in one repo collide. Tell the user before writing to a repo.")
