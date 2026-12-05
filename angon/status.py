"""SessionStart hook: print a compact project status, which Claude Code adds to the session context. On SessionEnd it
only deletes the session's heartbeat (angon.sessions.end).

Deterministic and cheap: reads config/manifest/the task store/db maps and asks git. Never fails the session.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from angon import prs, sessions
from angon.contracts import check as contracts_check
from angon.guards.tooling import UPGRADE_HINT
from angon.manifest import enabled_components
from angon.overlay import overlay_digest
from angon.patterns import pattern_lines
from angon.tasks.cleanup import layout_names
from angon.tasks import ops, team
from angon.tasks.current import standing_orders
from angon.tasks.graph import queue
from angon.tasks.team_merge import FLAG
from angon.tasks.store import all_meta, base_branch, load_config, read_meta, root_groups, root_label, task_dirs


def git(repo_dir, *args):
    try:
        out = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


# the block carries its own instruction, so CLAUDE.md only names the block (task #0139)
STATUS_HEADER = ("[angon status] Mention anything below that needs the user's attention in your first reply. "
                 "A standing order never widens a repo's git level.")
TESTED_CLAUDE_CODE =("2.1", "2.1")  # (min, max) major.minor the hooks were tested with; the release task bumps the max


def claude_code_version():
    """The installed Claude Code version ("2.1.325"), or None when `claude --version` is unreadable."""
    try:
        out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"\s*(\d+\.\d+\.\d+)", out.stdout)
    return m.group(1) if m else None


def untested_claude_code():
    """The installed Claude Code version when it is outside TESTED_CLAUDE_CODE; None inside it or when unreadable."""
    version = claude_code_version()
    if version is None:
        return None
    as_tuple = lambda v: tuple(int(x) for x in v.split(".")[:2])
    low, high = TESTED_CLAUDE_CODE
    return None if as_tuple(low) <= as_tuple(version) <= as_tuple(high) else version


def version_warning():
    version = untested_claude_code()
    if version is None:
        return None
    low, high = TESTED_CLAUDE_CODE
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


def queue_summary(project_dir, me=None):
    """The queue: the ready tasks that can start now in parallel, how many wait, how many need replanning
    (a dependency abandoned or missing), milestones to plan. `me` (a team): only my or unowned tasks run (graph.queue);
    then other developers' work follows the hint: `Also in progress: <id> (<owner>; <repos>), …` and the overlaps."""
    root = os.path.join(project_dir, "tasks")
    if not os.path.isdir(root):
        return None
    metas = all_meta(Path(root))
    cfg = load_config(Path(project_dir))
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    q = queue(metas, cfg=cfg, me=me, project_dir=project_dir)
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
    if q.get("also_in_progress"):
        lines.append("Also in progress: " + ", ".join(
            f"{o['id']} ({o['owner']}; {', '.join(alias.get(r, r) for r in o['repos']) or 'no repo'})"
            for o in q["also_in_progress"]))
    lines += q.get("overlaps", [])
    return "\n".join(lines) or None


SESSION_TIMEOUT = 10  # seconds per network call of the session-start sync (ADR 0031 decision 4)


def ago(at):
    """`just now`, `12 min ago`, `3 h ago`, `2 d ago` for an epoch time."""
    s = max(0, time.time() - at)
    return ("just now" if s < 60 else f"{int(s // 60)} min ago" if s < 3600 else f"{int(s // 3600)} h ago"
            if s < 86400 else f"{int(s // 86400)} d ago")


