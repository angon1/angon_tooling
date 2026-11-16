#!/usr/bin/env python3
"""Build the shop fixture project (api, web, worker + an installed angon_tooling) into an empty target dir.

    python3 scripts/make_fixture.py <target> [--render | --bare]

Each repo is a git repo with one commit with a fixed author and date (the shas are stable). Git config is set per
command only, never globally. Without --render the project is left as after install.sh (ready for /angon-init);
with --render the shipped config is rendered as well (the state eval scenarios start from). With --bare only the
repos are created (no angon_tooling, no .claude/): the baseline arm of the evals.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

TOOLING = Path(__file__).resolve().parent.parent
SOURCE = TOOLING / "fixtures" / "shop"
REPOS = ("api", "web", "worker")
GIT_ENV = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+0000"}
GIT_ID = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false"]


def _run(args, cwd, env=None):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **(env or {})})


def make_fixture(target, render=False, bare=False):
    """Create the fixture in `target` (absent or empty). Returns {"repos": {name: path}, "project_dir": path}.

    `bare` creates the repos only (same shas); it cannot be combined with `render`.
    """
    if bare and render:
        raise ValueError("bare and render exclude each other")
    target = Path(target).resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"{target} is not empty")
    target.mkdir(parents=True, exist_ok=True)
    repos = {}
    for name in REPOS:
        dest = target / name
        shutil.copytree(SOURCE / name, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        _run(["git", "init", "-q", "-b", "main"], dest)
        _run(["git", "add", "-A"], dest)
        _run(["git", *GIT_ID, "commit", "-q", "-m", "initial"], dest, GIT_ENV)
        repos[name] = dest
    if bare:
        return {"project_dir": target, "repos": repos}
    (target / "angon_tooling").symlink_to(TOOLING)
    (target / ".claude").mkdir()
    shutil.copyfile(SOURCE / "angon.config.json", target / ".claude" / "angon.config.json")
    _run(["bash", str(target / "angon_tooling" / "install.sh")], target)
    if render:
        _run([sys.executable, str(TOOLING / "scripts" / "angon.py"), "--project-dir", str(target), "render"], target)
    return {"project_dir": target, "repos": repos}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("target")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--render", action="store_true", help="also render the shipped config")
    mode.add_argument("--bare", action="store_true", help="repos only, no angon (baseline arm)")
    args = ap.parse_args(argv)
    try:
        out = make_fixture(args.target, args.render, args.bare)
    except FileExistsError as e:
        print(f"make_fixture: {e}", file=sys.stderr)
        return 1
    print(f"fixture ready in {out['project_dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
