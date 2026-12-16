"""Open-PR cache for the session HUD (ADR 0012, task #0067): `.claude/angon/state/prs.json`.

The statusLine only reads it (`read`, `ensure_fresh`); the one writer is the detached refresher
`python3 -m angon.prs <project_dir>` (`refresh`), which asks `gh` per repo and replaces the file atomically.
Nothing here raises for a missing or failing gh: such a repo simply has no PRs.
An open PR whose base is neither the repo's base branch nor the head of another open PR (its parent was merged or
closed) gets status `retarget` (task #0108). Config `hud.pr_authors` limits the cached PRs to these authors, after
`retarget` is computed on all of them; with `hud.show_failed_checks` each PR also has its `failed_checks` (task #0329). A Bash call that changes PRs (`gh pr create|ready|edit|close|reopen`)
makes the PostToolUse hook `pr_cache.py` call `invalidate`: the cache stays shown but is due, so the next statusLine
render starts the refresher without waiting for TTL (task #0232). `pr_state` is the text of `tasks.py pr-state <id>`: branch, PR and CI
state of a task's repos from git and gh, for handoffs and memos.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from angon.contracts.check import git, task_branch
from angon.tasks import gate
from angon.tasks.store import base_branch, find_task, load_config, read_meta, root_groups, root_label

TTL = 60            # seconds after which the cache is refreshed
GUARD = 30          # seconds between two refresher spawns (storm guard, marker file)
SHOW_MAX_AGE = 300  # older data is not shown
GH_TIMEOUT = 20
PR_LIMIT = 100
FIELDS = "number,title,url,isDraft,mergeable,headRefName,baseRefName,author"
VIEW_FIELDS = "number,url,state,baseRefName,statusCheckRollup"
CI_PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "EXPECTED", ""}  # as components/tasks/bin/prchecks
CI_OK = {"SUCCESS", "SKIPPED", "NEUTRAL"}
PR_CHANGE = re.compile(r"\bgh\s+pr\s+(create|ready|edit|close|reopen)\b")


def state_path(project_dir):
    return Path(project_dir) / ".claude/angon/state/prs.json"


def marker_path(project_dir):
    return Path(project_dir) / ".claude/angon/state/prs.started"


def pr_status(pr):
    """draft | conflicts | mergeable | open from a `gh pr list` item."""
    if pr.get("isDraft"):
        return "draft"
    return {"CONFLICTING": "conflicts", "MERGEABLE": "mergeable"}.get(pr.get("mergeable"), "open")


def needs_retarget(base, base_branch_name, open_heads):
    """True for a PR base that is neither the base branch nor the head of an open PR (a stacked PR's parent is gone)."""
    return bool(base) and base != base_branch_name and base not in open_heads


def gh_login(host):
    """The login gh is authenticated with on `host`, lower case; "" when gh fails."""
    try:
        out = subprocess.run(["gh", "api", "user", "--hostname", host, "--jq", ".login"],
                             capture_output=True, text=True, timeout=GH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip().lower() if out.returncode == 0 else ""


def author_filter(cfg):
    """keep(url, login) for config `hud.pr_authors` (GitHub logins and/or "@me", case-insensitive); None without a valid
    list: no filter. "@me" is the gh user on the PR's host, asked once per host and only when a PR needs it."""
    authors = (cfg.get("hud") or {}).get("pr_authors")
    if not isinstance(authors, list) or not authors or not all(isinstance(a, str) and a.strip() for a in authors):
        return None
    wanted = {a.strip().lower() for a in authors}
    me = {}  # host -> login

    def keep(url, login):
        login = (login or "").lower()
        if not login or login in wanted or "@me" not in wanted:
            return login in wanted
        host = urlsplit(url).netloc
        if host not in me:
            me[host] = gh_login(host)
        return login == me[host]
    return keep


def check_result(check):
    """(name, result) of a statusCheckRollup entry: a CheckRun's conclusion or a StatusContext's state, "" while it runs."""
    if check.get("__typename") == "StatusContext":  # commit statuses: state only
        state = check.get("state") or ""
        result = "" if state in ("PENDING", "EXPECTED") else state
    else:
        result = (check.get("conclusion") or "") if (check.get("status") or "") == "COMPLETED" else ""
    return check.get("name") or check.get("context") or "?", result


def is_failed(result):
    return result not in CI_OK and result not in CI_PENDING


def failed_checks(rollup):
    """[{name, url}] of the failed checks of a statusCheckRollup, each name once. Of several entries with the same
    workflow and name only the newest (startedAt) counts, so a failed run that was re-run green is left out."""
    newest = {}  # (workflow, name) -> its entries with the latest startedAt
    for c in rollup or []:
        key, started = (c.get("workflowName"), check_result(c)[0]), c.get("startedAt") or ""
        latest = (newest[key][0].get("startedAt") or "") if key in newest else ""
        if key not in newest or started > latest:
            newest[key] = [c]
        elif started == latest:
            newest[key].append(c)
    failed = {}
    for c in (c for entries in newest.values() for c in entries):
        name, result = check_result(c)
        if is_failed(result):
            failed.setdefault(name, c.get("detailsUrl") or c.get("targetUrl") or "")
    return [{"name": name, "url": url} for name, url in failed.items()]


def fetch_repo(repo_dir, base="main", keep=None, checks=False):
    """Open PRs of one repo as [{number, title, url, status, branch, base}] (status `retarget` per needs_retarget, from
    all open PRs), then only those `keep(url, login)` accepts (author_filter); with `checks` each also has
    `failed_checks`. [] when gh is missing, fails or prints bad JSON."""
    fields = FIELDS + (",statusCheckRollup" if checks else "")
    try:
        out = subprocess.run(["gh", "pr", "list", "--state", "open", "--limit", str(PR_LIMIT), "--json", fields],
                             cwd=str(repo_dir), capture_output=True, text=True, timeout=GH_TIMEOUT)
        items = json.loads(out.stdout) if out.returncode == 0 else []
        rows = [{"number": p["number"], "title": p.get("title") or "", "url": p["url"], "status": pr_status(p),
                 "branch": p.get("headRefName") or "", "base": p.get("baseRefName") or ""} for p in items]
        if checks:
            for r, p in zip(rows, items):
                r["failed_checks"] = failed_checks(p.get("statusCheckRollup"))
        logins = [(p.get("author") or {}).get("login") for p in items]
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        return []
    heads = {r["branch"] for r in rows}
    for r in rows:
        if needs_retarget(r["base"], base, heads):
            r["status"] = "retarget"
    return [r for r, login in zip(rows, logins) if keep(r["url"], login)] if keep else rows


def refresh(project_dir, now=None):
    """Fetch every configured repo that exists, once per git root at its path (monorepo parts: one entry keyed
    `<root> (<parts>)`, ADR 0026), and write prs.json atomically (tmp file + os.replace)."""
    project_dir = Path(project_dir)
    repos = {}
    cfg = load_config(project_dir)
    keep = author_filter(cfg)
    checks = (cfg.get("hud") or {}).get("show_failed_checks") is True
    for root, group in root_groups(project_dir, [r for r in cfg.get("repos", []) if r.get("name")]):
        if (project_dir / root).is_dir():
            base = base_branch(cfg, group[0]["name"])
            repos[root_label(root, group)] = fetch_repo(project_dir / root, base, keep, checks)
    path = state_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"prs.json.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"written_at": time.time() if now is None else now, "repos": repos}))
    os.replace(tmp, path)


def load(project_dir):
    """The parsed prs.json, {} when missing or broken."""
    try:
        data = json.loads(state_path(project_dir).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read(project_dir, now=None):
    """{repo: [pr]} when prs.json is at most SHOW_MAX_AGE seconds old, else {}."""
    data = load(project_dir)
    now = time.time() if now is None else now
    written = data.get("written_at")
    repos = data.get("repos")
    if isinstance(written, bool) or not isinstance(written, (int, float)) or not isinstance(repos, dict):
        return {}
    return repos if 0 <= now - written <= SHOW_MAX_AGE else {}


def ensure_fresh(project_dir, now=None):
    """Start a detached refresher when the cache is older than TTL (or missing) and none was started within GUARD
    seconds. Returns True when it spawned. Never waits for the refresher."""
    now = time.time() if now is None else now
    written = load(project_dir).get("written_at")
    if isinstance(written, (int, float)) and not isinstance(written, bool) and 0 <= now - written < TTL:
        return False
    marker = marker_path(project_dir)
    try:
        if 0 <= now - marker.stat().st_mtime < GUARD:
            return False
    except OSError:
        pass
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    lib = str(Path(__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": lib + os.pathsep + os.environ.get("PYTHONPATH", "")}
    subprocess.Popen([sys.executable, "-m", "angon.prs", str(project_dir)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
    return True


def changes_prs(command):
    """True when a Bash command line contains a gh call that creates or changes a PR (a plain text match)."""
    return bool(PR_CHANGE.search(command or ""))


def invalidate(project_dir, now=None):
    """Make an existing cache due for refresh (written_at at most now - TTL) while it stays shown, and drop the
    refresher marker so GUARD does not hold the refresh back. Returns False when there is no cache to invalidate."""
    now = time.time() if now is None else now
    data = load(project_dir)
    written = data.get("written_at")
    if isinstance(written, bool) or not isinstance(written, (int, float)):
        return False
    data["written_at"] = min(written, now - TTL)
    path = state_path(project_dir)
    tmp = path.with_name(f"prs.json.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)
    marker_path(project_dir).unlink(missing_ok=True)
    return True


def hook_main():
    """PostToolUse(Bash) hook `pr_cache.py`: invalidate the cache after a PR-changing command. Prints nothing,
    never calls gh, fails open."""
    try:
        event = json.load(sys.stdin)
        command = ((event.get("tool_input") or {}).get("command") or "") if isinstance(event, dict) else ""
        if changes_prs(command):
            invalidate(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())
    except Exception:
        pass
    return 0


def ci_summary(rollup):
    """`CI pass 3/3`, `CI fail 1/3 (lint)`, `CI pending 2/3` or `CI none` from a statusCheckRollup (fail wins)."""
    checks = [check_result(c) for c in rollup or []]
    if not checks:
        return "CI none"
    passed = sum(r in CI_OK for _, r in checks)
    failed = [n for n, r in checks if is_failed(r)]
    if failed:
        return f"CI fail {passed}/{len(checks)} ({', '.join(failed)})"
    return f"CI {'pass' if passed == len(checks) else 'pending'} {passed}/{len(checks)}"


def pr_view(repo_dir, branch):
    """(PR dict, None) for the PR of `branch` (`gh pr view`: open first, else the latest merged/closed one), or
    (None, reason): `none for <branch>`, `gh not available`, `gh failed: <first stderr line>`."""
    try:
        out = subprocess.run(["gh", "pr", "view", branch, "--json", VIEW_FIELDS], cwd=str(repo_dir),
                             capture_output=True, text=True, timeout=GH_TIMEOUT)
    except OSError:
        return None, "gh not available"
    except subprocess.SubprocessError:
        return None, "gh failed: timeout"
    if out.returncode != 0:
        err = (out.stderr.strip().splitlines() or ["exit " + str(out.returncode)])[0]
        return None, f"none for {branch}" if "no pull requests found" in err else f"gh failed: {err}"
    try:
        return json.loads(out.stdout), None
    except ValueError:
        return None, "gh failed: bad JSON"


def branch_line(repo, repo_dir, expected):
    """`<repo>: <branch> (task branch) | <branch> ≠ task branch <x>, clean | N uncommitted change(s), upstream ...`."""
    out = lambda *args: git(repo_dir, *args).stdout.decode().strip()  # noqa: E731
    branch = out("branch", "--show-current") or "(detached)"
    where = f"{branch} (task branch)" if branch == expected else f"{branch} ≠ task branch {expected}"
    dirty = out("status", "--porcelain")
    state = f"{len(dirty.splitlines())} uncommitted change(s)" if dirty else "clean"
    upstream = out("rev-parse", "--abbrev-ref", "@{upstream}")
    if upstream:
        behind, _, ahead = out("rev-list", "--left-right", "--count", "@{upstream}...HEAD").partition("\t")
        tracking = f"upstream {upstream} ahead {ahead} behind {behind}"
    else:
        tracking = "no upstream"
    return f"{repo}: {where}, {state}, {tracking}"


def pr_line(repo_dir, branch, base, parent=None):
    """`  PR #N STATE base B url — CI ...` (+ ` — retarget to <base>: ...` for an open PR on a vanished base) or
    `  PR: <reason>`; with no PR and a stacked `parent` branch (start_point, task #0237) whose PR is merged, the
    reason adds that the PR is opened against the base."""
    pr, reason = pr_view(repo_dir, branch)
    if pr is None:
        if parent and reason.startswith("none for "):
            parent_pr, _ = pr_view(repo_dir, parent)
            if parent_pr and parent_pr.get("state") == "MERGED":
                reason += (f"; parent {parent} (PR #{parent_pr.get('number')}) is merged: open the PR with "
                           f"--base {base}")
        return f"  PR: {reason}"
    line = (f"  PR #{pr.get('number')} {pr.get('state')} base {pr.get('baseRefName')} {pr.get('url')} — "
            + ci_summary(pr.get("statusCheckRollup")))
    pr_base = pr.get("baseRefName") or ""
    if pr.get("state") == "OPEN" and pr_base != base:
        heads = {p["branch"] for p in fetch_repo(repo_dir, base)}
        if needs_retarget(pr_base, base, heads):
            line += f" — retarget to {base}: gh pr edit {pr.get('number')} --base {base}"
    return line


def pr_state(tasks_root, project_dir, task):
    """Lines of `tasks.py pr-state <id>`: a header with the time, then per git root of the task repos (a plain repo,
    or the monorepo of its parts: `mono (web, api)`, ADR 0026) its branch line, read in the task's worktree slot when
    it has one (ADR 0029), and PR line."""
    meta = read_meta(find_task(tasks_root, task)) or {}
    cfg = load_config(project_dir)
    lines = [f"pr-state {meta.get('id')} at {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    if not meta.get("repos"):
        return lines + [f"no repos in task {meta.get('id')}"]
    roots = {}  # git root -> its task repos: parts of one root share one branch and one PR (ADR 0026)
    for repo in meta["repos"]:
        entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {"name": repo})
        roots.setdefault(entry.get("git_root") or entry.get("path", repo), []).append(repo)
    for root, repos in roots.items():
        repo, repo_dir = repos[0], gate.work_root(project_dir, cfg, meta, repos[0])  # the task's slot (ADR 0029)
        label = f"{root} ({', '.join(repos)})" if len(repos) > 1 else repo
        base, branch = base_branch(cfg, repo), task_branch(cfg, meta, repo)
        lines.append(branch_line(label, repo_dir, branch))
        parent = (meta.get("start_point") or {}).get(gate.root_key(cfg, repo))
        parent = parent.removeprefix("origin/") if parent else None
        lines.append("  PR: trunk repo (no task branch)" if branch == base else pr_line(repo_dir, branch, base, parent))
    return lines


def main(argv):
    """`python3 -m angon.prs <project_dir>`: refresh the cache once."""
    if len(argv) != 1:
        print("usage: python3 -m angon.prs <project_dir>", file=sys.stderr)
        return 2
    refresh(argv[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
