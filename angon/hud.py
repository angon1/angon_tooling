"""Session HUD: the lines the statusLine command prints (ADR 0012).

Input is the statusLine stdin JSON (all fields optional: model.display_name, workspace.current_dir / cwd,
context_window.used_percentage, null early in a session) plus the project's tasks; output is up to a few lines (ANSI colours, none with NO_COLOR).
Labels, separators (` · `, ` - `) and the 5h reset time are dim; the content is coloured:
    0066 · title · next: step          id bold cyan, title and step plain; one per in-progress task (config hud.max_tasks,
                                       default 2), then "+N more"
    Opus · ctx 34%                     model bold green; context value green, yellow from 70, bold red from 85
    Opus · ctx 34% · 5h 72% ↻14:30 · 7d 31%   usage from angon.usage (only when Claude Code sent rate_limits): 5h value
                                       green, 7d value dim, both yellow from 70, bold red from the warn level (90)
    Opus · ctx 34% · $1.23             without usage windows (API key, pay-per-token): the session cost cost.total_cost_usd,
                                       dim; with config hud.cost_warn_usd yellow from 70 % of it, bold red at or over it
    contract drift: items → web drift  only when the contracts state file (angon.contracts.check, not stale) has drift
                                       or missing; label dim, each row bold red
    src feature/0066-x*                branch green (* yellow = uncommitted changes) of the task's repos, max 2;
    src main ≠ task branch feature/..  a wrong branch bold red, the expected one plain
    #43 - https://... - title - draft  open PRs of all configured repos from the cache angon.prs (never waits for gh), by
                                       config hud.pr_authors (default all), max hud.max_prs (default 3, 0 hides them), then "+N PRs";
                                       #N cyan, URL bright blue, status mergeable green / conflicts red / draft dim /
                                       retarget bold magenta (base gone: the parent of a stacked PR merged or closed)
    src#43 - title - draft             config hud.short_pr_links: the number is a link (OSC 8) in place of the URL, with the
                                       repo's alias when the project has several repos; not with NO_COLOR
    ... - title - conflicts · ✗ lint, build +1   config hud.show_failed_checks: failed checks (red, OSC 8 links), max 3;
                                       they replace mergeable / open
Each call also touches the session heartbeat (angon.sessions) that session status reads.
Nothing here raises for bad input: main() prints one short line and returns 0.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from angon import prs, sessions, usage
from angon.contracts import check
from angon.tasks import gate
from angon.tasks.current import in_progress
from angon.tasks.store import load_config

DEFAULT_COLUMNS = 100
DEFAULT_MAX_TASKS = 2
MAX_GIT_REPOS = 2
DEFAULT_MAX_PRS = 3
GIT_TIMEOUT = 1
YELLOW_AT, RED_AT = 70, 85
MAX_CHECKS, CHECK_NAME_MAX = 3, 20  # failed checks named in a PR line, characters of a name
LINK_END = "\033]8;;\a"
ANSI_RE = re.compile(r"\033\[[0-9;]*m|\033\]8;;[^\a]*\a")  # colours and OSC 8 hyperlinks: no visible width
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
SEP = " · "
RESET = "\033[0m"
PR_STATUS_COLOR = {"mergeable": "32", "conflicts": "31", "draft": "2", "retarget": "1;35"}


def paint(text, code, color=True):
    """`text` wrapped in the ANSI SGR `code` and a reset; unchanged without colour."""
    return f"\033[{code}m{text}{RESET}" if color else text


def dim(text, color=True):
    return paint(text, "2", color)


def level(pct, red_at, calm="32"):
    """SGR code of a percentage: `calm` below YELLOW_AT, yellow from it, bold red from `red_at`."""
    return "1;31" if pct >= red_at else "33" if pct >= YELLOW_AT else calm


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


def max_prs(project_dir):
    """Config `hud.max_prs`: an integer >= 0 (0: no PR section), default 3 (anything else is the default)."""
    value = (load_config(project_dir).get("hud") or {}).get("max_prs", DEFAULT_MAX_PRS)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else DEFAULT_MAX_PRS


def cost_warn_usd(project_dir):
    """Config `hud.cost_warn_usd`: a positive number, else None (no warn level)."""
    value = (load_config(project_dir).get("hud") or {}).get("cost_warn_usd")
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def task_line(meta, step, color=True):
    """`0066 · title · next: step` (no next step: `0066 · title`); the id bold cyan, separators and `next:` dim."""
    parts = [paint(meta.get("id", "?"), "1;36", color), meta.get("title") or meta.get("slug", "")]
    if step:
        parts.append(dim("next: ", color) + step)
    return dim(SEP, color).join(parts)


def context_text(pct, color=True):
    """`ctx 34%`, the value coloured by level; `ctx -` when the percentage is unknown (null or not a number)."""
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return dim("ctx ", color) + "-"
    return dim("ctx ", color) + paint(f"{round(pct)}%", level(pct, RED_AT), color)


def usage_text(state, warn_at, color=True):
    """`5h 72% ↻14:30 · 7d 31%` (local time of the 5h reset) from angon.usage.read; "" without windows. Values yellow from
    70, bold red from the window's level in `warn_at` ({window: percent}); below 70 the 5h value is green, the 7d value
    dim."""
    windows = (state or {}).get("rate_limits") or {}
    parts = []
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = windows.get(key)
        if not w:
            continue
        pct = w["used_percentage"]
        calm = "32" if key == "five_hour" else "2"
        text = dim(f"{label} ", color) + paint(f"{round(pct)}%", level(pct, warn_at[key], calm), color)
        if key == "five_hour":
            text += dim(f" ↻{time.strftime('%H:%M', time.localtime(w['resets_at']))}", color)
        parts.append(text)
    return dim(SEP, color).join(parts)


def cost_text(data, warn_usd, color=True):
    """`$1.23`, the session cost `cost.total_cost_usd` of the stdin dict; dim, with `warn_usd` yellow from 70 % of it
    and bold red at or over it. "" when the cost is not a number."""
    cost = (data.get("cost") if isinstance(data.get("cost"), dict) else {}).get("total_cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        return ""
    code = level(cost / warn_usd * 100, 100, calm="2") if warn_usd else "2"
    return paint(f"${cost:.2f}", code, color)


def model_ctx_line(data, color=True, usage_part=""):
    """`Opus · ctx 34%` from the stdin dict (model bold green), followed by the usage text when there is one."""
    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    name = model.get("display_name") or model.get("id")
    window = data.get("context_window") if isinstance(data.get("context_window"), dict) else {}
    ctx = context_text(window.get("used_percentage"), color)
    parts = ([paint(str(name), "1;32", color), ctx] if name else [ctx]) + ([usage_part] if usage_part else [])
    return dim(SEP, color).join(parts)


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
    """One line per checkout (max 2): the repos of the shown in-progress tasks, each read in the task's worktree slot
    (label `src#1`) or the configured repo path, with the branch the task expects, or the cwd repo when there is no
    task. `src feature/0066-x*`; a branch other than the task's:
    `src main* ≠ task branch feature/0066-x`. Label dim, branch green (bold red when wrong), `*` yellow."""
    cfg = load_config(project_dir)
    labels = repo_labels(project_dir)
    targets, seen = [], set()  # one per checkout: a task's slot (ADR 0029), else the repo (first task wins)
    for meta, _ in tasks:
        for repo in meta.get("repos") or []:
            path = gate.work_path(project_dir, cfg, meta, repo)
            if path in seen:
                continue
            seen.add(path)
            slot = (meta.get("worktree") or {}).get(gate.root_key(cfg, repo))
            label = labels.get(repo, repo) + (f"#{slot.rsplit('-', 1)[1]}" if slot else "")
            targets.append((label, path, meta.get("branch") or None))
    if not targets and cwd:
        targets = [(Path(cwd).name, Path(cwd), None)]
    out = []
    for label, path, expected in targets[:MAX_GIT_REPOS]:
        state = branch_state(path)
        if state is None:
            continue
        branch, dirty = state
        wrong = expected and expected != branch
        text = dim(f"{label} ", color) + paint(branch, "1;31" if wrong else "32", color)
        text += paint("*", "33", color) if dirty else ""
        if wrong:
            text += dim(" ≠ task branch ", color) + expected
        out.append(text)
    return out


def failed_checks(pr):
    """[(name, url)] of the cached `failed_checks`, without control characters (they come from GitHub) and with long
    names cut in the middle, so that `tests (windows-latest)` and `tests (ubuntu-latest)` stay different."""
    cached = pr.get("failed_checks")
    out = []
    for c in cached if isinstance(cached, list) else []:
        if not isinstance(c, dict) or not isinstance(c.get("name"), str):
            continue
        name = CONTROL_RE.sub("", c["name"])
        if len(name) > CHECK_NAME_MAX:
            name = name[:CHECK_NAME_MAX // 2] + "…" + name[-(CHECK_NAME_MAX // 2 - 1):]
        out.append((name, CONTROL_RE.sub("", c["url"]) if isinstance(c.get("url"), str) else ""))
    return out


def status_text(status, checks, count, color=True):
    """The end of a PR line: the status, or with failed checks `✗ lint, build +1` (the first `count` names, each a
    link), after the status unless that is `mergeable` or `open`."""
    text = paint(status, PR_STATUS_COLOR[status], color) if status in PR_STATUS_COLOR else status
    if not checks:
        return text
    names = [f"\033]8;;{url}\a{paint(name, '31')}{LINK_END}" if url and color else paint(name, "31", color)
             for name, url in checks[:count]]
    more = dim(f" +{len(checks) - count}", color) if len(checks) > count else ""
    before = "" if status in ("mergeable", "open") else text + dim(SEP, color)
    return before + paint("✗ ", "31", color) + dim(", ", color).join(names) + more


def pr_text(pr, columns, color=True, name=None):
    """`#43 - url - title - status`; the title is shortened (or left out) first so that the status stays visible.
    `#N` cyan, URL bright blue, ` - ` dim; status mergeable green, conflicts red, draft dim, retarget bold magenta,
    open plain. Failed checks (status_text): as many names as fit without the title, 1 to MAX_CHECKS.
    With `name` (config `hud.short_pr_links`) the line starts with it as a link in place of number and URL; not
    without colours, where a link cannot be printed."""
    url, status, dash = str(pr["url"]), str(pr["status"]), dim(" - ", color)
    if name and color:
        plain, head = name, f"\033]8;;{CONTROL_RE.sub('', url)}\a{paint(name, '36')}{LINK_END}"
    else:
        plain, head = f"#{pr['number']} - {url}", paint(f"#{pr['number']}", "36", color) + dash + paint(url, "94", color)
    checks, count = failed_checks(pr), MAX_CHECKS
    while count > 1 and len(f"{plain} - {status_text(status, checks, count, False)}") > columns:
        count -= 1
    room = columns - len(f"{plain} - {status_text(status, checks, count, False)} - ")
    tail = dash + status_text(status, checks, count, color)
    title = pr.get("title") or ""
    if room < 1 or not title:
        return head + tail
    return head + dash + (title if len(title) <= room else title[:max(room - 1, 0)] + "…") + tail


def valid_pr(pr):
    return isinstance(pr, dict) and all(isinstance(pr.get(k), (str, int)) for k in ("number", "url", "status"))


def pr_lines(project_dir, tasks, columns, color=True):
    """PR rows for all cached (configured) repos: PRs on a shown task's branch first, max `hud.max_prs`, then `+N PRs`.
    Reads the cache and starts a detached refresh when it is stale; empty without data or with limit 0."""
    prs.ensure_fresh(project_dir)  # also with limit 0: session status reads the cache (retarget reminder)
    limit = max_prs(project_dir)
    if limit == 0:
        return []
    cached = prs.read(project_dir)
    branches = {meta.get("branch") for meta, _ in tasks if meta.get("branch")}
    rows = [(repo, pr) for repo, repo_prs in cached.items() if isinstance(repo_prs, list) for pr in repo_prs if valid_pr(pr)]
    rows.sort(key=lambda row: row[1].get("branch") not in branches)  # stable: task-branch PRs first
    short = (load_config(project_dir).get("hud") or {}).get("short_pr_links") is True
    labels = repo_labels(project_dir)
    names = [f"{labels.get(repo, repo) if len(labels) > 1 else ''}#{pr['number']}" if short else None for repo, pr in rows]
    out = [pr_text(pr, columns, color, name) for (_, pr), name in zip(rows[:limit], names)]
    if len(rows) > limit:
        out.append(f"+{len(rows) - limit} PRs")
    return out


def fit(line, columns):
    """The line cut to `columns` visible characters (ellipsis at the end); ANSI colours and OSC 8 links do not
    count. A cut inside a coloured span or a link closes it; links after the cut are dropped."""
    if len(ANSI_RE.sub("", line)) <= columns:
        return line
    left, out, is_open, in_link = max(columns - 1, 1), [], False, False
    for tok in re.split(f"({ANSI_RE.pattern})", line):
        if tok.startswith("\033]8;;"):
            if left > 0 or in_link:
                out.append(tok)
                in_link = tok != LINK_END
        elif ANSI_RE.fullmatch(tok):
            out.append(tok)
            is_open = tok != RESET
        elif left > 0:
            out.append(tok[:left])
            left -= len(tok[:left])
    return "".join(out) + "…" + (RESET if is_open else "") + (LINK_END if in_link else "")


def contract_line(project_dir, cfg, color=True):
    """`contract drift: items → web drift, ...` from the contracts state file (ADR 0013 section 5): drift and
    missing only (pending is a planned change, no alarm); None without `contracts` in the config, without
    problems, or when the file is absent or stale. Reads the file, never runs the check."""
    if not cfg.get("contracts"):
        return None
    rows = [(cid, repo, st) for cid, repo, st in check.problems(check.read_state(project_dir, cfg) or {})
            if st in check.FAILING]
    if not rows:
        return None
    labels = repo_labels(project_dir)
    return dim("contract drift: ", color) + dim(", ", color).join(
        paint(f"{cid} → {labels.get(repo, repo)} {st}", "1;31", color) for cid, repo, st in rows)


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
    sessions.touch(project_dir, data.get("session_id"))  # heartbeat for the concurrent-session warning (task #0109)
    state = usage.read(project_dir)
    cfg = load_config(project_dir)
    warn_at = {"five_hour": usage.WARN_AT, "seven_day": usage.WARN_AT_WEEKLY}
    usage_part = usage_text(state, warn_at, color) or cost_text(data, cost_warn_usd(project_dir), color)
    lines.append(model_ctx_line(data, color, usage_part))
    drift = contract_line(project_dir, cfg, color)
    if drift:
        lines.append(drift)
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


def statusline(project_dir):
    """Entry of statusline.py: CLAUDE_PROJECT_DIR or `project_dir`, the statusLine JSON on stdin; never fails."""
    try:
        return main(sys.stdin.read(), Path(os.environ.get("CLAUDE_PROJECT_DIR") or project_dir), os.environ)
    except Exception as e:
        print(f"angon hud: {type(e).__name__}")
        return 0
