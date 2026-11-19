#!/usr/bin/env python3
"""SessionStart hook: print a compact project status, which Claude Code adds to the session context.

Deterministic and cheap: reads config/manifest/the task store/maps and asks git. Never fails the session.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.contracts import check as contracts_check  # noqa: E402
from angon.tasks.graph import queue  # noqa: E402
from angon.tasks.store import all_meta, load_config, read_meta, task_dirs  # noqa: E402


def git(repo_dir, *args):
    try:
        out = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


TESTED_CLAUDE_CODE = ("2.1", "2.1")  # (min, max) major.minor the hooks were tested with; the release task bumps the max


def claude_code_version():
    """The installed Claude Code version ("2.1.325"), or None when `claude --version` is unreadable."""
    try:
        out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"\s*(\d+\.\d+\.\d+)", out.stdout)
    return m.group(1) if m else None


def version_warning():
    version = claude_code_version()
    if version is None:
        return None
    as_tuple = lambda v: tuple(int(x) for x in v.split(".")[:2])
    low, high = TESTED_CLAUDE_CODE
    if as_tuple(low) <= as_tuple(version) <= as_tuple(high):
        return None
    return (f"Claude Code {version} is outside the tested range {low}–{high}: hooks may misbehave; "
            "mention it to the user.")


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def all_tasks(project_dir):
    tasks_root = Path(project_dir) / "tasks"
    if not tasks_root.is_dir():
        return []
    return [(d.name, meta) for d in task_dirs(tasks_root) if (meta := read_meta(d))]


def queue_summary(project_dir):
    """The queue: the ready tasks that can start now in parallel, how many wait, how many need replanning
    (a dependency abandoned or missing), milestones to plan."""
    root = os.path.join(project_dir, "tasks")
    if not os.path.isdir(root):
        return None
    metas = all_meta(Path(root))
    cfg = load_config(Path(project_dir))
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    q = queue(metas, cfg=cfg)
    lines = []
    replan = q.get("replan") or {}
    if q["ready"] or q["waiting"] or replan:
        by_id = {t["id"]: t for t in q["ready"]}
        now = "; ".join(f"{i} {by_id[i]['title']} ({', '.join(alias.get(r, r) for r in by_id[i]['repos']) or 'no repo'})"
                        for i in q["parallel"])
        lines.append(f"Queue: {len(q['ready'])} ready, {len(q['waiting'])} waiting on dependencies"
                     + (f", {len(replan)} need replan" if replan else "")
                     + (f", {len(q['held'])} held (reasons: /angon-next)" if q.get("held") else "")
                     + (f"; can start now (in parallel): {now}" if now else ""))
    if q["needs_planning"]:
        def planned(m):
            name = next((n for n in os.listdir(root) if n.startswith(m["id"] + "_")), None)
            handoff = newest_handoff(project_dir, name) if name else None
            return f"{m['id']} {m['title']}" + (f" (handoff {handoff})" if handoff else "")
        lines.append("Milestones ready to plan: " + ", ".join(planned(m) for m in q["needs_planning"])
                     + " — /angon-plan-tasks --milestone <id>")
    if q["ideas"]:
        lines.append(f"Ideas (not planned yet): {len(q['ideas'])}")
    if lines:
        lines.append("When the user asks what is next (or where we are), use /angon-next; \"ok, do it\" starts "
                     "the proposed task(s) with /angon-new-task.")
    return "\n".join(lines) or None


CONTRACT_NOTE = {"drift": "the consumer's copy differs from the provider's source",
                 "missing": "the copy or the source is absent on its base branch"}


def contract_lines(project_dir, cfg):
    """Run the binding check (hash reads only), write the state file, and name every contract and consumer that is
    not ok; pending is informative. [] without `contracts` in the config (no check, no state file)."""
    if not cfg.get("contracts"):
        return []
    rows = contracts_check.problems(contracts_check.refresh_state(Path(project_dir), cfg))
    if not rows:
        return []
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    out = ["Contracts (binding check on the base branches; details: contracts.py check):"]
    for cid, repo, st in rows:
        note = CONTRACT_NOTE.get(st, "a planned contract change, half merged; informative")
        out.append(f"  - {cid} → {alias.get(repo, repo)}: {st} ({note})")
    return out


def newest_handoff(project_dir, name):
    d = os.path.join(project_dir, "tasks", name)
    found = sorted((f for f in os.listdir(d) if f.startswith("handoff_") and f.endswith(".md")) if os.path.isdir(d) else [],
                   key=lambda f: os.path.getmtime(os.path.join(d, f)))
    return f"tasks/{name}/{found[-1]}" if found else None


MAP_PATHS = ("docs/repos", "docs/project-map.md", "docs/api-contracts.md", "docs/change-recipes.md", "docs/db")


def map_excludes(project_dir, repo_dir, cfg):
    """Pathspec excludes for a repo that holds the maps themselves (a docs/hub repo): committing a map or the
    status page must not make that repo's own map stale. [] for every other repo."""
    real_repo = os.path.realpath(repo_dir)
    status_page = ((cfg.get("layout") or {}).get("status_page")) or "tasks/STATUS.md"
    out = []
    for rel in MAP_PATHS + (status_page,):
        real = os.path.realpath(os.path.join(project_dir, rel))
        if real.startswith(real_repo + os.sep):
            out.append(f":(exclude){os.path.relpath(real, real_repo)}")
    return out


