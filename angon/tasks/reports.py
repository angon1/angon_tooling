"""Subagent report capture (ADR 0018): the SubagentStop hook writes a subagent's final text into the task dir; close
reads it back (gate `report` row).

File: tasks/NNNN_slug/reports/<prefix>_<n>.md, prefix = the repo alias for `angon-<alias>-specialist`, else the
agent_type; n counts up from 1 and a file is never overwritten, except a blocked one by its re-stop. Content: a header
written here (agent, repo, branch, head, dirty, captured, source; `format: off (...)` on a blocked report), a `---`
line, then the agent's text verbatim. A specialist's handback report off the format (REPORT_HEADINGS) on an
implementation stop is written, then blocked once (ADR 0020, task #0114). The task: the one the agent's brief names,
else for a specialist by repo and branch (task #0194).
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from angon.contracts.check import base_branch
from angon.manifest import enabled_components
from angon.tasks.store import PLANNING_TYPES, dir_id, read_meta, repo_names, task_dirs, trunk_repos

# helper and locator agents never write a report worth keeping; `fork` inherits the coordinator's context
SKIP_TYPES = ("Explore", "angon-code-searcher", "angon-log-reader", "claude-code-guide", "statusline-setup", "fork")
SPECIALIST_RE = re.compile(r"^angon-(.+)-specialist$")
# the specialist report format (ADR 0018), in order; Feature impact only where the template renders it (ADR 0020)
REPORT_HEADINGS = ("Changed", "Tests", "Contract impact", "Decision impact", "Feature impact", "Open issues")
OPTIONAL_HEADINGS = ("Feature impact",)
SEPARATOR = "\n---\n"
HANDBACK_TOOL = "SubagentHandback"


def heading_re(name: str) -> re.Pattern:
    """A Markdown report heading `## Name` (bold or `###` do not count)."""
    return re.compile(rf"^##[ \t]+{re.escape(name)}\b", re.M)


TESTS_RE = heading_re("Tests")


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


def brief_text(event: dict) -> str:
    """The agent's brief: the text of the first user message in agent_transcript_path, "" without one. A resumed
    agent's transcript may start with a notification instead (then no task dir is named)."""
    try:
        with open(event.get("agent_transcript_path") or "") as f:
            for line in f:
                try:
                    e = json.loads(line)
                    if e.get("type") != "user":
                        continue
                    content = (e.get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                if isinstance(content, str):
                    return content
                return "\n".join(c.get("text", "") for c in content or []
                                 if isinstance(c, dict) and c.get("type") == "text")
    except OSError:
        pass
    return ""


def in_progress(tasks_root: Path) -> list:
    """[(task dir, meta)] of the work tasks in progress, lowest id first."""
    out = []
    for d in task_dirs(tasks_root) if tasks_root.is_dir() else []:
        meta = read_meta(d)
        if meta and meta.get("status") == "in_progress" and meta.get("type") not in PLANNING_TYPES:
            out.append((d, meta))
    return out  # task_dirs is in id order


def target(tasks_root: Path, cfg: dict, agent_type: str, brief: str = ""):
    """Where a report of agent_type goes: (task dir, file prefix, repo name or None). Any agent (not in SKIP_TYPES)
    whose brief names exactly one in-progress work task dir (`tasks/<dir>`) goes there; other agents go nowhere. A
    specialist (repo by alias) otherwise goes to the in-progress work task with that repo, among several the one whose
    own checkout (its worktree slot, else the repo, ADR 0029) is on its branch. No target: a str naming why (a specialist: shown as a warning) or None (silent)."""
    if not agent_type or agent_type in SKIP_TYPES:
        return None
    tasks = in_progress(tasks_root)
    named = [d for d, _ in tasks if re.search(rf"tasks/{re.escape(d.name)}(?![\w-])", brief)]
    m = SPECIALIST_RE.match(agent_type)
    if not m:
        return (named[0], re.sub(r"[^\w.-]", "_", agent_type), None) if len(named) == 1 else None
    repo = repo_names(cfg).get(m.group(1))
    if not repo:
        return f"no repo with alias {m.group(1)}"
    entry = next(r for r in cfg.get("repos", []) if r["name"] == repo)
    alias = entry.get("alias") or repo
    if len(named) == 1:
        return named[0], alias, repo
    hits = [d for d, meta in tasks if repo in (meta.get("repos") or [])]
    if not hits:
        return f"no work task in progress with repo {repo}"
    if len(hits) == 1:
        return hits[0], alias, repo
    from angon.tasks.gate import work_root  # gate imports this module
    mine = [d for d, meta in tasks if d in hits and meta.get("branch") ==
            _git(work_root(tasks_root.parent, cfg, meta, repo), "rev-parse", "--abbrev-ref", "HEAD")]
    if len(mine) == 1:
        return mine[0], alias, repo
    return (f"{len(hits)} work tasks in progress with repo {repo} ({', '.join(dir_id(d) for d in hits)}), "
            f"{len(mine) or 'none'} on their branch: name the task dir (tasks/<dir>) in the brief")


def _git(path: Path, *args) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def numbered(folder: Path, prefix: str) -> list[tuple[int, Path]]:
    """[(n, path)] of reports/<prefix>_<n>.md, newest (highest n) first."""
    return sorted(((int(m.group(1)), p) for p in folder.glob(f"{prefix}_*.md")
                   if (m := re.fullmatch(rf"{re.escape(prefix)}_(\d+)\.md", p.name))), reverse=True)


def next_path(folder: Path, prefix: str) -> Path:
    """reports/<prefix>_<n>.md with n = 1 + the highest existing n of that prefix."""
    found = numbered(folder, prefix)
    return folder / f"{prefix}_{found[0][0] + 1 if found else 1}.md"


# --- format gate (ADR 0020) ---------------------------------------------------------------------------------------

def required_headings(cfg: dict, repo: str, enabled: list) -> tuple[str, ...]:
    """The report headings the repo's specialist must use, in order: Feature impact only where the specialist
    template renders it (the docs component on and no specs of the repo's own, scripts/angon.py `repo_feature_line`)."""
    entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {})
    feature = "docs" in enabled and entry.get("spec") in (None, "none")
    return tuple(h for h in REPORT_HEADINGS if feature or h not in OPTIONAL_HEADINGS)


