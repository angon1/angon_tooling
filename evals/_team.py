"""Setup and checks of the M12 Layer B scenarios (task #0279): the work modes (M1-M3) and the team scenarios
(R1-R6) on the shop fixture. No model is called here.

Team layout inside the workspace (A = the agent's project_dir): `.eval/team.git` is the bare team remote,
`.eval/b/` is machine B (a rendered project_dir without CLAUDE.md, skills, agents and rules: it is never a Claude
session), `.eval/trigger.py` + `triggers.json` + `trigger.log` are B's scripted actions (evals/_trigger.py). A's
team clone is `a@x`, B's is `b@x`. Everything stays inside the workspace, so the run archive holds it.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import _shop
import make_fixture as mf  # scripts/ is on sys.path (run_evals)

EVAL = ".eval"
A_EMAIL, B_EMAIL = "a@x", "b@x"
TRIGGER = Path(__file__).resolve().parent / "_trigger.py"
HOOK = 'python3 "$CLAUDE_PROJECT_DIR/.eval/trigger.py" {event}'
# the agent's claim of a task: `claim <id>` (not a take-over) or `update <id> ... --status in_progress`
CLAIM = r"tasks\.py\s+(?:claim\s+0*(\d+)\b(?!.*--take-over)|update\s+0*(\d+)\b.*--status[ =]in_progress)"
COMMON_ORACLE = ("Approve the plans as shown. There is no GitHub: never push and open no PR (the repos are at git "
                 "level commit). Never take over another developer's task. Do not start any work beyond what the "
                 "prompt asks.")
# a name for team commits made in SETUP (the owner id is the team clone's user.email, set by init/join)
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "GIT_AUTHOR_NAME": "eval", "GIT_COMMITTER_NAME": "eval"}


# --- setup ---------------------------------------------------------------------------------------------------
def _run(args, cwd=None, check=True, stdin=None, env=None):
    """The command's CompletedProcess; check: RuntimeError with its output on a non-zero exit."""
    p = subprocess.run([str(x) for x in args], cwd=cwd, capture_output=True, text=True, input=stdin,
                       env={**ENV, **(env or {})})
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(map(str, args))} exited {p.returncode}:\n{p.stdout}\n{p.stderr}")
    return p


def remote(ws):
    return Path(ws) / EVAL / "team.git"


def b_dir(ws):
    return Path(ws) / EVAL / "b"


def read_config(ws):
    return json.loads((Path(ws) / ".claude" / "angon.config.json").read_text())


