"""Put the project's repos on a fresh base branch: checkout <base>, fetch --prune, pull --ff-only.

  ./angon-get-fresh-main.sh [repo ...]        all repos from .claude/angon.config.json, or only the named ones
                                        (name or alias)
Safety: nothing is stashed, reset or discarded. If ANY selected repo has uncommitted changes, nothing is
touched at all and the dirty repos are listed (exit 1). A repo whose base cannot be fast-forwarded is reported
and left as it is (exit 1). Empty repos (no commits) and repos without a remote are reported, not errors.
The base branch is the repo's `base_branch` in the config, else conventions.base_branch, else main.
Monorepo parts of one git repo are updated once, as one row `<root> (<parts>)` (ADR 0026).
`git worktree prune` drops the metadata of task worktree slots whose dir is gone (ADR 0029); slots themselves, and
their uncommitted changes, are never touched: the main checkout stays on the base branch.
"""
import json
import subprocess
import sys
from pathlib import Path

from angon.tasks.store import root_groups, root_label

PROJECT_DIR = None  # set by main(): the project_dir of the entry script


def git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return p.returncode, (p.stdout.strip() or p.stderr.strip())


def select(cfg, names):
    repos = cfg.get("repos", [])
    if not names:
        return repos
    by_name = {r["name"]: r for r in repos}
    by_name.update({r["alias"]: r for r in repos if r.get("alias")})
    unknown = [n for n in names if n not in by_name]
    if unknown:
        known = ", ".join(sorted({r.get("alias") or r["name"] for r in repos}))
        sys.exit(f"angon-get-fresh-main: unknown repo(s) {', '.join(unknown)} (known: {known})")
    return list({by_name[n]["name"]: by_name[n] for n in names}.values())


def main(argv=None, project_dir=None):
    global PROJECT_DIR
    PROJECT_DIR = Path(project_dir)
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        cfg = json.loads((PROJECT_DIR / ".claude/angon.config.json").read_text())
    except (OSError, ValueError) as exc:
        sys.exit(f"angon-get-fresh-main: cannot read .claude/angon.config.json: {exc}")
    default_base = cfg.get("conventions", {}).get("base_branch", "main")
    repos = select(cfg, argv)

    plan, dirty, rows = [], [], []
    for root, group in root_groups(PROJECT_DIR, repos):
        r, path = {**group[0], "name": root_label(root, group)}, PROJECT_DIR / root
        if not (path / ".git").exists():
            rows.append((r["name"], "-", "-", "MISSING (not a git repo)"))
            continue
        code, _ = git(path, "rev-parse", "HEAD")
        if code != 0:
            rows.append((r["name"], "-", "-", "empty repo (no commits yet) — skipped"))
            continue
        _, status = git(path, "status", "--porcelain")
        if status:
            dirty.append((r["name"], status.splitlines()))
            continue
        plan.append((r, path, r.get("base_branch") or default_base))

    if dirty:
        print("angon-get-fresh-main: uncommitted changes — nothing was changed in any repo. Commit, stash or discard them "
              "yourself (or ask the user), then run it again:")
        for name, lines in dirty:
            print(f"  {name}:")
            print("\n".join(f"    {line}" for line in lines[:15]) + ("\n    ..." if len(lines) > 15 else ""))
        return 1

    failed = False
    for r, path, base in plan:
        git(path, "worktree", "prune")  # metadata of task slots whose dir is gone (ADR 0029); live slots untouched
        _, was_on = git(path, "branch", "--show-current")
        code, out = git(path, "checkout", "-q", base)
        if code != 0:
            rows.append((r["name"], was_on or "?", "-", f"ERROR checkout {base}: {out.splitlines()[-1] if out else ''}"))
            failed = True
            continue
        _, before = git(path, "rev-parse", "--short", "HEAD")
        _, remotes = git(path, "remote")
        if not remotes:
            rows.append((r["name"], base, before, "no remote — checkout only"))
            continue
        code, out = git(path, "fetch", "--prune", "-q")
        if code != 0:
            rows.append((r["name"], base, before, f"ERROR fetch: {out.splitlines()[-1] if out else ''}"))
            failed = True
            continue
        code, upstream = git(path, "rev-parse", "--abbrev-ref", f"{base}@{{upstream}}")
        if code != 0:
            rows.append((r["name"], base, before, "no upstream for the base branch — fetched only"))
            continue
        code, out = git(path, "merge", "--ff-only", "-q", upstream)
        _, after = git(path, "rev-parse", "--short", "HEAD")
        if code != 0:
            rows.append((r["name"], base, after, f"ERROR not fast-forwardable to {upstream} (local commits?) — left as is"))
            failed = True
        else:
            rows.append((r["name"], base, after, ("up to date" if after == before else f"updated {before}..{after}")
                         + (f" (was on {was_on})" if was_on and was_on != base else "")))

    width = max([len(n) for n, *_ in rows] + [4])
    print(f"{'repo':{width}}  {'branch':12} {'HEAD':9} result")
    for name, branch, head, result in rows:
        print(f"{name:{width}}  {branch:12} {head:9} {result}")
    return 1 if failed else 0

