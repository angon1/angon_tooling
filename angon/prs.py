"""Open-PR cache for the session HUD (ADR 0012, task #0067): `.claude/angon/state/prs.json`.

The statusLine only reads it (`read`, `ensure_fresh`); the one writer is the detached refresher
`python3 -m angon.prs <project_dir>` (`refresh`), which asks `gh` per repo and replaces the file atomically.
Nothing here raises for a missing or failing gh: such a repo simply has no PRs.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from angon.tasks.store import load_config

TTL = 60            # seconds after which the cache is refreshed
GUARD = 30          # seconds between two refresher spawns (storm guard, marker file)
SHOW_MAX_AGE = 300  # older data is not shown
GH_TIMEOUT = 20
PR_LIMIT = 10
FIELDS = "number,title,url,isDraft,mergeable,headRefName"


def state_path(project_dir):
    return Path(project_dir) / ".claude/angon/state/prs.json"


def marker_path(project_dir):
    return Path(project_dir) / ".claude/angon/state/prs.started"


def pr_status(pr):
    """draft | conflicts | mergeable | open from a `gh pr list` item."""
    if pr.get("isDraft"):
        return "draft"
    return {"CONFLICTING": "conflicts", "MERGEABLE": "mergeable"}.get(pr.get("mergeable"), "open")


def fetch_repo(repo_dir):
    """Open PRs of one repo as [{number, title, url, status, branch}]; [] when gh is missing, fails or prints bad JSON."""
    try:
        out = subprocess.run(["gh", "pr", "list", "--state", "open", "--limit", str(PR_LIMIT), "--json", FIELDS],
                             cwd=str(repo_dir), capture_output=True, text=True, timeout=GH_TIMEOUT)
        items = json.loads(out.stdout) if out.returncode == 0 else []
        return [{"number": p["number"], "title": p.get("title") or "", "url": p["url"], "status": pr_status(p),
                 "branch": p.get("headRefName") or ""} for p in items]
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        return []


def refresh(project_dir, now=None):
    """Fetch every configured repo that exists and write prs.json atomically (tmp file + os.replace)."""
    project_dir = Path(project_dir)
    repos = {}
    for repo in load_config(project_dir).get("repos", []):
        name = repo.get("name")
        if name and (project_dir / name).is_dir():
            repos[name] = fetch_repo(project_dir / name)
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


def main(argv):
    """`python3 -m angon.prs <project_dir>`: refresh the cache once."""
    if len(argv) != 1:
        print("usage: python3 -m angon.prs <project_dir>", file=sys.stderr)
        return 2
    refresh(argv[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
