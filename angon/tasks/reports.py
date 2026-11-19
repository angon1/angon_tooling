"""Subagent report capture (ADR 0018): the SubagentStop hook writes a subagent's final text into the task dir; close
reads it back (gate `report` row).

File: tasks/NNNN_slug/reports/<prefix>_<n>.md, prefix = the repo alias for `angon-<alias>-specialist`, else the
agent_type; n counts up from 1 and a file is never overwritten. Content: a header written here (agent, repo, branch,
head, dirty, captured, source), a `---` line, then the agent's text verbatim.
"""
import datetime as dt
import json
import re
import subprocess
from pathlib import Path

from angon.tasks.store import PLANNING_TYPES, read_meta, repo_names, task_dirs

# helper and locator agents never write a report worth keeping; `fork` inherits the coordinator's context
SKIP_TYPES = ("Explore", "angon-code-searcher", "angon-log-reader", "claude-code-guide", "statusline-setup", "fork")
SPECIALIST_RE = re.compile(r"^angon-(.+)-specialist$")
TESTS_RE = re.compile(r"^##\s+Tests\b", re.M)
SEPARATOR = "\n---\n"
HANDBACK_TOOL = "SubagentHandback"


def report_text(event: dict) -> tuple[str, str] | None:
    """(text, source) of the agent's final report: the last SubagentHandback `input.message` in
    agent_transcript_path (source "handback"), else last_assistant_message ("last_message"); None when neither has
    text."""
    message = None
    try:
        with open(event.get("agent_transcript_path") or "") as f:
            for line in f:
                try:
                    content = (json.loads(line).get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                for c in content if isinstance(content, list) else []:
                    if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == HANDBACK_TOOL:
                        message = (c.get("input") or {}).get("message") or message
    except OSError:
        pass
    if message and message.strip():
        return message, "handback"
    last = event.get("last_assistant_message")
    return (last, "last_message") if last and last.strip() else None


def in_progress(tasks_root: Path) -> list:
    """[(task dir, meta)] of the work tasks in progress, lowest id first."""
    out = []
    for d in task_dirs(tasks_root) if tasks_root.is_dir() else []:
        meta = read_meta(d)
        if meta and meta.get("status") == "in_progress" and meta.get("type") not in PLANNING_TYPES:
            out.append((d, meta))
    return sorted(out, key=lambda t: t[1].get("id", ""))


def target(tasks_root: Path, cfg: dict, agent_type: str):
    """Where a report of agent_type goes: (task dir, file prefix, repo name or None). A specialist maps by alias to
    the single in-progress work task with that repo; any other type (not in SKIP_TYPES) to the single in-progress
    work task of the project. No target: a str naming why (a specialist: shown as a warning) or None (silent)."""
    if not agent_type or agent_type in SKIP_TYPES:
        return None
    tasks = in_progress(tasks_root)
    m = SPECIALIST_RE.match(agent_type)
    if not m:
        return (tasks[0][0], re.sub(r"[^\w.-]", "_", agent_type), None) if len(tasks) == 1 else None
    repo = repo_names(cfg).get(m.group(1))
    if not repo:
        return f"no repo with alias {m.group(1)}"
    hits = [(d, meta) for d, meta in tasks if repo in (meta.get("repos") or [])]
    if len(hits) != 1:
        return (f"{len(hits) or 'no'} work task{'s' * (len(hits) > 1)} in progress with repo {repo}"
                + (f" ({', '.join(meta['id'] for _, meta in hits)})" if hits else ""))
    alias = next((r.get("alias") or r["name"] for r in cfg.get("repos", []) if r["name"] == repo), repo)
    return hits[0][0], alias, repo


def _git(path: Path, *args) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def next_path(folder: Path, prefix: str) -> Path:
    """reports/<prefix>_<n>.md with n = 1 + the highest existing n of that prefix."""
    taken = [int(m.group(1)) for p in folder.glob(f"{prefix}_*.md")
             if (m := re.fullmatch(rf"{re.escape(prefix)}_(\d+)\.md", p.name))]
    return folder / f"{prefix}_{max(taken, default=0) + 1}.md"


def capture(project_dir: Path, event: dict) -> tuple[Path | None, str | None]:
    """Write the report of a SubagentStop event. Returns (written path or None, warning or None)."""
    agent_type = event.get("agent_type") or ""
    cfg = json.loads((project_dir / ".claude/angon.config.json").read_text()) \
        if (project_dir / ".claude/angon.config.json").exists() else {}
    where = target(project_dir / "tasks", cfg, agent_type)
    if not isinstance(where, tuple):
        return None, where and f"{agent_type}: {where}; report not saved"
    task_dir, prefix, repo = where
    found = report_text(event)
    if not found:
        return None, (f"{agent_type}: no final text (no {HANDBACK_TOOL} message, no last message); report not saved"
                      if repo else None)
    text, source = found
    fields = [("agent", f"{agent_type} (agent_id {event.get('agent_id') or '?'})")]
    if repo:
        path = project_dir / next((r.get("path") or r["name"] for r in cfg.get("repos", []) if r["name"] == repo))
        fields += [("repo", repo), ("branch", _git(path, "rev-parse", "--abbrev-ref", "HEAD") or "?"),
                   ("head", _git(path, "rev-parse", "HEAD") or "?"),
                   ("dirty", "?" if (st := _git(path, "status", "--porcelain")) is None else "yes" if st else "no")]
    fields += [("captured", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")), ("source", source)]
    folder = task_dir / "reports"
    folder.mkdir(exist_ok=True)
    while True:
        path = next_path(folder, prefix)
        try:
            with open(path, "x") as f:
                f.write(f"# Report {path.stem} — task {task_dir.name[:4]}\n"
                        + "".join(f"- {k}: {v}\n" for k, v in fields) + SEPARATOR.lstrip("\n") + text)
            return path, None
        except FileExistsError:
            continue


def header(path: Path) -> dict:
    """{field: value} of a report file's header (the `- key: value` lines before the `---` line)."""
    head = path.read_text().split(SEPARATOR, 1)[0]
    return dict(m.groups() for m in re.finditer(r"^- (\w+): (.*)$", head, re.M))


def close_row(task_dir: Path, alias: str, repo: str, branch: str) -> dict:
    """Gate row `report` of one repo: the newest reports/<alias>_<n>.md whose body has a `## Tests` section must have
    been captured on `branch` (the header's branch; its head is information only)."""
    found = sorted(((int(m.group(1)), p) for p in task_dir.glob(f"reports/{alias}_*.md")
                    if (m := re.fullmatch(rf"{re.escape(alias)}_(\d+)\.md", p.name))), reverse=True)
    skip = '; a fallback (general-purpose) specialist or your own change: --skip report --reason "..."'
    for _, path in found:
        if TESTS_RE.search(path.read_text().partition(SEPARATOR)[2]):
            got = header(path).get("branch")
            ok = got == branch
            return {"repo": repo, "check": "report", "ok": ok,
                    "detail": f"reports/{path.name} (branch {branch})" if ok
                    else f"reports/{path.name} was captured on {got}, not {branch}{skip}"}
    return {"repo": repo, "check": "report", "ok": False,
            "detail": f"no specialist report with a ## Tests section (reports/{alias}_*.md){skip}"}
