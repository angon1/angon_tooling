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
    """Planned work count + the next ready task + milestones that need planning (same rules as `tasks.py next`)."""
    metas = {m.get("id", n[:4]): (n, m) for n, m in tasks}
    parents = {m.get("parent") for _, m in tasks}

    def pending(tid):
        deps, seen, t = [], set(), tid
        while t and t not in seen:
            seen.add(t)
            meta = metas.get(t, ("", {}))[1]
            deps += [d for d in meta.get("depends_on", []) if metas.get(d, ("", {}))[1].get("status") != "done"]
            t = meta.get("parent")
        return deps

    work, needs_planning = [], []
    for tid, (n, m) in sorted(metas.items()):
        if m.get("status") != "planned":
            continue
        if m.get("type") in ("roadmap", "milestone") or tid in parents:
            if m.get("type") == "milestone" and tid not in parents and not pending(tid):
                needs_planning.append(n)
            continue
        work.append((tid, n, m))
    lines = []
    if work:
        ready = next((f"{n} {m.get('title', '')}" for tid, n, m in work if not pending(tid)), None)
        lines.append(f"Planned tasks: {len(work)}; next ready: " + (ready or "none (waiting on dependencies)")
                     + " — start one with /angon-new-task <id>")
    if needs_planning:
        lines.append(f"Milestones ready to plan: {', '.join(needs_planning)} — /angon-plan-tasks --milestone <id>")
    return "\n".join(lines) or None


REVISION_RE = re.compile(r"^revision\s*(?::\s*[\w\[\], |]+)?=\s*['\"]([^'\"]+)['\"]", re.M)
DOWN_RE = re.compile(r"^down_revision\s*(?::[^=]+)?=\s*(.+)$", re.M)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


def alembic_heads(repo_dir):
    """Head revision(s) of the alembic migrations found in repo_dir (versions/ next to env.py), or None."""
    revisions, downs, found = set(), set(), False
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if os.path.basename(root) != "versions" or not os.path.exists(os.path.join(os.path.dirname(root), "env.py")):
            continue
        found = True
        for name in files:
            if not name.endswith(".py"):
                continue
            with open(os.path.join(root, name), errors="ignore") as f:
                text = f.read()
            rev, down = REVISION_RE.search(text), DOWN_RE.search(text)
            if rev:
                revisions.add(rev.group(1))
            if down:
                downs.update(re.findall(r"['\"]([^'\"]+)['\"]", down.group(1)))
    return sorted(revisions - downs) if found else None


def db_map_lines(project_dir, cfg):
    out = []
    repos = {r["name"]: r for r in cfg.get("repos", [])}
    repos.update({r.get("alias"): r for r in cfg.get("repos", []) if r.get("alias")})
    for name, spec in sorted((cfg.get("databases") or {}).items()):
        map_md = spec.get("map") or f"docs/db/{name}/schema.md"
        mapped = load_json(os.path.join(project_dir, map_md[:-3] + ".json"))
        if mapped is None:
            out.append(f"  - db {name}: never mapped (run /angon-update-db-map {name})")
            continue
        repo = repos.get(spec.get("owner_repo"))
        heads = alembic_heads(os.path.join(project_dir, repo.get("path", repo["name"]))) if repo else None
        mapped_rev = mapped.get("alembic_revision")
        if heads and sorted((mapped_rev or "").split(",")) != heads:
            out.append(f"  - db {name}: map at alembic revision {mapped_rev or 'none'}, migrations head in "
                       f"{repo['name']} is {','.join(heads)} — apply the migrations, then /angon-update-db-map {name}")
    return out


def overlay_digest(root):
    """Same digest as angon.py: paths + contents of angon_local/, or None if there is none."""
    if not os.path.isdir(root):
        return None
    h = hashlib.sha256()
    files = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        files += [os.path.join(base, n) for n in names]
    for f in sorted(files, key=lambda f: os.path.relpath(f, root)):
        with open(f, "rb") as fh:
            h.update(os.path.relpath(f, root).encode() + b"\0" + fh.read() + b"\0")
    return h.hexdigest()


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
    if "db" in cfg.get("modules", []):
        map_lines += db_map_lines(project_dir, cfg)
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
    local = os.path.join(project_dir, "angon_local")
    if "local_overlay_sha256" in manifest and overlay_digest(local) != manifest["local_overlay_sha256"]:
        stale.append("angon_local/ changed since the last render")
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