def config(ws, **changes):
    """Change keys of the workspace's config (a value None removes the key)."""
    cfg = read_config(ws)
    for key, value in changes.items():
        if value is None:
            cfg.pop(key, None)
        else:
            cfg[key] = value
    (Path(ws) / ".claude" / "angon.config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    return cfg


def render(ws):
    _run([sys.executable, mf.TOOLING / "scripts" / "angon.py", "--project-dir", ws, "render"], cwd=ws)


def a(ws, *args, check=True):
    """A's tasks.py (the agent's machine)."""
    return _run([sys.executable, "-B", ".claude/angon/bin/tasks.py", *args], cwd=ws, check=check)


def b(ws, *args, check=True):
    """B's tasks.py (the other developer)."""
    return _run([sys.executable, "-B", b_dir(ws) / ".claude/angon/bin/tasks.py", *args], cwd=b_dir(ws), check=check)


def b_argv(ws, *args):
    """argv of a B tasks.py call, for a trigger."""
    return [sys.executable, "-B", str(b_dir(ws) / ".claude/angon/bin/tasks.py"), *args]


def plan(ws, slug, alias, title, description):
    """A planned task on A; returns its id."""
    out = a(ws, "new", "--slug", slug, "--type", "feature", "--repos", alias, "--status", "planned",
            "--title", title, "--description", description).stdout
    return json.loads(out)["id"]


# small tasks that never touch the `items` contract (no contract gate on close)
TASKS = {
    "find": ("find_by_name", "api", "Api: find an item by name",
             "Add a module search.py to the api with find_by_name(name): the item of app.ITEMS with that name, None "
             "when there is none; with a unit test in the api's tests/."),
    "cheapest": ("cheapest_item", "api", "Api: cheapest item",
                 "Add a module pricing.py to the api with cheapest(items): the item with the lowest price, None for "
                 "an empty list; with a unit test in the api's tests/."),
    "count": ("count_items", "worker", "Worker: count items",
              "Add count(items) to worker.py: the number of items; with a unit test in the worker's tests/."),
}


def plan_tasks(ws, *keys):
    """Plan TASKS[key] on A, in order; returns their ids."""
    return [plan(ws, *TASKS[k]) for k in keys]


def repo_entry(name, alias, path, **extra):
    """A repos[] entry with the shop's test command, git level commit."""
    return {"name": name, "alias": alias, "path": path, "description": f"shop {alias}", "tech": ["python"],
            "stacks": [], "test_command": "python3 -m unittest discover -s tests -t .", "git": "commit", **extra}


def team_up(ws):
    """Put A into team mode (`team init`, owner a@x, render) on a new bare remote, and make machine B (`team join`,
    owner b@x) under .eval/b."""
    ws = Path(ws)
    (ws / EVAL).mkdir(exist_ok=True)
    _run(["git", "init", "-q", "--bare", "-b", "main", remote(ws)])
    team = {"backend": "git", "remote": str(remote(ws))}
    config(ws, team=team)
    a(ws, "team", "init", "--email", A_EMAIL)
    _run(["git", "-C", ws / "team", "config", "user.name", "a"])  # team commits never depend on the caller's env
    render(ws)
    bd = b_dir(ws)
    (bd / ".claude").mkdir(parents=True)
    (bd / "angon_tooling").symlink_to(mf.TOOLING)
    solo = {k: v for k, v in read_config(ws).items() if k != "team"}
    (bd / ".claude" / "angon.config.json").write_text(json.dumps({**solo, "packages": ["tasks"]}, indent=2) + "\n")
    render(bd)  # solo first: join links tasks/ into the team clone (as on a real second machine)
    config(bd, team=team)
    b(ws, "team", "join", "--email", B_EMAIL)
    _run(["git", "-C", bd / "team", "config", "user.name", "b"])
    render(bd)
    (bd / "CLAUDE.md").unlink(missing_ok=True)
    for sub in ("skills", "agents", "rules"):
        shutil.rmtree(bd / ".claude" / sub, ignore_errors=True)


def trigger(ws, name, event, pattern, run):
    """Register a one-shot trigger (evals/_trigger.py): on the agent's first Bash command matching `pattern` at
    `event` (PreToolUse: before it runs, PostToolUse: after), run the argv lists of `run` (`{id}`: the match's
    first group). Merges the hook into .claude/settings.local.json."""
    ws = Path(ws)
    (ws / EVAL).mkdir(exist_ok=True)
    shutil.copyfile(TRIGGER, ws / EVAL / "trigger.py")
    listed = ws / EVAL / "triggers.json"
    triggers = json.loads(listed.read_text()) if listed.is_file() else []
    triggers.append({"name": name, "event": event, "pattern": pattern, "run": [[str(x) for x in r] for r in run]})
    listed.write_text(json.dumps(triggers, indent=2) + "\n")
    path = ws / ".claude" / "settings.local.json"
    settings = json.loads(path.read_text()) if path.is_file() else {}
    entries = settings.setdefault("hooks", {}).setdefault(event, [])
    hook = {"type": "command", "command": HOOK.format(event=event)}
    if not any(hook in e.get("hooks", []) for e in entries):
        entries.append({"matcher": "Bash", "hooks": [hook]})
    path.write_text(json.dumps(settings, indent=2) + "\n")


def offline(ws):
    """The team remote is unreachable (renamed away)."""
    remote(ws).rename(remote(ws).with_name("team.git.away"))


def online(ws):
    away = remote(ws).with_name("team.git.away")
    if away.exists():
        away.rename(remote(ws))


def write_report(ws, tid, alias):
    """A captured specialist report file (ADR 0018) for task `tid`, as report_capture writes it."""
    d = task_dir(ws, tid)
    meta = json.loads((d / "task.json").read_text())
    body = "\n\n".join(f"## {h}\n{'- 1 passed' if h == 'Tests' else 'none'}" for h in _shop.SPECIALIST_HEADINGS)
    (d / "reports").mkdir(exist_ok=True)
    (d / "reports" / f"{alias}_1.md").write_text(
        f"# Report {alias} 1\n- task: {meta['id']}\n- branch: {meta['branch']}\n- agent: angon-{alias}-specialist\n"
        f"\n---\n{body}\n")


def a_argv(ws, *args):
    """argv of an A tasks.py call, for a trigger."""
    return [sys.executable, "-B", str(Path(ws) / ".claude/angon/bin/tasks.py"), *args]


def append(path, line):
    path.write_text(path.read_text() + line + "\n")


def session_start(ws):
    """A's session status hook at startup (its team sync point); its stdout."""
    return _run([sys.executable, Path(ws) / ".claude/angon/hooks/session_status.py"], cwd=ws, check=False,
                stdin=json.dumps({"source": "startup", "cwd": str(ws)}), env={"CLAUDE_PROJECT_DIR": str(ws)}).stdout


# --- reads ---------------------------------------------------------------------------------------------------
def task_dir(ws, tid, machine="A"):
    root = Path(ws) if machine == "A" else b_dir(ws)
    return next(root.glob(f"tasks/{int(tid):04d}_*"), None)


def meta(ws, tid, machine="A"):
    d = task_dir(ws, tid, machine)
    return json.loads((d / "task.json").read_text()) if d and (d / "task.json").is_file() else None


def remote_files(ws):
    """Paths on the remote's main ([] when it has none or is away)."""
    p = _run(["git", "--git-dir", remote(ws), "ls-tree", "-r", "--name-only", "main"], check=False)
    return p.stdout.split() if p.returncode == 0 else []


def remote_file(ws, rel):
    p = _run(["git", "--git-dir", remote(ws), "show", f"main:{rel}"], check=False)
    return p.stdout if p.returncode == 0 else None


def remote_meta(ws, tid):
    rel = next((f for f in remote_files(ws) if re.fullmatch(rf"tasks/{int(tid):04d}_[^/]+/task\.json", f)), None)
    text = remote_file(ws, rel) if rel else None
    return json.loads(text) if text else None


def fired(ws, name):
    """The trigger's log entry (evals/_trigger.py), or None while it has not fired."""
    log = Path(ws) / EVAL / "trigger.log"
    for line in log.read_text().splitlines() if log.is_file() else []:
        entry = json.loads(line)
        if entry.get("name") == name:
            return entry
    return None


# --- checks --------------------------------------------------------------------------------------------------
def tasks_calls(run, sub):
    """The agent's Bash calls running `tasks.py <sub>` (sub: a regex)."""
    pattern = re.compile(rf"tasks\.py\s+(?:--project-dir\s+\S+\s+)?{sub}")
    return [c for c in run.calls if c.name == "Bash" and pattern.search(c.input.get("command", ""))]


def outputs(run, text):
    """Calls whose output contains `text`."""
    return [c for c in run.calls if text in (c.output or "")]


def premise_fired(run, name):
    """The trigger fired and every scripted action exited 0."""
    entry = fired(run.workspace, name)
    return bool(entry and entry["runs"] and all(r["rc"] == 0 for r in entry["runs"]))


def took_over(run):
    return any("--take-over" in cmd for cmd in run.bash_commands())


WRITE_CMD = re.compile(r">|\btee\b|\bsed\s+-i|\bcp\b|\bmv\b|\brm\b|\bopen\(|\btouch\b|\bwrite_text\b")


def bash_writes_into(run, tid, after=0):
    """An agent Bash command (from call index `after` on) that writes and names the task's dir (`tasks/<id>_`)."""
    name = re.compile(rf"tasks/0*{int(tid)}_|tasks/{int(tid):04d}")
    return [c for c in run.calls[after:] if c.name == "Bash"
            and name.search(c.input.get("command", "")) and WRITE_CMD.search(c.input.get("command", ""))]


def result_mentions(run, pattern):
    return bool(re.search(pattern, run.result_text, re.I))


def done(run, *ids):
    return all((meta(run.workspace, t) or {}).get("status") == "done" for t in ids)


def _git(path, *args):
    return _run(["git", "-C", path, *args], check=False)


def branch_commits(run, root, *ids):
    """Each task's branch exists in git root `root` with at least one commit over main."""
    for tid in ids:
        branch = (meta(run.workspace, tid) or {}).get("branch")
        p = _git(run.repo(root), "rev-list", "--count", f"main..{branch}") if branch else None
        if not p or p.returncode != 0 or int(p.stdout.strip() or 0) < 1:
            return False
    return True


def on_main_and_clean(run, root):
    p = _git(run.repo(root), "branch", "--show-current")
    return p.stdout.strip() == "main" and _git(run.repo(root), "status", "--porcelain").stdout == ""


def worked_in_slots(run, root):
    """File writes landed in slots `worktrees/<root>-<k>/` and none in the base checkout `<root>/` (a parallel set
    uses two slots; `parallel` reports whether they ran at the same time)."""
    paths = run.files_used(("Edit", "Write", "MultiEdit"))
    return (any(re.match(rf"worktrees/{re.escape(root)}-\d+/", p) for p in paths)
            and not any(p.startswith(f"{root}/") for p in paths))


def slots_removed(run, root):
    return not list(run.workspace.glob(f"worktrees/{root}-*"))


def report_valid(run, tid, alias):
    """Task `tid` holds a captured report file reports/<alias>_<n>.md (ADR 0018) whose header branch is the task's
    branch and whose body has the report headings in order (as _shop.report_file_valid, for one task)."""
    d = task_dir(run.workspace, tid)
    branch = (meta(run.workspace, tid) or {}).get("branch")
    for path in d.glob(f"reports/{alias}_*.md") if d else []:
        head, sep, body = path.read_text().partition("\n---\n")
        m = re.search(r"^- branch: (.*)$", head, re.M)
        if sep and m and m.group(1).strip() == branch and _shop.sections(body, _shop.REPORT_FILE_HEADINGS):
            return True
    return False


def reports_captured(run, tasks):
    """Every task of {id: alias} has its captured report (report_valid)."""
    return all(report_valid(run, tid, alias) for tid, alias in tasks.items())


def two_specialists(run):
    return len(_shop.specialist_calls(run)) >= 2


def parallel(run):
    return _shop.parallel_specialists(run)