MAPPED_RE = re.compile(r"Mapped at commit:\s*`?([0-9a-f]{7,40}|-)`?")
RELEASE_ONLY_FILES = re.compile(r"(^|/)(uv\.lock|poetry\.lock|Pipfile\.lock|package-lock\.json|pnpm-lock\.yaml|"
                                r"yarn\.lock|CHANGELOG(\.md)?)$")
VERSION_FILES = re.compile(r"(^|/)(pyproject\.toml|package\.json)$")
VERSION_LINE = re.compile(r'^[+-]\s*"?version"?\s*[:=]\s*"[^"]*",?\s*$')


def map_lag(repo_dir, mapped, excludes):
    """Why a repo map lags HEAD, or None when the code it describes is unchanged. Compares trees, not commit
    counts: a merge of the very branch the map was made on, release-only commits (version bumps, lock files,
    changelog) and map/status commits in a hub repo (excludes) do not make a map stale. In a hub repo only
    structure counts: an edit of an existing Markdown page (roadmap, open problems) is content, not structure."""
    if git(repo_dir, "cat-file", "-e", f"{mapped}^{{commit}}") is None:
        return "map commit unknown in this clone: fetch, or refresh the map"
    try:
        on_head = subprocess.run(["git", "-C", repo_dir, "merge-base", "--is-ancestor", mapped, "HEAD"],
                                 capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        on_head = True
    spec = ["--", "."] + excludes
    changed = []
    for ln in (git(repo_dir, "diff", "--name-status", "--no-renames", mapped, "HEAD", *spec) or "").splitlines():
        st, _, f = ln.partition("\t")
        if f and not (excludes and st == "M" and f.endswith(".md")):
            changed.append(f)
    changed = [f for f in changed if not RELEASE_ONLY_FILES.search(f)]
    version_files = [f for f in changed if VERSION_FILES.search(f)]
    if version_files:
        diff = git(repo_dir, "diff", "-U0", mapped, "HEAD", "--", *version_files) or ""
        body = [ln for ln in diff.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
        if all(VERSION_LINE.match(ln) for ln in body):
            changed = [f for f in changed if f not in version_files]
    if not changed:
        return None
    if not on_head:
        return f"map made on a commit not in HEAD history (unmerged branch?); {len(changed)} file(s) differ"
    return f"{len(changed)} file(s) changed since: " + ", ".join(changed[:3]) + (", …" if len(changed) > 3 else "")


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


def repo_spec(repo_dir):
    """The repo's spec framework on disk (same markers as angon.py spec_scan), or None."""
    if os.path.isdir(os.path.join(repo_dir, "openspec")):
        return "openspec"
    return "speckit" if os.path.isdir(os.path.join(repo_dir, ".specify")) else None


def spec_line(repo, repo_dir):
    """One line when the repo's spec setup needs attention: config drift, or active OpenSpec changes."""
    on_disk, configured = repo_spec(repo_dir), repo.get("spec") if repo.get("spec") != "none" else None
    alias = repo.get("alias") or repo["name"]
    if on_disk != configured:
        return (f"  - {alias}: has {on_disk} files but the config says spec {configured or 'none'} → set "
                f"repos[].spec (/angon-init)" if on_disk else
                f"  - {alias}: the config says spec {configured}, but the repo has no {configured} files")
    if on_disk == "openspec":
        changes = os.path.join(repo_dir, "openspec", "changes")
        active = sorted(n for n in os.listdir(changes) if n != "archive"
                        and os.path.isdir(os.path.join(changes, n))) if os.path.isdir(changes) else []
        if active:
            return f"  - {alias}: OpenSpec, active change(s): {', '.join(active)}"
    return None


def status(project_dir):
    cfg = load_json(os.path.join(project_dir, ".claude/angon.config.json")) or {}
    lines = []

    every_task = all_tasks(project_dir)
    tasks = [(n, m) for n, m in every_task if m.get("status") in ("in_progress", "blocked")]
    expected_branch = {}  # repo name -> [(task, branch)]
    if tasks:
        lines.append("Tasks in progress:")
        for name, meta in tasks:
            handoff = newest_handoff(project_dir, name)
            lines.append(f"  - {name} [{meta.get('status')}] {meta.get('title', '')}"
                         f" — branch {meta.get('branch') or '-'}, repos {', '.join(meta.get('repos', [])) or '-'}"
                         + (f"; newest handoff {handoff}" if handoff else ""))
            for r in meta.get("repos", []):
                expected_branch.setdefault(r, []).append((name, meta.get("branch")))
    else:
        lines.append("Tasks in progress: none")
    try:
        planned = queue_summary(project_dir)
    except Exception as exc:  # the queue is a convenience; never lose the rest of the status
        planned = f"Queue unavailable: {exc}"
    if planned:
        lines.append(planned)
    try:
        lines += contract_lines(project_dir, cfg)
    except Exception as exc:  # a broken registry or git must not hide the rest of the status
        lines.append(f"Contracts unavailable: {exc}")

    repo_lines, map_lines, spec_lines = [], [], []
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
        trunk = repo.get("workflow") == "trunk"
        note = "clean" if not dirty else f"{len(dirty.splitlines())} uncommitted change(s)"
        if dirty and trunk:
            note += " (trunk repo: work in progress on the base branch is normal)"
        if head is None:
            note += ", no commits yet"
        wanted = [b for _, b in expected_branch.get(repo["name"], []) + expected_branch.get(alias, []) if b]
        if wanted and branch not in wanted and not trunk:
            note += f" — ⚠ in-progress task expects branch {' or '.join(wanted)}"
        repo_lines.append(f"  - {repo['name']}: {branch}, {note}")
        spec = spec_line(repo, repo_dir)
        if spec:
            spec_lines.append(spec)

        map_path = os.path.join(project_dir, "docs/repos", f"{alias}.md")
        if head and os.path.exists(map_path):
            with open(map_path) as f:
                m = MAPPED_RE.search(f.read())
            mapped = m.group(1) if m else "-"
            if mapped == "-":
                map_lines.append(f"  - {alias}: never mapped from code (run /angon-update-repo-map {alias})")
            elif not head.startswith(mapped) and not mapped.startswith(head):
                why = map_lag(repo_dir, mapped, map_excludes(project_dir, repo_dir, cfg))
                if why:
                    map_lines.append(f"  - {alias}: map at {mapped}, HEAD {head} ({why})")
    if repo_lines:
        lines.append("Repos:")
        lines += repo_lines
    if spec_lines:
        lines.append("Specs:")
        lines += spec_lines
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
    if os.path.isdir(os.path.join(project_dir, "envs")):
        lines.append("envs/ is left over from the old env model: the values belong in each repo's gitignored .env "
                     "(the user moves them; never read them), then envs/ can go.")
    warning = version_warning()
    if warning:
        lines.append(warning)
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
