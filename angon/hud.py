"""Session HUD: the lines the statusLine command prints (ADR 0012).

Input is the statusLine stdin JSON (all fields optional: model.display_name, workspace.current_dir / cwd,
context_window.used_percentage, null early in a session) plus the project's tasks; output is up to a few lines (ANSI colours, none with NO_COLOR):
    0066 · title · next: step          id bold cyan, next dim; one per in-progress task (config hud.max_tasks, default 2), then "+N more"
    Opus · ctx 34%                     context yellow from 70, red from 85 (no colour with NO_COLOR)
    Opus · ctx 34% · 5h 72% ↻14:30 · 7d 31%   usage from angon.usage (only when Claude Code sent rate_limits): yellow
                                       from 70, red from hud.usage_warn_at (default 90)
    src feature/0066-x*                branch green (* yellow = uncommitted changes) of the task's repos, max 2; a wrong branch red
    #43 - https://... - title - draft  open PRs of all configured repos from the cache angon.prs (never waits for gh), max 3, then "+N PRs"
Nothing here raises for bad input: main() prints one short line and returns 0.
"""
import json
import re
import subprocess
import time
from pathlib import Path

from angon import prs, usage
from angon.tasks.current import in_progress
from angon.tasks.store import load_config

DEFAULT_COLUMNS = 100
DEFAULT_MAX_TASKS = 2
MAX_GIT_REPOS = 2
MAX_PR_LINES = 3
GIT_TIMEOUT = 1
YELLOW_AT, RED_AT = 70, 85
ANSI_RE = re.compile(r"\033\[[0-9;]*m")
SEP = " · "
RESET = "\033[0m"
PR_STATUS_COLOR = {"mergeable": "32", "conflicts": "31", "draft": "2"}


def paint(text, code, color=True):
    """`text` wrapped in the ANSI SGR `code` and a reset; unchanged without colour."""
    return f"\033[{code}m{text}{RESET}" if color else text