def team_line(project_dir, source):
    """The `Team:` line (ADR 0031, task #0265), None without the `team` key. At session start (not after /compact) the
    team repo is pulled and published first, SESSION_TIMEOUT per network call, and the derived files are rebuilt; a
    failure is a line, never an exception."""
    root = Path(project_dir)
    backend = team.backend_for(root, timeout=SESSION_TIMEOUT)
    if backend is None:
        return None
    try:
        if source != "compact":
            out = ops.sync_team(root / "tasks", root, "session start", backend=backend)
            if not out["synced"]:
                at = backend.synced_at()
                return (f"Team: offline — last sync {ago(at) if at else 'never'}, {out['unpublished']} unpublished; "
                        "nothing lost, the next sync publishes them")
        if backend.synced_by_client:  # the drive backend (task #0267): the sync above only rebuilt the derived files
            return (f"Team: drive folder {load_config(root)['team']['remote']} (synced by its client; claims are "
                    "best effort)")
        at = backend.synced_at()
        return (f"Team: synced {ago(at)}" if at else "Team: never synced") + f" ({backend.unpublished()} unpublished)"
    except Exception as exc:  # a sync problem must not hide the rest of the status
        return f"Team: sync failed — {exc}"


def conflict_lines(project_dir, every_task, mine):
    """A team's conflicts: my or unowned tasks flagged `conflict` and `notes` while notes/.conflicts/ exists (both
    cleared by `tasks.py sync --resolve`), then the task dirs that hold `.conflicts/` copies set aside by a lost claim
    or a stray write (never published; nothing to resolve)."""
    flagged = [m["id"] for _, m in every_task if m.get(FLAG) and mine(m)]
    if os.path.isdir(os.path.join(project_dir, "notes", ".conflicts")):
        flagged.append("notes")
    out = [f"Conflicts: {', '.join(flagged)} — tasks.py sync --resolve <id|notes>"] if flagged else []
    aside = [f"tasks/{n}/.conflicts/" for n, m in every_task
             if m.get("id") not in flagged and os.path.isdir(os.path.join(project_dir, "tasks", n, ".conflicts"))]
    if aside:
        out.append("Set aside (local copies, never published; compare, then delete by hand): " + ", ".join(aside))
    return out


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


def retarget_lines(project_dir):
    """Open PRs the HUD's PR cache flags `retarget` (task #0108); reads the cache only (no gh), nothing when stale."""
    rows = [f"  - {repo} #{pr.get('number')} {pr.get('url')} (base {pr.get('base')})"
            for repo, repo_prs in prs.read(project_dir).items() if isinstance(repo_prs, list)
            for pr in repo_prs if isinstance(pr, dict) and pr.get("status") == "retarget"]
    head = "PRs to retarget (base branch merged or closed; `gh pr edit <n> --base <base branch>`):"
    return [head] + rows if rows else []


MAX_ORDER_LINES = 10


def standing_order_lines(project_dir):
    """`## Standing orders` of each in-progress milestone memo, verbatim, at most MAX_ORDER_LINES lines each (Y9)."""
    out = []
    for meta, name, lines in standing_orders(Path(project_dir) / "tasks"):
        memo = f"tasks/{name}/memo.md"
        out.append(f"Standing orders (milestone {meta.get('id')} {meta.get('title', '')}, {memo}):")
        out += [f"  {line}" for line in lines[:MAX_ORDER_LINES]]
        if len(lines) > MAX_ORDER_LINES:
            out.append(f"  … ({len(lines) - MAX_ORDER_LINES} more lines in {memo})")
    return out


def stale_reasons(project_dir, manifest):
    """Why the instance no longer matches its sources: the tooling moved (its commit, or its VERSION for a release
    archive), the config or angon_local/ changed since the last render ([] when it matches)."""
    stale = []
    tooling_root = manifest.get("tooling_root")
    rendered = manifest.get("tooling_commit")
    if tooling_root and rendered:
        now = git(tooling_root, "rev-parse", "--short", "HEAD")
        if now and now != rendered:
            n = git(tooling_root, "rev-list", "--count", f"{rendered}..HEAD")
            stale.append(f"angon_tooling moved {rendered} → {now}" + (f" ({n} commit(s))" if n else ""))
    elif tooling_root and manifest.get("tooling_version"):  # a release archive: no commit, the version tells
        path = os.path.join(tooling_root, "VERSION")
        now = open(path).read().strip() if os.path.isfile(path) else None
        if now and now != manifest["tooling_version"]:
            stale.append(f"angon_tooling {manifest['tooling_version']} → {now}")
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json"), "rb") as f:
            if manifest.get("config_sha256") and hashlib.sha256(f.read()).hexdigest() != manifest["config_sha256"]:
                stale.append("angon.config.json changed since the last render")
    except OSError:
        pass
    local = os.path.join(project_dir, "angon_local")
    if "local_overlay_sha256" in manifest and overlay_digest(local) != manifest["local_overlay_sha256"]:
        stale.append("angon_local/ changed since the last render")
    return stale


