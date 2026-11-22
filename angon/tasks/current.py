"""The tasks in progress with their next step, for the session HUD, and the standing orders for session status.

Shapes: in_progress(tasks_root) -> [(meta, next_step | None)] by task id; next_step is the text of the first
unchecked item of the memo's `## Plan` section, None when there is none (or only the `- [ ] ...` template placeholder).
standing_orders(tasks_root) -> [(meta, task dir name, lines)]: the non-blank lines of `## Standing orders` in the memo
of each in-progress milestone (task #0109).
"""
import re

from angon.tasks.store import PLANNING_TYPES, read_meta, task_dirs

UNCHECKED_RE = re.compile(r"^\s*[-*]\s+\[ \]\s+(.*\S)\s*$")
PLACEHOLDER = "..."


def next_step(memo_text):
    """First unchecked `- [ ] item` under `## Plan` of a memo; None when there is none or it is the `...` placeholder."""
    in_plan = False
    for line in memo_text.splitlines():
        if line.startswith("## "):
            in_plan = line[3:].strip().lower() == "plan"
        elif in_plan:
            m = UNCHECKED_RE.match(line)
            if m and m.group(1) != PLACEHOLDER:
                return m.group(1)
    return None


def in_progress(tasks_root):
    """[(meta, next_step)] of every work task with status in_progress (plan containers are skipped), lowest id first."""
    out = []
    if not tasks_root.is_dir():
        return out
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if not meta or meta.get("status") != "in_progress" or meta.get("type") in PLANNING_TYPES:
            continue
        try:
            step = next_step((d / "memo.md").read_text())
        except OSError:
            step = None
        out.append((meta, step))
    return sorted(out, key=lambda t: t[0].get("id", ""))


def memo_section(memo_text, heading):
    """The non-blank lines under `## <heading>` (case-insensitive) up to the next `## ` heading; [] when absent."""
    out, inside = [], False
    for line in memo_text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == heading.lower()
        elif inside and line.strip():
            out.append(line.rstrip())
    return out


def standing_orders(tasks_root):
    """[(meta, dir name, lines)] of the in-progress milestones whose memo has a `## Standing orders` section."""
    out = []
    if not tasks_root.is_dir():
        return out
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if not meta or meta.get("status") != "in_progress" or meta.get("type") != "milestone":
            continue
        try:
            lines = memo_section((d / "memo.md").read_text(), "Standing orders")
        except OSError:
            continue
        if lines:
            out.append((meta, d.name, lines))
    return out