def parse_input(text):
    """The statusLine stdin as a dict; {} for empty, invalid or non-object input."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def max_tasks(project_dir):
    """Config `hud.max_tasks`: a positive integer, default 2 (anything else is the default)."""
    value = (load_config(project_dir).get("hud") or {}).get("max_tasks", DEFAULT_MAX_TASKS)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else DEFAULT_MAX_TASKS


def task_line(meta, step, color=True):
    """`0066 · title · next: step` (no next step: `0066 · title`); the id bold cyan, the next part dim."""
    parts = [paint(meta.get("id", "?"), "1;36", color), meta.get("title") or meta.get("slug", "")]
    if step:
        parts.append(paint(f"next: {step}", "2", color))
    return SEP.join(parts)


def context_text(pct, color=True):
    """`ctx 34%`, coloured by level; `ctx -` when the percentage is unknown (null or not a number)."""
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return "ctx -"
    text = f"ctx {round(pct)}%"
    if not color or pct < YELLOW_AT:
        return text
    return f"\033[{'31' if pct >= RED_AT else '33'}m{text}\033[0m"


def usage_text(state, warn_at, color=True):
    """`5h 72% ↻14:30 · 7d 31%` (local time of the 5h reset) from angon.usage.read; "" without windows. Yellow from 70,
    red from `warn_at`."""
    windows = (state or {}).get("rate_limits") or {}
    parts = []
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = windows.get(key)
        if not w:
            continue
        pct = w["used_percentage"]
        text = f"{label} {round(pct)}%"
        if key == "five_hour":
            text += f" ↻{time.strftime('%H:%M', time.localtime(w['resets_at']))}"
        if color and pct >= YELLOW_AT:
            text = f"\033[{'31' if pct >= warn_at else '33'}m{text}\033[0m"
        parts.append(text)
    return SEP.join(parts)


def model_ctx_line(data, color=True, usage_part=""):
    """`Opus · ctx 34%` from the stdin dict, followed by the usage text when there is one."""
    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    name = model.get("display_name") or model.get("id")
    window = data.get("context_window") if isinstance(data.get("context_window"), dict) else {}
    ctx = context_text(window.get("used_percentage"), color)
    return SEP.join(([str(name), ctx] if name else [ctx]) + ([usage_part] if usage_part else []))


def branch_state(repo_dir):
    """(branch, dirty) of a repo from one `git status` call (1 s timeout, no optional locks); None when it is not
    a repo or git is slow or missing. Tracked files only (-uno): untracked files do not make it dirty."""
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", str(repo_dir), "status", "--porcelain=v1", "-b", "-uno"],
                             capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = out.stdout.splitlines()
    if out.returncode != 0 or not lines or not lines[0].startswith("## "):
        return None
    head = lines[0][3:]
    for prefix in ("No commits yet on ", "Initial commit on "):
        if head.startswith(prefix):
            head = head[len(prefix):]
    branch = head.split("...")[0].split(" [")[0] if not head.startswith("HEAD (no branch)") else "(detached)"
    return branch, len(lines) > 1


def repo_labels(project_dir):
    """{repo name: alias} from the config."""
    return {r["name"]: r.get("alias") or r["name"] for r in load_config(project_dir).get("repos", []) if "name" in r}


def git_lines(project_dir, tasks, cwd, color=True):
    """One line per repo (max 2): the repos of the shown in-progress tasks with the branch the task expects, or the
    cwd repo when there is no task. `src feature/0066-x*`; a branch other than the task's: `src main* ≠ feature/0066-x`.
    Branch green, `*` yellow, the `≠` part red."""
    wanted = {}  # repo name -> expected branch (first task wins)
    for meta, _ in tasks:
        for repo in meta.get("repos") or []:
            wanted.setdefault(repo, meta.get("branch") or None)
    labels = repo_labels(project_dir)
    targets = [(labels.get(repo, repo), project_dir / repo, expected) for repo, expected in wanted.items()]
    if not targets and cwd:
        targets = [(Path(cwd).name, Path(cwd), None)]
    out = []
    for label, path, expected in targets[:MAX_GIT_REPOS]:
        state = branch_state(path)
        if state is None:
            continue
        branch, dirty = state
        text = f"{label} {paint(branch, '32', color)}{paint('*', '33', color) if dirty else ''}"
        if expected and expected != branch:
            text += " " + paint(f"≠ {expected}", "31", color)
        out.append(text)
    return out


def pr_text(pr, columns, color=True):
    """`#43 - url - title - status`; the title is shortened (or left out) first so that the status stays visible.
    `#N` cyan; status mergeable green, conflicts red, draft dim, open plain."""
    number, rest, status = f"#{pr['number']}", f" - {pr['url']}", str(pr["status"])
    room = columns - len(number + rest) - len(f" - {status}") - len(" - ")
    head = paint(number, "36", color) + rest
    tail = " - " + (paint(status, PR_STATUS_COLOR[status], color) if status in PR_STATUS_COLOR else status)
    title = pr.get("title") or ""
    if room < 1 or not title:
        return head + tail
    return f"{head} - {title if len(title) <= room else title[:max(room - 1, 0)] + '…'}{tail}"


def valid_pr(pr):
    return isinstance(pr, dict) and all(isinstance(pr.get(k), (str, int)) for k in ("number", "url", "status"))


def pr_lines(project_dir, tasks, columns, color=True):
    """PR rows for all cached (configured) repos: PRs on a shown task's branch first, max 3, then `+N PRs`. Reads the
    cache and starts a detached refresh when it is stale; empty without data."""
    prs.ensure_fresh(project_dir)
    cached = prs.read(project_dir)
    branches = {meta.get("branch") for meta, _ in tasks if meta.get("branch")}
    rows = [pr for repo_prs in cached.values() if isinstance(repo_prs, list) for pr in repo_prs if valid_pr(pr)]
    rows.sort(key=lambda pr: pr.get("branch") not in branches)  # stable: task-branch PRs first
    out = [pr_text(pr, columns, color) for pr in rows[:MAX_PR_LINES]]
    if len(rows) > MAX_PR_LINES:
        out.append(f"+{len(rows) - MAX_PR_LINES} PRs")
    return out


def fit(line, columns):
    """The line cut to `columns` visible characters (ellipsis at the end); ANSI colours do not count. A cut inside a
    coloured span gets a reset after the ellipsis."""
    if len(ANSI_RE.sub("", line)) <= columns:
        return line
    left, out, is_open = max(columns - 1, 1), [], False
    for tok in re.split(f"({ANSI_RE.pattern})", line):
        if ANSI_RE.fullmatch(tok):
            out.append(tok)
            is_open = tok != RESET
        elif left > 0:
            out.append(tok[:left])
            left -= len(tok[:left])
    return "".join(out) + "…" + (RESET if is_open else "")


def render(data, project_dir, columns=DEFAULT_COLUMNS, color=True):
    """The HUD lines for one statusLine call."""
    project_dir = Path(project_dir)
    limit = max_tasks(project_dir)
    tasks = in_progress(project_dir / "tasks")
    shown = tasks[:limit]
    lines = [task_line(meta, step, color) for meta, step in shown]
    if len(tasks) > limit:
        lines.append(f"+{len(tasks) - limit} more")
    usage.update(project_dir, data)
    state = usage.read(project_dir)
    warn_at = usage.warn_at(load_config(project_dir), False)
    lines.append(model_ctx_line(data, color, usage_text(state, warn_at, color)))
    workspace = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    cwd = workspace.get("current_dir") or data.get("cwd")
    lines += git_lines(project_dir, shown, cwd if isinstance(cwd, str) else None, color)
    lines += pr_lines(project_dir, shown, columns, color)
    return [fit(line, columns) for line in lines]


def main(stdin_text, project_dir, env):
    """Entry of statusline.py: print the HUD, never fail (any error becomes one short line). Returns the exit code 0."""
    try:
        columns = int(env.get("COLUMNS", ""))
        columns = columns if columns > 0 else DEFAULT_COLUMNS
    except ValueError:
        columns = DEFAULT_COLUMNS
    try:
        lines = render(parse_input(stdin_text), project_dir, columns, color="NO_COLOR" not in env)
    except Exception as e:  # a status line must never break the session
        lines = [fit(f"angon hud: {type(e).__name__}", columns)]
    print("\n".join(lines))
    return 0