def stale_line(manifest, stale):
    """The stale-instance line; for a git checkout of angon_tooling it also names `angon.py upgrade`."""
    line = ("Tooling instance is stale: " + "; ".join(stale) +
            " → run `python3 angon_tooling/scripts/angon.py render`, then restart the session.")
    return line + " " + UPGRADE_HINT if manifest.get("tooling_commit") else line


def slot_lines(project_dir, label, slots):
    """One line per task worktree slot of a git root (ADR 0029): its branch and dirty state, a warning when it is
    not on the task's branch, MISSING when its dir is gone."""
    out = []
    for name, expected, slot in slots:
        path = os.path.join(project_dir, slot)
        if not os.path.isdir(path):
            out.append(f"  - {label} slot {slot} (task {name}): MISSING (no worktree at {slot}/)")
            continue
        branch = git(path, "branch", "--show-current") or "(detached)"
        dirty = git(path, "status", "--porcelain")
        note = "clean" if not dirty else f"{len(dirty.splitlines())} uncommitted change(s)"
        if expected and branch != expected:
            note += f" — ⚠ in-progress task expects branch {expected}"
        out.append(f"  - {label} slot {slot} (task {name}): {branch}, {note}")
    return out


def unlisted_repo_lines(project_dir, cfg, manifest):
    """One line per dir directly in project_dir with its own .git (dir or file) that is not part of the layout
    (layout_names): a file check per dir, no git call (task #0240)."""
    keep = layout_names(cfg, manifest)
    names = sorted(e.name for e in os.scandir(project_dir) if e.is_dir() and not e.name.startswith(".")
                   and e.name not in keep and os.path.exists(os.path.join(e.path, ".git")))
    return [f"Unlisted repo {n}/: a git repo in project_dir the config does not list → ask the user whether to add it "
            f"to the config (config draft → apply-config → render, .claude/rules/angon-tooling.md); if not, add {n} "
            f"to layout.keep_in_project_dir so it is not reported again." for n in names]


