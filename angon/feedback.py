"""`angon.py feedback add|export` (/angon-feedback, task #0175): the user's own entries in notes/angon_feedback.md and
one local export file to review and share by hand. Nothing is sent: no network, no subprocess (tests pin both)."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

from angon import patterns
from angon.manifest import MANIFEST_REL
from angon.tasks import stats
from angon.tasks.store import read_meta, task_dirs

CATEGORIES = ("skill", "hook", "rule", "map", "agent", "other")  # = the feedback rule's categories
SEVERITIES = ("blocker", "annoying", "minor", "positive")
SOURCES = ("human", "agent")
EXPORT_REL = Path("notes/angon_feedback_export.md")
CAP = 60_000  # GitHub caps an issue body at 65,536 characters
TOOLING_ROOT = Path(__file__).resolve().parent.parent
# The export's sections, in order: the single source of the beta issue form (scripts/make_beta_repo.py, task #0181).
FORM_HEADINGS = ("Feedback entries", "Your answers", "Versions", "Install and usage", "Process numbers", "Patterns",
                 "Local changes", "Checklist")
QUESTIONS = ("Nickname (not your real name)", "Weeks used, roughly how many sessions",
             "Minutes from download to your first task, and what stopped you", "Top three pains", "Blockers",
             "Top positives", "Would you keep using it, and why",
             "Rules or prompts you added (CLAUDE.local.md, angon_local/), and why")
PUBLIC_CHECK = "I reviewed the export; this repo is PUBLIC"  # the form's required checkbox
ENTRY_START = re.compile(r"^- \d{4}-\d\d-\d\d \[", re.M)
MARKS_RE = re.compile(r"^- (\d{4}-\d\d-\d\d) \[[^\]]+\](?: \((\w+), (\w+)\))?", re.M)  # entry_line's (severity, source)


def entry_line(day, categories, severity, source, text):
    """One feedback line: `- <day> [<c>|<c>] (<severity>, <source>) <text>` (stats.FEEDBACK_RE reads it)."""
    return f"- {day} [{'|'.join(categories)}] ({severity}, {source}) {' '.join(text.split())}"


def add_entry(project_dir, categories, severity, source, text, today=None):
    """Append one entry to notes/angon_feedback.md; returns the line. ValueError on an unknown category/severity."""
    bad = [c for c in categories if c not in CATEGORIES]
    if bad or not categories:
        raise ValueError(f"category must be one or more of {', '.join(CATEGORIES)} (got {', '.join(bad) or 'none'})")
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {', '.join(SEVERITIES)} (got {severity})")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)} (got {source})")
    line = entry_line(today or dt.date.today().isoformat(), categories, severity, source, text)
    path = Path(project_dir) / stats.FEEDBACK_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text() if path.exists() else ""
    path.write_text(old + ("" if not old or old.endswith("\n") else "\n") + line + "\n")
    return line


def tooling_version():
    path = TOOLING_ROOT / "VERSION"
    return path.read_text().strip() if path.exists() else "unknown"


def _json(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def _minutes(start, end):
    return round((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds() / 60)


def _entries(project_dir, since_day):
    path = Path(project_dir) / stats.FEEDBACK_REL
    text = path.read_text() if path.exists() else ""
    starts = [m.start() for m in ENTRY_START.finditer(text)] + [len(text)]
    chunks = [text[a:b].strip() for a, b in zip(starts, starts[1:])]
    kept = [c for c in chunks if not since_day or c[2:12] >= since_day]
    return kept, len(chunks) - len(kept)


def _versions(project_dir):
    cfg = _json(Path(project_dir) / ".claude/angon.config.json")
    known = _json(TOOLING_ROOT / "packages.json")
    names = set(known.get("packages", {})) | set(known.get("presets", {}))
    stacks = {p.stem for p in (TOOLING_ROOT / "stacks").glob("*.md")}
    repo_stacks = sorted({s for r in cfg.get("repos", []) for s in r.get("stacks", []) if s in stacks})
    return [f"- angon: {tooling_version()}",
            "- Claude Code: <fill in: the output of `claude --version`>",
            f"- OS family: {sys.platform}",
            f"- Python: {'.'.join(map(str, sys.version_info[:3]))}",
            f"- packages/presets: {', '.join(p for p in cfg.get('packages', []) if p in names) or 'none'}",
            f"- repos: {len(cfg.get('repos', []))}; stacks: {', '.join(repo_stacks) or 'none'}"]


def _usage(project_dir, manifest, pat):
    installed = manifest.get("installed_at")
    rows = [f"- installed_at: {installed or 'unknown'}"]
    if installed:
        metas = [m for m in map(read_meta, task_dirs(Path(project_dir) / "tasks")
                                if (Path(project_dir) / "tasks").is_dir() else []) if m]
        created = min((m["created"] for m in metas if m.get("created", "") > installed), default=None)
        closed = min((m["closed"] for m in metas if m.get("status") == "done" and m.get("closed", "") > installed),
                     default=None)
        for label, when in (("first render", manifest.get("first_rendered_at")), ("first task created", created),
                            ("first task closed", closed)):
            rows.append(f"- {label}: {f'{_minutes(installed, when)} min after install' if when else 'none yet'}")
    since, sessions = pat.get("since"), pat.get("sessions")
    pruned = " (later than the install: the state file was pruned)" if since and installed and since > installed[:10] else ""
    rows += [f"- patterns since: {since or 'unknown'}{pruned}",
             f"- sessions: {sessions if sessions is not None else 'unknown'} (upper bound)"]
    return rows


def _process(project_dir):
    s = stats.collect_stats(Path(project_dir), stats.now())
    by_cat = {}
    for cat, v in s["outcome"]["feedback"]["by_category"].items():  # an agent may write any bracket: fold unknowns
        key = cat if cat in CATEGORIES else "other"
        by_cat[key] = {"n": by_cat.get(key, {}).get("n", 0) + v["n"]}
    s["outcome"]["feedback"]["by_category"] = by_cat
    fb = Path(project_dir) / stats.FEEDBACK_REL
    marks = [m for m in MARKS_RE.findall(fb.read_text() if fb.exists() else "") if m[0] <= s["as_of"][:10]]
    for key, i in (("by_severity", 1), ("by_source", 2)):  # the same entries as by_category (stats)
        counts = {}
        for m in marks:
            counts[m[i] or "unknown"] = counts.get(m[i] or "unknown", 0) + 1
        s["outcome"]["feedback"][key] = counts
    return {"process": s["process"], "outcome": s["outcome"]}


def _patterns(pat):
    since = pat.get("since")
    day = lambda d: (dt.date.fromisoformat(d) - dt.date.fromisoformat(since)).days if d and since else None
    keys = [{"key": k["key"], "has_second": k["has_second"], "calls": k.get("calls"), "sessions": k.get("sessions"),
             "shown": k.get("shown", 0), "first_day": day(k.get("first"))} for k in pat.get("keys", [])]  # no dates
    error = f', "error": {json.dumps(pat["error"])}' if "error" in pat else ""
    return ["```json", '{"keys": [', ",\n".join(json.dumps(k) for k in keys),
            f'], "decisions": {json.dumps(pat.get("decisions"))}{error}}}', "```"]  # one line per key


def _local(project_dir, manifest):
    local_md = Path(project_dir) / "CLAUDE.local.md"
    overrides = sorted(manifest.get("local_overrides") or {})
    own_dir = Path(project_dir) / "angon_local/components"
    own = [p for p in own_dir.iterdir() if (p / "component.json").is_file()
           and not (TOOLING_ROOT / "components" / p.name).is_dir()] if own_dir.is_dir() else []
    return [f"- CLAUDE.local.md lines: {len(local_md.read_text().splitlines()) if local_md.is_file() else 0}",
            f"- upstream overrides: {len(overrides)}", *(f"  - {o}" for o in overrides),
            f"- own local components: {len(own)}"]


def build_export(project_dir):
    """The export text: a warning header, the feedback entries (verbatim, newest kept within CAP), the questions for
    the tester, then numbers only (no config, repo or task names, local component names, CLAUDE.local.md content,
    session ids)."""
    manifest = _json(Path(project_dir) / MANIFEST_REL)
    pat = patterns.export(str(project_dir))
    block = lambda data: ["```json", json.dumps(data, indent=1), "```"]
    head = ["# angon feedback export", "",
            "> Nothing was sent: this file is local. angon never sends it. Review every section and redact before you "
            "share it: where you post it may be PUBLIC, and an edited issue keeps its first version.", "", ""]
    rest = {
        "Your answers": [f"- {q}: " for q in QUESTIONS],
        "Versions": _versions(project_dir),
        "Install and usage": _usage(project_dir, manifest, pat),
        "Process numbers": block(_process(project_dir)),
        "Patterns": _patterns(pat),
        "Local changes": _local(project_dir, manifest),
        "Checklist": [f"- [ ] {PUBLIC_CHECK}"],
    }
    tail = "".join(f"\n## {h}\n" + "\n".join(rest[h]) + "\n" for h in FORM_HEADINGS[1:])
    fb_head = ("## Feedback entries\n> REVIEW FIRST: written about your project; entries can name paths, clients and "
               "code.\n")
    entries, left_out = _entries(project_dir, (manifest.get("installed_at") or "")[:10])
    budget = CAP - len("\n".join(head)) - len(fb_head) - len(tail) - 200  # 200: the truncation and left-out lines
    kept = []
    for e in reversed(entries):
        if budget - len(e) - 1 < 0:
            break
        budget -= len(e) + 1
        kept.append(e)
    kept.reverse()
    dropped = len(entries) - len(kept)
    body = "\n".join(kept) + "\n" if kept else "(none)\n"
    if dropped:
        body = f"truncated: {dropped} entries (the oldest; all of them: notes/angon_feedback.md)\n" + body
    if left_out:
        body = f"left out: {left_out} entries dated before the install\n" + body
    return "\n".join(head) + fb_head + body + tail


def write_export(project_dir):
    path = Path(project_dir) / EXPORT_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_export(project_dir))
    return path


def cmd_feedback(args):
    project_dir = Path(args.project_dir).resolve()
    if args.feedback_cmd == "export":
        path = write_export(project_dir)
        print(f"wrote {path.relative_to(project_dir)} (local only, nothing sent): review it before you share it")
        return 0
    try:
        print(add_entry(project_dir, [c for c in re.split(r"[|,]", args.category) if c], args.severity, args.source,
                        args.text))
    except ValueError as exc:
        print(f"angon feedback: {exc}", file=sys.stderr)
        return 1
    return 0
