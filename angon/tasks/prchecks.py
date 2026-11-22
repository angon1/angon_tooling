"""Wait for a pull request's CI checks and report them (read-only; works without `gh pr checks --watch`).

usage: prchecks <repo_dir> <pr number|url> [--timeout SECONDS=110] [--interval SECONDS]

Polls (at most --timeout, default 110 s; rerun on exit 2) `gh pr view --json statusCheckRollup` until no check is pending. Exit 0: all passed (or skipped/neutral),
1: a check failed, 2: time limit hit with checks still pending (run again), 3: gh error. Checks that have not registered within
--grace seconds after the first poll count as "no checks".
"""
import argparse
import json
import subprocess
import sys
import time

PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "EXPECTED", ""}
OK = {"SUCCESS", "SKIPPED", "NEUTRAL"}


def rollup(repo_dir, pr):
    proc = subprocess.run(["gh", "pr", "view", pr, "--json", "statusCheckRollup,url"], cwd=repo_dir,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"prchecks: gh failed: {proc.stderr.strip()}", file=sys.stderr)
        sys.exit(3)
    data = json.loads(proc.stdout)
    checks = []
    for c in data.get("statusCheckRollup") or []:
        name = c.get("name") or c.get("context") or "?"
        if c.get("__typename") == "StatusContext":  # commit statuses: state only
            state = c.get("state") or ""
            result = "" if state in ("PENDING", "EXPECTED") else state
        else:
            result = (c.get("conclusion") or "") if (c.get("status") or "") == "COMPLETED" else ""
        checks.append((name, result))
    return data.get("url", pr), checks


def main():
    ap = argparse.ArgumentParser(prog="prchecks", description=__doc__.splitlines()[0])
    ap.add_argument("repo_dir")
    ap.add_argument("pr")
    ap.add_argument("--timeout", type=int, default=110, help="seconds (default 110: a subagent Bash call dies at 120)")
    ap.add_argument("--interval", type=int, default=20)
    ap.add_argument("--grace", type=int, default=60)
    args = ap.parse_args()
    start = time.monotonic()
    while True:
        url, checks = rollup(args.repo_dir, args.pr)
        waited = time.monotonic() - start
        pending = [n for n, r in checks if r in PENDING]
        if checks and not pending:
            break
        if not checks and waited >= args.grace:
            print(f"{url}: no checks registered after {int(waited)}s")
            return 0
        if waited >= args.timeout:
            print(f"{url}: still pending, run again (after {int(waited)}s): {', '.join(pending)}")
            return 2
        time.sleep(min(args.interval, args.timeout - waited))  # never sleep past the limit
    failed = [f"{n} ({r.lower()})" for n, r in checks if r not in OK]
    print(f"{url}: {len(checks) - len(failed)}/{len(checks)} checks passed"
          + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0

