#!/usr/bin/env python3
"""Task bookkeeping for an angon project_dir.

Each task lives in tasks/NNNN_slug/ and owns a task.json. tasks/tasks_map.json is GENERATED from all
task.json files (build-map) — never edit it by hand. Stdlib only.

  tasks.py new --slug add-login --title "Add login" --type feature --repos api,web [--description ...]
               [--status planned] [--parent 0001] [--depends-on 0002,0003] [--source materials]
               [--external-ref PROJ-12]
  tasks.py update 0002 [--status done] [--touch api/src/auth.py ...] [--description ...] [--branch ...]
                       [--parent 0001] [--depends-on 0002,0003] [--external-ref PROJ-12]
  tasks.py show 0002
  tasks.py list
  tasks.py new-batch plan.json    a parent feature task + planned children in one call (angon-plan-tasks):
           {"source": "materials", "parent": {"slug": ..., "title": ..., "description": ...},
            "tasks": [{"ref": 1, "slug": ..., "title": ..., "type": "feature", "repos": ["api"],
                       "depends_on": [<earlier ref> | "<existing id>"], "description": ...,
                       "goal": ..., "acceptance": [...], "context": [...], "external_ref": ...}]}
           ("parent_id": "0007" instead of "parent" adds children to an existing task)
  tasks.py next [--parent 0001]   first planned work task whose dependencies (own + ancestors') are done,
                                  plus every ready task (ready), what the rest wait on (waiting), and
                                  ready milestones that have no tasks yet (needs_planning)
Planning hierarchy (all in tasks/): roadmap -> milestone -> tasks (blueprint, angon-plan-tasks --roadmap), or
story/feature parent -> tasks (one big story). roadmap/milestone are plan containers, never "next".
  tasks.py build-map

Planned tasks (from angon-plan-tasks) are started by setting --status in_progress.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

STATUSES = ("planned", "in_progress", "blocked", "done", "abandoned")
NEW_STATUSES = ("planned", "in_progress")
PLANNING_TYPES = ("roadmap", "milestone")  # plan containers: never worked on directly, no repos, no branch
SOURCES = ("chat", "materials", "tracker")  # where the task came from; "tracker" pairs with external_ref
TASK_DIR_RE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)$")
SUBDIRS = ("scripts", "logs", "tmp")


def die(msg):
    print(f"tasks: error: {msg}", file=sys.stderr)
    sys.exit(1)


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def default_project_dir():
    # .claude/angon/bin/tasks.py -> project_dir
    return Path(os.path.abspath(__file__)).parents[3]


def task_dirs(tasks_root):
    return sorted(p for p in tasks_root.iterdir() if p.is_dir() and TASK_DIR_RE.match(p.name))


def task_id_of(text):
    task_id = text.strip().split("_")[0]
    if not task_id.isdigit():
        die(f"invalid task id {text!r}")
    return task_id.zfill(4)


def find_task(tasks_root, task_id):
    task_id = task_id_of(task_id)
    for d in task_dirs(tasks_root):
        if d.name.startswith(task_id + "_"):
            return d
    die(f"task {task_id} not found in {tasks_root}")


def all_meta(tasks_root):
    """{id: meta} for every task dir with a readable task.json."""
    out = {}
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if meta is not None:
            out[d.name[:4]] = meta
    return out


def resolve_ids(tasks_root, csv):
    """Comma-separated task ids -> sorted, normalized, existing ids."""
    ids = sorted({task_id_of(t) for t in csv.split(",") if t.strip()})
    for t in ids:
        find_task(tasks_root, t)
    return ids


def check_links(tasks_root, task_id, parent, depends_on):
    if parent == task_id or task_id in depends_on:
        die(f"task {task_id} cannot be its own parent or dependency")
    metas = all_meta(tasks_root)
    # dependency cycle: walk depends_on from each new dependency; reaching task_id again is a cycle
    stack, seen = list(depends_on), set()
    while stack:
        t = stack.pop()
        if t == task_id:
            die(f"dependency cycle: {task_id} would (indirectly) depend on itself")
        if t not in seen:
            seen.add(t)
            stack.extend(metas.get(t, {}).get("depends_on", []))


def read_meta(d):
    path = d / "task.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):  # missing, or mid-creation by another session
        return None


def write_meta(d, meta):
    meta["updated"] = now()
    # write-then-rename: a concurrent build-map never reads a half-written task.json
    tmp = d / f".task.json.{os.getpid()}"
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(d / "task.json")


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not slug:
        die(f"cannot derive a slug from {text!r}")
    return slug[:48]


ACCEPTANCE_HINT = "<!-- testable: behavior, tests that must pass, commands to run -->"
CONTEXT_HINT = "<!-- relevant repos/files; what you learned before changing anything -->"


def allocate_dir(tasks_root, slug):
    # Atomic allocation: the NUMBER is reserved via mkdir of tasks/.ids/NNNN (fails if another session took it),
    # so two sessions can never get the same number even with different slugs.
    ids = tasks_root / ".ids"
    ids.mkdir(exist_ok=True)
    for _ in range(100):
        used = [int(TASK_DIR_RE.match(d.name).group(1)) for d in task_dirs(tasks_root)]
        used += [int(p.name) for p in ids.iterdir() if p.name.isdigit()]
        number = (max(used) + 1) if used else 1
        try:
            (ids / f"{number:04d}").mkdir()
            break
        except FileExistsError:
            continue
    else:
        die("could not allocate a task number")
    d = tasks_root / f"{number:04d}_{slug}"
    d.mkdir()
    for sub in SUBDIRS:
        (d / sub).mkdir()
    return d, f"{number:04d}"


def create_task(tasks_root, project_dir, spec):
    """spec: slug, title, type, status, repos (list), branch, description, parent, depends_on (normalized ids),
    source, external_ref, and optionally goal / acceptance / context for the memo."""
    slug = slugify(spec["slug"])
    d, task_id = allocate_dir(tasks_root, slug)
    typ, repos = spec.get("type"), spec.get("repos") or []
    meta = {
        "id": task_id,
        "slug": slug,
        "title": spec.get("title") or spec["slug"].replace("-", " ").replace("_", " "),
        "type": typ,
        "status": spec.get("status") or "in_progress",
        "repos": repos,
        # no repos (e.g. an analysis task) -> no branch
        "branch": spec.get("branch") or (f"{typ}/{task_id}-{slug.replace('_', '-')}" if typ and repos else None),
        "description": spec.get("description") or "",
        "touched": [],
        "parent": spec.get("parent"),
        "depends_on": spec.get("depends_on") or [],
        "source": spec.get("source") or "chat",
        "external_ref": spec.get("external_ref"),  # reserved for a tracker key (Jira/ADO); null for now
        "created": now(),
    }
    write_meta(d, meta)

    template = project_dir / ".claude/angon/templates/memo.md"
    if template.exists():
        memo = template.read_text()
        for key in ("id", "title", "type", "branch", "description"):
            memo = memo.replace("{" + key + "}", str(meta[key] or ""))
        memo = memo.replace("{repos}", ", ".join(meta["repos"]) or "-").replace("{created}", meta["created"][:10])
        if spec.get("goal"):
            goal = "\n\n".join(x for x in (meta["description"], spec["goal"].strip()) if x)
            memo = memo.replace("## Goal\n" + meta["description"], "## Goal\n" + goal, 1)
        bullets = lambda items: "\n".join(f"- {i}" for i in items)
        if spec.get("acceptance"):
            memo = memo.replace(ACCEPTANCE_HINT, bullets(spec["acceptance"]), 1)
        if spec.get("context"):
            memo = memo.replace(CONTEXT_HINT, bullets(spec["context"]), 1)
        (d / "memo.md").write_text(memo)
    return d, meta


def cmd_new(args, tasks_root, project_dir):
    tasks_root.mkdir(exist_ok=True)
    if args.parent:
        find_task(tasks_root, args.parent)
    depends_on = resolve_ids(tasks_root, args.depends_on or "")  # fail before allocating a number
    if args.type in PLANNING_TYPES and args.repos:
        die(f"a {args.type} is a plan container: it has no repos (its tasks do)")
    d, meta = create_task(tasks_root, project_dir, {
        "slug": args.slug, "title": args.title, "type": args.type, "status": args.status,
        "repos": [r for r in (args.repos or "").split(",") if r], "branch": args.branch,
        "description": args.description, "parent": task_id_of(args.parent) if args.parent else None,
        "depends_on": depends_on, "source": args.source, "external_ref": args.external_ref})
    build_map(tasks_root, project_dir)
    print(json.dumps({"task_dir": str(d.relative_to(project_dir)), **meta}, indent=2))


BATCH_KEYS = {"ref", "slug", "title", "type", "repos", "depends_on", "description", "goal", "acceptance",
              "context", "external_ref"}


def cmd_new_batch(args, tasks_root, project_dir):
    """Create a planned feature: an optional parent plus children, from one JSON file, validated up front."""
    try:
        plan = json.loads(Path(args.file).read_text())
    except (OSError, ValueError) as exc:
        die(f"cannot read {args.file}: {exc}")
    tasks_root.mkdir(exist_ok=True)
    source = plan.get("source", "chat")
    if source not in SOURCES:
        die(f"source must be one of {SOURCES}")
    children = plan.get("tasks") or die("the plan has no 'tasks'")
    refs = set()
    for i, t in enumerate(children):
        where = f"tasks[{i}]"
        unknown = set(t) - BATCH_KEYS
        if unknown:
            die(f"{where}: unknown keys {sorted(unknown)} (allowed: {sorted(BATCH_KEYS)})")
        if not t.get("slug") or "ref" not in t:
            die(f"{where}: 'ref' (a local number) and 'slug' are required")
        if t["ref"] in refs:
            die(f"{where}: duplicate ref {t['ref']}")
        for dep in t.get("depends_on", []):
            if isinstance(dep, int):
                if dep not in refs:
                    die(f"{where}: depends_on ref {dep} must be an earlier task in the list")
            else:
                find_task(tasks_root, str(dep))  # an existing task id
        if t.get("type") in PLANNING_TYPES and t.get("repos"):
            die(f"{where}: a {t['type']} is a plan container: it has no repos (its tasks do)")
        if not isinstance(t.get("repos", []), list) or not isinstance(t.get("acceptance", []), list):
            die(f"{where}: 'repos' and 'acceptance' must be lists")
        refs.add(t["ref"])
    parent_id = None
    if plan.get("parent"):
        p = plan["parent"]
        if set(p) - BATCH_KEYS - {"status"} or not p.get("slug"):
            die("parent: needs a 'slug'; allowed keys: slug, title, type, description, goal, context, external_ref")
        parent_dir, pmeta = create_task(tasks_root, project_dir, {**p, "type": p.get("type", "feature"), "repos": [],
                                                                   "status": "planned", "source": source})
        parent_id = pmeta["id"]
    elif plan.get("parent_id"):
        parent_dir = find_task(tasks_root, str(plan["parent_id"]))
        parent_id = task_id_of(parent_dir.name)
    ids, rows = {}, []
    for t in children:
        deps = sorted({ids[d] if isinstance(d, int) else task_id_of(str(d)) for d in t.get("depends_on", [])})
        d, meta = create_task(tasks_root, project_dir, {**t, "status": "planned", "parent": parent_id,
                                                         "depends_on": deps, "source": source})
        ids[t["ref"]] = meta["id"]
        rows.append({"ref": t["ref"], "id": meta["id"], "task_dir": str(d.relative_to(project_dir)),
                     "title": meta["title"], "branch": meta["branch"], "depends_on": deps})
    build_map(tasks_root, project_dir)
    result = {"parent": parent_id, "tasks": rows}
    if parent_id:  # keep the input next to plan.md, with the real ids; a later batch never overwrites an earlier one
        out, n = parent_dir / "plan.json", 1
        while out.exists():
            n += 1
            out = parent_dir / f"plan_{n}.json"
        out.write_text(json.dumps({**plan, "created": result}, indent=2, ensure_ascii=False) + "\n")
        result["plan_file"] = str(out.relative_to(project_dir))
    print(json.dumps(result, indent=2, ensure_ascii=False))


def cmd_update(args, tasks_root, project_dir):
    d = find_task(tasks_root, args.task)
    meta = read_meta(d) or die(f"{d}/task.json missing")
    if args.status:
        meta["status"] = args.status
    if args.description is not None:
        meta["description"] = args.description
    if args.title:
        meta["title"] = args.title
    if args.branch:
        meta["branch"] = args.branch
    if args.repos:
        meta["repos"] = sorted(set(meta.get("repos", [])) | set(r for r in args.repos.split(",") if r))
    if args.parent is not None:
        meta["parent"] = task_id_of(args.parent) if args.parent else None
        if meta["parent"]:
            find_task(tasks_root, meta["parent"])
    if args.depends_on is not None:
        meta["depends_on"] = resolve_ids(tasks_root, args.depends_on)
    if args.external_ref is not None:
        meta["external_ref"] = args.external_ref or None
    check_links(tasks_root, meta["id"], meta.get("parent"), meta.get("depends_on", []))
    for t in args.touch or []:
        if t not in meta["touched"]:
            meta["touched"].append(t)
    write_meta(d, meta)
    build_map(tasks_root, project_dir)
    print(json.dumps(meta, indent=2))


def build_map(tasks_root, project_dir):
    out, missing = {}, []
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if meta is None:
            missing.append(d.name)
            out[d.name] = {"task_dir": str(d.relative_to(project_dir)), "description": "(no task.json)"}
            continue
        out[d.name] = {
            "task_dir": str(d.relative_to(project_dir)),
            "title": meta.get("title"),
            "type": meta.get("type"),
            "status": meta.get("status"),
            "description": meta.get("description"),
            "repos": meta.get("repos", []),
            "branch": meta.get("branch"),
            "touched": meta.get("touched", []),
            "parent": meta.get("parent"),
            "depends_on": meta.get("depends_on", []),
            "source": meta.get("source"),
            "external_ref": meta.get("external_ref"),
            "updated": meta.get("updated"),
        }
    # write-then-rename so a concurrent reader never sees a half-written map
    tmp = tasks_root / f".tasks_map.json.{os.getpid()}"
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(tasks_root / "tasks_map.json")
    return missing


def ancestors(metas, tid):
    out, seen = [], set()
    parent = metas.get(tid, {}).get("parent")
    while parent and parent not in seen:
        seen.add(parent)
        out.append(parent)
        parent = metas.get(parent, {}).get("parent")
    return out


def pending_deps(metas, tid):
    """Unfinished dependencies of a task, including those of its ancestors (a task under milestone M2 waits
    for whatever M2 waits for)."""
    deps = []
    for t in [tid] + ancestors(metas, tid):
        deps += [d for d in metas.get(t, {}).get("depends_on", []) if metas.get(d, {}).get("status") != "done"]
    return sorted(set(deps))


def cmd_next(args, tasks_root, project_dir):
    """The first planned work task (lowest id) whose dependencies (own + ancestors') are done. Parents and
    planning items (roadmap, milestone) are never 'next'; a ready milestone without tasks is reported in
    needs_planning instead."""
    metas = all_meta(tasks_root) if tasks_root.exists() else {}
    parents = {m.get("parent") for m in metas.values()}
    scope = task_id_of(args.parent) if args.parent else None
    ready, waiting, needs_planning, all_ready = None, {}, [], []
    for tid, meta in sorted(metas.items()):
        if meta.get("status") != "planned":
            continue
        if scope and scope not in ancestors(metas, tid):
            continue
        pending = pending_deps(metas, tid)
        if meta.get("type") in PLANNING_TYPES or tid in parents:
            if meta.get("type") == "milestone" and tid not in parents and not pending:
                needs_planning.append({"id": tid, "title": meta.get("title")})
            continue
        if pending:
            waiting[tid] = pending
            continue
        all_ready.append({"id": tid, "title": meta.get("title"), "repos": meta.get("repos", [])})
        if ready is None:
            d = find_task(tasks_root, tid)
            ready = {"task_dir": str(d.relative_to(project_dir)), **meta}
    # ready: everything startable now — tasks in different repos can run in parallel sessions
    print(json.dumps({"next": ready, "ready": all_ready, "waiting": waiting, "needs_planning": needs_planning},
                     indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(prog="tasks", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(default_project_dir()))
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new")
    n.add_argument("--slug", required=True)
    n.add_argument("--title")
    n.add_argument("--type")
    n.add_argument("--repos", help="comma-separated repo names")
    n.add_argument("--branch", help="override the derived branch name")
    n.add_argument("--description")
    n.add_argument("--status", choices=NEW_STATUSES, default="in_progress")
    n.add_argument("--parent", help="id of the parent (feature) task")
    n.add_argument("--depends-on", help="comma-separated ids of tasks that must be done first")
    n.add_argument("--source", choices=SOURCES, default="chat")
    n.add_argument("--external-ref", help="tracker key (e.g. a Jira/ADO id)")

    u = sub.add_parser("update")
    u.add_argument("task", help="task id (e.g. 0002 or 2)")
    u.add_argument("--status", choices=STATUSES)
    u.add_argument("--title")
    u.add_argument("--description")
    u.add_argument("--branch")
    u.add_argument("--repos", help="comma-separated, merged into the existing list")
    u.add_argument("--touch", nargs="+", help="paths/areas changed by this task (appended)")
    u.add_argument("--parent", help="parent task id ('' clears it)")
    u.add_argument("--depends-on", help="comma-separated ids, replaces the list ('' clears it)")
    u.add_argument("--external-ref", help="tracker key ('' clears it)")

    s = sub.add_parser("show")
    s.add_argument("task")
    sub.add_parser("list")
    b = sub.add_parser("new-batch")
    b.add_argument("file", help="plan JSON (see the module docstring)")
    x = sub.add_parser("next")
    x.add_argument("--parent", help="only children of this task")
    sub.add_parser("build-map")

    args = ap.parse_args()
    project_dir = Path(args.project_dir).resolve()
    tasks_root = project_dir / "tasks"

    if args.cmd == "new":
        cmd_new(args, tasks_root, project_dir)
    elif args.cmd == "update":
        cmd_update(args, tasks_root, project_dir)
    elif args.cmd == "show":
        d = find_task(tasks_root, args.task)
        print(json.dumps({"task_dir": str(d.relative_to(project_dir)), **(read_meta(d) or {})}, indent=2))
    elif args.cmd == "list":
        if not tasks_root.exists():
            return
        for d in task_dirs(tasks_root):
            m = read_meta(d) or {}
            deps = m.get("depends_on") or []
            print(f"{d.name:40} {m.get('status', '?'):12} {m.get('title', '')}"
                  + (f"  (after {', '.join(deps)})" if deps else ""))
    elif args.cmd == "new-batch":
        cmd_new_batch(args, tasks_root, project_dir)
    elif args.cmd == "next":
        cmd_next(args, tasks_root, project_dir)
    elif args.cmd == "build-map":
        tasks_root.mkdir(exist_ok=True)
        missing = build_map(tasks_root, project_dir)
        print(f"tasks_map.json: {len(task_dirs(tasks_root))} tasks" +
              (f" ({len(missing)} without task.json: {', '.join(missing)})" if missing else ""))


if __name__ == "__main__":
    main()
