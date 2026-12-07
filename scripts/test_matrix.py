#!/usr/bin/env python3
"""Run the test suite on every supported Python (via uv) and write one JSON result.

Usage: python3 scripts/test_matrix.py [--out PATH]
Default result path: dist/test-matrix-v<version>.json (gitignored; kept local, not attached to the release).
Exit code 0 only if every run passes. This local matrix is the release gate, not CI.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PYTHONS = ("3.12", "3.13", "3.14")
ROOT = Path(os.path.abspath(__file__)).parent.parent
SUMMARY_RE = re.compile(r"^=*\s*(\d+ \w+.* in [\d.]+s.*?)\s*=*$")


def parse_summary(output):
    """(summary line, {word: count}) of pytest's final summary line; ("", {}) if there is none."""
    for line in reversed(output.splitlines()):
        m = SUMMARY_RE.match(line.strip())
        if m:
            summary = m.group(1)
            return summary, {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", summary.split(" in ")[0])}
    return "", {}


def run_one(python):
    """Run the repo test command on one Python; return its result entry."""
    proc = subprocess.run(["uv", "run", "--no-project", "--python", python, "--with", "pytest", "pytest", "-q", "tests"],
                          cwd=ROOT, capture_output=True, text=True)
    summary, counts = parse_summary(proc.stdout)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:] + proc.stderr[-2000:])
    return {"python": python, "exit_code": proc.returncode, "summary": summary, "counts": counts}


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True).stdout.strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="result path (default: dist/test-matrix-v<version>.json)")
    args = ap.parse_args()
    version = (ROOT / "VERSION").read_text().strip()
    dirty = bool(git("status", "--porcelain"))
    if dirty:
        print("warning: uncommitted changes; a release result should come from a clean tree", file=sys.stderr)
    runs = []
    for python in PYTHONS:
        run = run_one(python)
        print(f"python {python}: {run['summary'] or 'no pytest summary'} (exit {run['exit_code']})")
        runs.append(run)
    ok = all(r["exit_code"] == 0 for r in runs)
    out = Path(args.out) if args.out else ROOT / "dist" / f"test-matrix-v{version}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "version": version,
        "commit": git("rev-parse", "--short", "HEAD") or None,
        "dirty": dirty,
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "ok": ok,
        "runs": runs,
    }, indent=2) + "\n")
    print(f"result: {out} ({'ok' if ok else 'FAILED'})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
