#!/usr/bin/env python3
"""Lint the maps against the map conventions (structure only, no history, grep-able pointers, compact).

usage: check_maps.py [--project-dir DIR] [map.md ...]     (default: every map under docs/)

Prints one line per finding (`path:line: rule — hint`) and a summary. Exit 0 clean, 1 with findings.
Read-only: the map skills run it after a refresh and fix what it reports.
"""
import argparse
import re
import sys
from pathlib import Path

DEFAULT_MAPS = ["docs/project-map.md", "docs/api-contracts.md", "docs/change-recipes.md", "docs/repos/*.md"]
LINE_PTR = re.compile(r"[\w./-]+\.(?:py|ts|tsx|js|jsx|go|rs|java|kt|rb|md|ya?ml|toml|json|conf|ini|sql|sh):\d+")
TASK_REF = re.compile(r"(?<![\w&])#\d{3,5}\b")
HISTORY = re.compile(r"\b(planned for|planned in|since #|done in|(?:M|milestone )\d+ (?:done|in short)|"
                     r"was (?:added|changed|removed) in)\b", re.I)
PLANNED_HEADING = re.compile(r"^#+ .*\b(planned|roadmap|next steps|state)\b", re.I)
VOLATILE = re.compile(r"\b\d+ (?:tests?|passed|specs?|test cases)\b|\b\d+/\d+ (?:passed|tests)\b", re.I)
MAPPED_TICKS = re.compile(r"Mapped at commit:\s*`")
CELL_MAX = 250
BUDGETS = {"docs/project-map.md": 120}  # always loaded: lines
REPO_MAP_LINES = 200


def recipes_without_order(text):
    """(line, name) of each `## recipe` in change-recipes.md with no `**Order:**` line (HTML comments skipped)."""
    out, current = [], None
    text = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    for n, line in enumerate(text.splitlines() + ["## "], 1):
        if line.startswith("## "):
            if current:
                out.append(current)
            current = (n, line[3:].strip()) if line[3:].strip() else None
        elif current and line.startswith("**Order:**"):
            current = None
    return out


def lint(rel, text):
    out = []
    fenced = False
    if rel.endswith("change-recipes.md"):
        out += [f"{rel}:{n}: recipe '{name}' has no **Order:** line — state the cross-repo order (repo → repo, "
                f"with the artifact each waits for)" for n, name in recipes_without_order(text)]
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue

        def add(rule, hint):
            out.append(f"{rel}:{n}: {rule} — {hint}")
        for m in LINE_PTR.findall(line):
            add(f"line pointer `{m}`", "point at file + symbol (grep-able); line numbers rot")
        if TASK_REF.search(line):
            add(f"task reference {TASK_REF.search(line).group(0)}", "no task history in maps (tasks_map.json has it)")
        if HISTORY.search(line):
            add(f"history/state wording '{HISTORY.search(line).group(0)}'",
                "describe the current structure only; roadmap and status live elsewhere")
        if PLANNED_HEADING.match(line):
            add("planned/state section", "maps hold structure only; at most one 'not built yet: <area> (see roadmap)' line")
        if VOLATILE.search(line):
            add(f"volatile fact '{VOLATILE.search(line).group(0)}'", "counts go stale; drop them")
        if MAPPED_TICKS.search(line):
            add("backticked sha", "write `Mapped at commit: <sha> (<branch>)` with a plain sha")
        cells = line.split("|") if line.lstrip().startswith("|") else [line]
        if any(len(c) > CELL_MAX for c in cells):
            add(f"cell/line over {CELL_MAX} chars", "split it, or move the detail to the repo map / code")
    lines = text.count("\n") + 1
    limit = BUDGETS.get(rel, REPO_MAP_LINES if rel.startswith("docs/repos/") else None)
    if limit and lines > limit:
        out.append(f"{rel}: {lines} lines, budget ~{limit} — cut detail the READMEs or code already hold")
    return out


def main():
    ap = argparse.ArgumentParser(prog="check_maps", description=__doc__.splitlines()[0])
    ap.add_argument("--project-dir", default=".")
    ap.add_argument("maps", nargs="*")
    args = ap.parse_args()
    root = Path(args.project_dir)
    paths = [root / m for m in args.maps] if args.maps else \
        [p for pat in DEFAULT_MAPS for p in sorted(root.glob(pat)) if p.is_file()]
    findings = []
    for p in paths:
        rel = p.relative_to(root).as_posix() if p.is_absolute() or str(p).startswith(str(root)) else str(p)
        findings += lint(rel, p.read_text())
    print("\n".join(findings) if findings else f"maps clean ({len(paths)} checked)")
    if findings:
        print(f"{len(findings)} finding(s) in {len(paths)} map(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
