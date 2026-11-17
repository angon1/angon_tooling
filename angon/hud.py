"""Session HUD: the lines the statusLine command prints (ADR 0012).

Input is the statusLine stdin JSON (all fields optional: model.display_name, workspace.current_dir / cwd,
context_window.used_percentage, null early in a session) plus the project's tasks; output is up to a few plain lines:
    0066 · title · next: step          one per in-progress task (config hud.max_tasks, default 2), then "+N more"
    Opus · ctx 34%                     context yellow from 70, red from 85 (no colour with NO_COLOR)
    src feature/0066-x*                branch (* = uncommitted changes) of the task's repos, max 2; a wrong branch is marked
Nothing here raises for bad input: main() prints one short line and returns 0.
"""
import json
import re
import subprocess
from pathlib import Path

from angon.tasks.current import in_progress
from angon.tasks.store import load_config

DEFAULT_COLUMNS = 100
DEFAULT_MAX_TASKS = 2
MAX_GIT_REPOS = 2
GIT_TIMEOUT = 1
YELLOW_AT, RED_AT = 70, 85
ANSI_RE = re.compile(r"\033\[[0-9;]*m")
SEP = " · "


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


def task_line(meta, step):
    """`0066 · title · next: step` (no next step: `0066 · title`)."""
    parts = [meta.get("id", "?"), meta.get("title") or meta.get("slug", "")]
    if step:
        parts.append(f"next: {step}")
    return SEP.join(parts)


def context_text(pct, color=True):
    """`ctx 34%`, coloured by level; `ctx -` when the percentage is unknown (null or not a number)."""
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return "ctx -"
    text = f"ctx {round(pct)}%"
    if not color or pct < YELLOW_AT:
        return text
    return f"\033[{'31' if pct >= RED_AT else '33'}m{text}\033[0m"


def model_ctx_line(data, color=True):
    """`Opus · ctx 34%` from the stdin dict."""
    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    name = model.get("display_name") or model.get("id")
    window = data.get("context_window") if isinstance(data.get("context_window"), dict) else {}
    ctx = context_text(window.get("used_percentage"), color)
    return SEP.join([str(name), ctx] if name else [ctx])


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


def git_lines(project_dir, tasks, cwd):
    """One line per repo (max 2): the repos of the shown in-progress tasks with the branch the task expects, or the
    cwd repo when there is no task. `src feature/0066-x*`; a branch other than the task's: `src main* ≠ feature/0066-x`."""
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
        text = f"{label} {branch}{'*' if dirty else ''}"
        if expected and expected != branch:
            text += f" ≠ {expected}"
        out.append(text)
    return out


def fit(line, columns):
    """The line cut to `columns` visible characters (ellipsis at the end); ANSI colours do not count."""
    plain = ANSI_RE.sub("", line)
    if len(plain) <= columns:
        return line
    return plain[:max(columns - 1, 1)] + "…"


def render(data, project_dir, columns=DEFAULT_COLUMNS, color=True):
    """The HUD lines for one statusLine call."""
    project_dir = Path(project_dir)
    limit = max_tasks(project_dir)
    tasks = in_progress(project_dir / "tasks")
    shown = tasks[:limit]
    lines = [task_line(meta, step) for meta, step in shown]
    if len(tasks) > limit:
        lines.append(f"+{len(tasks) - limit} more")
    lines.append(model_ctx_line(data, color))
    workspace = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    cwd = workspace.get("current_dir") or data.get("cwd")
    lines += git_lines(project_dir, shown, cwd if isinstance(cwd, str) else None)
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
