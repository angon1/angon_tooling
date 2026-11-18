"""Read-only process and outcome metrics from tasks/ and notes/angon_feedback.md (`tasks.py stats`)."""
import datetime as dt
import re
from pathlib import Path

from angon.tasks.store import PLANNING_TYPES, TaskError, now, read_meta, task_dirs

CODE_TYPES = ("feature", "bugfix", "hotfix", "refactor")
FIX_TYPES = ("bugfix", "hotfix")
FEEDBACK_REL = Path("notes/angon_feedback.md")
FEEDBACK_RE = re.compile(r"^- (\d{4}-\d\d-\d\d) \[([^\]]+)\]", re.M)
USER_QUOTE_RE = re.compile(r"User decided[^\n]*[\"“„]")
# A test result in the memo's `## Tests`: pytest/jest counts (`3 passed`, `1 failed`), unittest's `OK`, `FAILED`.
TEST_RESULT_RE = re.compile(r"\b\d+ (passed|failed)\b|\bOK\b|\bFAILED\b")
NOT_AVAILABLE = ("close checks green first time (needs M3)", "red CI after a push (needs CI)")


def parse_as_of(text):
    """ISO timestamp for --as-of: a date alone means the end of that day; None means now."""
    if not text:
        return now()
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        raise TaskError(f"--as-of: not a date or datetime: {text}") from None
    if len(text) <= 10:
        parsed = parsed.replace(hour=23, minute=59, second=59)
    return parsed.isoformat(timespec="seconds")


def memo_section(text, name):
    """Body of the `## name` section of a memo, HTML comments stripped."""
    m = re.search(rf"^## {name}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S).strip() if m else ""


def tests_recorded(memo_text):
    """The memo's `## Tests` section holds a test result (TEST_RESULT_RE), not just any text."""
    return bool(TEST_RESULT_RE.search(memo_section(memo_text, "Tests")))


def shared_area(a, b):
    """Two touched paths overlap: identical or one is a directory prefix of the other, sharing >= 2 components."""
    pa, pb = Path(a).parts, Path(b).parts
    n = min(len(pa), len(pb))
    return n >= 2 and pa[:n] == pb[:n]


def collect_stats(project_dir, as_of):
    """Metrics of tasks created and closed up to as_of (ISO), read-only."""
    tasks_root = project_dir / "tasks"
    closed = {}  # id -> (meta, dir, closed timestamp)
    created = {}
    for d in task_dirs(tasks_root) if tasks_root.exists() else []:
        meta = read_meta(d)
        if not meta or meta.get("created", "") > as_of:
            continue
        created[meta["id"]] = meta
        if meta.get("status") == "done" and meta.get("type") not in PLANNING_TYPES:
            when = meta.get("closed") or meta.get("updated", "")
            if when <= as_of:
                closed[meta["id"]] = (meta, d, when)
    code = {i: v for i, v in closed.items() if v[0].get("type") in CODE_TYPES}

    def text(d, name):
        return (d / name).read_text() if (d / name).exists() else ""

    process = {
        "closed": len(closed),
        "code": len(code),
        "tests_in_memo": sum(1 for _, d, _ in code.values() if tests_recorded(text(d, "memo.md"))),
        "plan": sum(1 for _, d, _ in code.values() if (d / "implementation_plan.md").exists()),
        "decisions": sum(1 for _, d, _ in closed.values() if (d / "decisions.md").exists()),
        "user_decisions_quoted": sum(1 for _, d, _ in closed.values()
                                     if USER_QUOTE_RE.search(text(d, "decisions.md"))),
    }

    fixes, fixed = [], set()
    for fid, (fmeta, _, _) in code.items():
        if fmeta["type"] not in FIX_TYPES:
            continue
        born = dt.datetime.fromisoformat(fmeta["created"])
        for xid, (xmeta, _, when) in code.items():
            if xid == fid:
                continue
            age = born - dt.datetime.fromisoformat(when)
            if not dt.timedelta(0) <= age <= dt.timedelta(days=14):
                continue
            linked = xid in fmeta.get("depends_on", []) or xid == fmeta.get("parent")
            area = any(shared_area(a, b) for a in fmeta.get("touched", []) for b in xmeta.get("touched", []))
            if linked or area:
                fixes.append({"fix": fid, "after": xid})
                fixed.add(xid)

    counts = {}
    entries = 0
    fb = project_dir / FEEDBACK_REL
    for day, cats in FEEDBACK_RE.findall(fb.read_text() if fb.exists() else ""):
        if day > as_of[:10]:
            continue
        entries += 1
        for cat in {c.strip() for c in re.split(r"[|,]", cats) if c.strip()}:
            counts[cat] = counts.get(cat, 0) + 1
    per10 = lambda n: round(n / len(closed) * 10, 1) if closed else 0
    outcome = {
        "fix_within_14d": {"count": len(fixed), "of": len(code), "fixes": fixes},
        "feedback": {"entries": entries, "per_10_tasks": per10(entries),
                     "by_category": {c: {"n": n, "per_10": per10(n)}
                                     for c, n in sorted(counts.items(), key=lambda kv: -kv[1])}},
        "close_checks_green_first_time": None,
        "red_ci_after_push": None,
    }
    containers = sum(1 for m in created.values() if m.get("status") == "done" and m.get("type") in PLANNING_TYPES)
    return {"as_of": as_of, "process": process, "outcome": outcome, "not_available": list(NOT_AVAILABLE),
            "containers": containers}


def format_stats(s):
    """The text report of collect_stats()."""
    p, o = s["process"], s["outcome"]
    pct = lambda n, of, unit: f"{round(n * 100 / of)}% of {unit}" if of else "-"
    fx, fb = o["fix_within_14d"], o["feedback"]
    cats = ", ".join(f"{c} {v['per_10']}" for c, v in list(fb["by_category"].items())[:5])
    rows = [
        f"angon stats as of {s['as_of']} (closed = done, containers excluded)",
        "process",
        f"  closed tasks                 {p['closed']:4}   (+{s['containers']} milestones/roadmaps, not counted)",
        f"  code tasks                   {p['code']:4}   feature/bugfix/hotfix/refactor",
        f"  tests in memo                {p['tests_in_memo']:4}   {pct(p['tests_in_memo'], p['code'], 'code')}",
        f"  implementation_plan.md       {p['plan']:4}   {pct(p['plan'], p['code'], 'code')}",
        f"  decisions.md                 {p['decisions']:4}   {pct(p['decisions'], p['closed'], 'closed')}",
        f"  user decisions with quote    {p['user_decisions_quoted']:4}   {pct(p['user_decisions_quoted'], p['closed'], 'closed')}",
        "outcome",
        f"  fix within 14 days           {fx['count']:4}   {pct(fx['count'], fx['of'], 'code tasks')} (closed code tasks that got a "
        "bugfix/hotfix, linked or same area)",
        f"  feedback per 10 tasks        {fb['per_10_tasks']:4}   {cats}",
        "  close checks green 1st time  not available yet (M3)",
        "  red CI after a push          not available yet (needs CI)",
    ]
    return "\n".join(rows)