def format_problems(text: str, required: tuple[str, ...]) -> list[str]:
    """What keeps `text` off the report format: `missing ## X` and `out of order: ## Y, ...`; [] when every
    required heading is there in order. Other headings are allowed anywhere."""
    pos = {h: m.start() for h in required if (m := heading_re(h).search(text))}
    problems = [f"missing ## {h}" for h in required if h not in pos]
    late, high = [], -1
    for h in (h for h in required if h in pos):
        if pos[h] < high:
            late.append(f"## {h}")
        high = max(high, pos[h])
    return problems + ([f"out of order: {', '.join(late)}"] if late else [])


def block_reason(problems: list[str], required: tuple[str, ...]) -> str:
    """The SubagentStop block reason shown to the specialist: what is off and how to fix it."""
    return (f"[angon report] Your report is not in the required format: {'; '.join(problems)}. Send the report again "
            f"as your final message with these headings, in this order: {', '.join(f'## {h}' for h in required)}.")


def code_changed(repo_dir: Path, head: str | None, dirty: str, prev_head: str | None, base: str | None) -> bool:
    """An implementation stop: the repo is dirty, or HEAD moved since the previous report of this specialist (none
    yet: HEAD differs from the base branch `base`; None for a trunk repo). Unknown git state: False (fail-open)."""
    if dirty == "yes":
        return True
    if not head:
        return False
    if prev_head:
        return head != prev_head
    base_sha = base and _git(repo_dir, "rev-parse", "--verify", "-q", f"{base}^{{commit}}")
    return bool(base_sha) and head != base_sha


