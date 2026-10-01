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
  tasks.py next [--parent 0001]   first planned task whose dependencies are all done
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


def cmd_new(args, tasks_root, project_dir):
    slug = slugify(args.slug)
    tasks_root.mkdir(exist_ok=True)
    if args.parent:
        find_task(tasks_root, args.parent)
    resolve_ids(tasks_root, args.depends_on or "")  # fail before allocating a number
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
    task_id = f"{number:04d}"
    meta = {
        "id": task_id,
        "slug": slug,
        "title": args.title or args.slug.replace("-", " ").replace("_", " "),
        "type": args.type,
        "status": args.status,
        "repos": [r for r in (args.repos or "").split(",") if r],
        # no repos (e.g. an analysis task) -> no branch
        "branch": args.branch or (f"{args.type}/{task_id}-{slug.replace('_', '-')}" if args.type and args.repos else None),
        "description": args.description or "",
        "touched": [],
        "parent": task_id_of(args.parent) if args.parent else None,
        "depends_on": resolve_ids(tasks_root, args.depends_on or ""),
        "source": args.source,
        "external_ref": args.external_ref,  # reserved for a tracker key (Jira/ADO); null for now
        "created": now(),
    }
    write_meta(d, meta)

    template = project_dir / ".claude/angon/templates/memo.md"
    if template.exists():
        memo = template.read_text()
        for key in ("id", "title", "type", "branch", "description"):
            memo = memo.replace("{" + key + "}", str(meta[key] or ""))
        memo = memo.replace("{repos}", ", ".join(meta["repos"]) or "-").replace("{created}", meta["created"][:10])
        (d / "memo.md").write_text(memo)

    build_map(tasks_root, project_dir)
    print(json.dumps({"task_dir": str(d.relative_to(project_dir)), **meta}, indent=2))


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


def cmd_next(args, tasks_root, project_dir):
    """The first planned task (lowest id) whose dependencies are all done; parent (feature) tasks are skipped."""
    metas = all_meta(tasks_root) if tasks_root.exists() else {}
    parents = {m.get("parent") for m in metas.values()}
    scope = task_id_of(args.parent) if args.parent else None
    ready, waiting = None, {}
    for tid, meta in sorted(metas.items()):
        if meta.get("status") != "planned" or tid in parents:
            continue
        if scope and meta.get("parent") != scope:
            continue
        pending = [t for t in meta.get("depends_on", []) if metas.get(t, {}).get("status") != "done"]
        if pending:
            waiting[tid] = pending
        elif ready is None:
            d = find_task(tasks_root, tid)
            ready = {"task_dir": str(d.relative_to(project_dir)), **meta}
    print(json.dumps({"next": ready, "waiting": waiting}, indent=2, ensure_ascii=False))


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
    elif args.cmd == "next":
        cmd_next(args, tasks_root, project_dir)
    elif args.cmd == "build-map":
        tasks_root.mkdir(exist_ok=True)
        missing = build_map(tasks_root, project_dir)
        print(f"tasks_map.json: {len(task_dirs(tasks_root))} tasks" +
              (f" ({len(missing)} without task.json: {', '.join(missing)})" if missing else ""))


if __name__ == "__main__":
    main()
