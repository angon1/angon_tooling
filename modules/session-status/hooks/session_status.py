#!/usr/bin/env python3
"""SessionStart hook: print a compact project status, which Claude Code adds to the session context.

Deterministic and cheap: reads config/manifest/task.json/maps and asks git. Never fails the session.
"""
import hashlib
import json
import os
import re
import subprocess
import sys


def git(repo_dir, *args):
    try:
        out = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def all_tasks(project_dir):
    tasks_root = os.path.join(project_dir, "tasks")
    found = []
    if not os.path.isdir(tasks_root):
        return found
    for name in sorted(os.listdir(tasks_root)):
        meta = load_json(os.path.join(tasks_root, name, "task.json"))
        if meta:
            found.append((name, meta))
    return found


def planned_summary(tasks):
    """One line: how many tasks are planned and which one is ready next (same rule as `tasks.py next`)."""
    status = {m.get("id", n[:4]): m.get("status") for n, m in tasks}
    parents = {m.get("parent") for _, m in tasks}
    planned = [(n, m) for n, m in tasks if m.get("status") == "planned" and m.get("id", n[:4]) not in parents]
    if not planned:
        return None
    ready = next((f"{n} {m.get('title', '')}" for n, m in planned
                  if all(status.get(t) == "done" for t in m.get("depends_on", []))), None)
    return (f"Planned tasks: {len(planned)}; next ready: " + (ready or "none (waiting on dependencies)")
            + " — start one with /angon-new-task <id>")


def status(project_dir):
    cfg = load_json(os.path.join(project_dir, ".claude/angon.config.json")) or {}
    lines = []

    every_task = all_tasks(project_dir)
    tasks = [(n, m) for n, m in every_task if m.get("status") in ("in_progress", "blocked")]
    expected_branch = {}  # repo name -> [(task, branch)]
    if tasks:
        lines.append("Tasks in progress:")
        for name, meta in tasks:
            lines.append(f"  - {name} [{meta.get('status')}] {meta.get('title', '')}"
                         f" — branch {meta.get('branch') or '-'}, repos {', '.join(meta.get('repos', [])) or '-'}")
            for r in meta.get("repos", []):
                expected_branch.setdefault(r, []).append((name, meta.get("branch")))
    else:
        lines.append("Tasks in progress: none")
    planned = planned_summary(every_task)
    if planned:
        lines.append(planned)

    repo_lines, map_lines = [], []
    for repo in cfg.get("repos", []):
        path = repo.get("path", repo["name"])
        repo_dir = os.path.join(project_dir, path)
        alias = repo.get("alias") or repo["name"]
        if not os.path.isdir(os.path.join(repo_dir, ".git")):
            repo_lines.append(f"  - {repo['name']}: MISSING (not a git repo at {path}/)")
            continue
        head = git(repo_dir, "rev-parse", "--short", "HEAD")
        branch = git(repo_dir, "branch", "--show-current") or "(detached)"
        dirty = git(repo_dir, "status", "--porcelain")
        note = "clean" if not dirty else f"{len(dirty.splitlines())} uncommitted change(s)"
        if head is None:
            note += ", no commits yet"
        wanted = [b for _, b in expected_branch.get(repo["name"], []) + expected_branch.get(alias, []) if b]
        if wanted and branch not in wanted:
            note += f" — ⚠ in-progress task expects branch {' or '.join(wanted)}"
        repo_lines.append(f"  - {repo['name']}: {branch}, {note}")

        map_path = os.path.join(project_dir, "docs/repos", f"{alias}.md")
        if head and os.path.exists(map_path):
            with open(map_path) as f:
                m = re.search(r"Mapped at commit:\s*([0-9a-f]{7,40}|-)", f.read())
            mapped = m.group(1) if m else "-"
            if mapped == "-":
                map_lines.append(f"  - {alias}: never mapped from code (run /angon-update-repo-map {alias})")
            elif not head.startswith(mapped) and not mapped.startswith(head):
                n = git(repo_dir, "rev-list", "--count", f"{mapped}..HEAD")
                behind = f"{n} commit(s) behind" if n and n.isdigit() else "differs from HEAD"
                map_lines.append(f"  - {alias}: map at {mapped}, HEAD {head} ({behind})")
    if repo_lines:
        lines.append("Repos:")
        lines += repo_lines
    if map_lines:
        lines.append("Stale maps:")
        lines += map_lines

    manifest = load_json(os.path.join(project_dir, ".claude/angon/manifest.json")) or {}
    stale = []
    tooling_root = manifest.get("tooling_root")
    rendered = manifest.get("tooling_commit")
    if tooling_root and rendered:
        now = git(tooling_root, "rev-parse", "--short", "HEAD")
        if now and now != rendered:
            n = git(tooling_root, "rev-list", "--count", f"{rendered}..HEAD")
            stale.append(f"angon_tooling moved {rendered} → {now}" + (f" ({n} commit(s))" if n else ""))
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json"), "rb") as f:
            if manifest.get("config_sha256") and hashlib.sha256(f.read()).hexdigest() != manifest["config_sha256"]:
                stale.append("angon.config.json changed since the last render")
    except OSError:
        pass
    if stale:
        lines.append("Tooling instance is stale: " + "; ".join(stale) +
                     " → run `python3 angon_tooling/scripts/angon.py render`, then restart the session.")
    return "[angon status]\n" + "\n".join(lines)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    try:
        print(status(project_dir))
    except Exception as exc:  # a status hook must never break session start
        print(f"[angon status] unavailable: {exc}")


if __name__ == "__main__":
    main()