def capture(project_dir: Path, event: dict) -> tuple[Path | None, str | None, str | None]:
    """Write the report of a SubagentStop event. Returns (written path or None, warning or None, block reason or
    None). A stop without a handback is written only while this agent has no report yet, and is never gated. A
    specialist's implementation stop (code_changed) with a handback report off the format is written with a
    `format: off (...)` header line, then blocked once (the reason goes back to the agent; a block that does not
    resume it still leaves the report on disk). The re-stop (`stop_hook_active`) of the same agent overwrites that
    file: as-is with a warning when still off (ADR 0020, task #0114)."""
    agent_type = event.get("agent_type") or ""
    cfg = json.loads((project_dir / ".claude/angon.config.json").read_text()) \
        if (project_dir / ".claude/angon.config.json").exists() else {}
    where = target(project_dir / "tasks", cfg, agent_type, brief_text(event))
    if not isinstance(where, tuple):
        return None, where and f"{agent_type}: {where}; report not saved", None
    task_dir, prefix, repo = where
    found = report_text(event)
    if not found:
        return None, (f"{agent_type}: no final text (no {HANDBACK_TOOL} message, no last message); report not saved"
                      if repo else None), None
    text, source = found
    folder = task_dir / "reports"
    fields = [("agent", f"{agent_type} (agent_id {event.get('agent_id') or '?'})")]
    problems, block, blocked = [], None, None
    prev = numbered(folder, prefix)
    if source != "handback" and any(header(p).get("agent") == fields[0][1] for _, p in prev):
        return None, None, None  # a mid-work stop (e.g. waiting on a background run) after this agent's report
    if event.get("stop_hook_active") and prev and header(prev[0][1]).get("format", "").startswith("off") \
            and header(prev[0][1]).get("agent") == fields[0][1]:
        blocked, prev = prev[0][1], prev[1:]  # the re-stop replaces its blocked report
    if repo:
        from angon.tasks.gate import work_path  # gate imports this module
        path = work_path(project_dir, cfg, read_meta(task_dir) or {}, repo)  # the task's slot (ADR 0029)
        head = _git(path, "rev-parse", "HEAD")
        dirty = "?" if (st := _git(path, "status", "--porcelain")) is None else "yes" if st else "no"
        fields += [("repo", repo), ("branch", _git(path, "rev-parse", "--abbrev-ref", "HEAD") or "?"),
                   ("head", head or "?"), ("dirty", dirty)]
        base = None if repo in trunk_repos(cfg) else base_branch(cfg, repo)
        if source == "handback" and code_changed(path, head, dirty, prev and header(prev[0][1]).get("head"), base):
            required = required_headings(cfg, repo, enabled_components(project_dir))
            problems = format_problems(text, required)
            if problems and not event.get("stop_hook_active"):
                block = block_reason(problems, required)
    fields += [("captured", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")), ("source", source)]
    if block:
        fields.append(("format", f"off ({'; '.join(problems)})"))
    folder.mkdir(exist_ok=True)
    while True:
        path = blocked or next_path(folder, prefix)
        try:
            with open(path, "w" if blocked else "x") as f:
                f.write(f"# Report {path.stem} — task {dir_id(task_dir)}\n"
                        + "".join(f"- {k}: {v}\n" for k, v in fields) + SEPARATOR.lstrip("\n") + text)
            return path, (f"{agent_type}: report format still off ({'; '.join(problems)}); saved as-is to "
                          f"reports/{path.name}" if problems and not block else None), block
        except FileExistsError:
            continue


def header(path: Path) -> dict:
    """{field: value} of a report file's header (the `- key: value` lines before the `---` line)."""
    head = path.read_text().split(SEPARATOR, 1)[0]
    return dict(m.groups() for m in re.finditer(r"^- (\w+): (.*)$", head, re.M))


def close_row(task_dir: Path, alias: str, repo: str, branch: str) -> dict:
    """Gate row `report` of one repo: the newest reports/<alias>_<n>.md whose body has a `## Tests` section must have
    been captured on `branch` (the header's branch; its head is information only)."""
    found = numbered(task_dir / "reports", alias)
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


def hook():
    """SubagentStop hook entry (report_capture.py): capture the report, print the block or warning JSON; never fails."""
    try:
        event = json.load(sys.stdin)
        project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())
        _, warning, block = capture(project_dir, event)
        if block:
            print(json.dumps({"decision": "block", "reason": block}))
        elif warning:
            print(json.dumps({"systemMessage": f"[angon report] {warning}"}))
    except Exception:
        pass