def status(project_dir, session_id=None, source=None):
    cfg = load_json(os.path.join(project_dir, ".claude/angon.config.json")) or {}
    manifest = load_json(os.path.join(project_dir, ".claude/angon/manifest.json")) or {}
    lines = []

    synced = team_line(project_dir, source)  # first: the rest reads the pulled state
    me = None
    if synced:
        lines.append(synced)
        try:
            me = team.me(Path(project_dir))
        except Exception:  # no user.email: the Team line says so; every task counts as mine
            pass
    mine = lambda m: me is None or not m.get("owner") or m["owner"] == me  # other owners' tasks: queue_summary

    every_task = all_tasks(project_dir)
    tasks = [(n, m) for n, m in every_task if m.get("status") in ("in_progress", "blocked") and mine(m)]
    expected_branch = {}  # repo name -> [(task, branch, git roots the task has a slot on)]
    slots = {}  # git root -> [(task, branch, slot)]
    if tasks:
        lines.append("Tasks in progress:")
        for name, meta in tasks:
            handoff = newest_handoff(project_dir, name)
            lines.append(f"  - {name} [{meta.get('status')}] {meta.get('title', '')}"
                         f" — branch {meta.get('branch') or '-'}, repos {', '.join(meta.get('repos', [])) or '-'}"
                         + (f"; newest handoff {handoff}" if handoff else ""))
            slotted = meta.get("worktree") or {}  # {git root: slot}: those roots are read in the slot (ADR 0029)
            for root, slot in slotted.items():
                slots.setdefault(root, []).append((name, meta.get("branch"), slot))
            for r in meta.get("repos", []):
                expected_branch.setdefault(r, []).append((name, meta.get("branch"), set(slotted)))
    else:
        lines.append("Tasks in progress: none")
    try:
        planned = queue_summary(project_dir, me)
    except Exception as exc:  # the queue is a convenience; never lose the rest of the status
        planned = f"Queue unavailable: {exc}"
    if planned:
        lines.append(planned)
    if synced:
        lines += conflict_lines(project_dir, every_task, mine)
    lines += standing_order_lines(project_dir)
    sessions.touch(project_dir, session_id)
    other = sessions.warning(project_dir, session_id) if session_id and source != "clear" else None  # no id: cannot tell ours from others; after /clear: our old id
    if other:
        lines.append(other)
    try:
        lines += contract_lines(project_dir, cfg)
    except Exception as exc:  # a broken registry or git must not hide the rest of the status
        lines.append(f"Contracts unavailable: {exc}")
    if "patterns" in enabled_components(project_dir) and source in (None, "startup"):  # not again after /compact
        try:
            lines += pattern_lines(project_dir)
        except Exception as exc:  # a broken decisions file must not hide the rest of the status (ADR 0025)
            lines.append(f"Patterns unavailable: {exc}")

    repo_lines, spec_lines = [], []
    for root, group in root_groups(project_dir, cfg.get("repos", [])):  # monorepo parts: one line (ADR 0026)
        repo, path, repo_dir = group[0], root, os.path.join(project_dir, root)
        label = root_label(root, group)
        if not os.path.isdir(os.path.join(repo_dir, ".git")):
            repo_lines.append(f"  - {label}: MISSING (not a git repo at {path}/)")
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
        wanted = [b for r in group for _, b, slotted in expected_branch.get(r["name"], [])
                  + expected_branch.get(r.get("alias") or r["name"], []) if b and root not in slotted]
        if wanted and branch not in wanted and not trunk:
            note += f" — ⚠ in-progress task expects branch {' or '.join(dict.fromkeys(wanted))}"
        elif repo.get("worktrees") and head and branch != base_branch(cfg, repo["name"]):  # ADR 0029 decision 3
            base = base_branch(cfg, repo["name"])
            note += (f" — ⚠ main checkout of a worktree root is off its base {base} (tasks work in worktrees/; "
                     f"git -C {root} checkout {base})")
        repo_lines.append(f"  - {label}: {branch}, {note}")
        repo_lines += slot_lines(project_dir, label, slots.get(root, []))
        for r in group:
            spec = spec_line(r, os.path.join(project_dir, r.get("path", r["name"])))
            if spec:
                spec_lines.append(spec)
    if repo_lines:
        lines.append("Repos:")
        lines += repo_lines
    lines += unlisted_repo_lines(project_dir, cfg, manifest)
    lines += retarget_lines(project_dir)
    if spec_lines:
        lines.append("Specs:")
        lines += spec_lines
    map_lines = db_map_lines(project_dir, cfg) if "db" in enabled_components(project_dir) else []
    if map_lines:
        lines.append("Stale maps:")
        lines += map_lines

    stale = stale_reasons(project_dir, manifest)
    if os.path.isdir(os.path.join(project_dir, "envs")):
        lines.append("envs/ is left over from the old env model: the values belong in each repo's gitignored .env "
                     "(the user moves them; never read them), then envs/ can go.")
    warning = version_warning()
    if warning:
        lines.append(warning)
    if stale:
        lines.append(stale_line(manifest, stale))
    return STATUS_HEADER + "\n" + "\n".join(lines)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    if event.get("hook_event_name") == "SessionEnd":
        sessions.end(project_dir, event.get("session_id"))
        return
    try:
        print(status(project_dir, event.get("session_id"), event.get("source")))
    except Exception as exc:  # a status hook must never break session start
        print(f"[angon status] unavailable: {exc}")

