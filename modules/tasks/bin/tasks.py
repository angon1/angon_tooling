#!/usr/bin/env python3
"""Task bookkeeping for an angon project_dir.

Each task lives in tasks/NNNN_slug/ and owns a task.json. tasks/tasks_map.json is GENERATED from all
task.json files (build-map) — never edit it by hand. Stdlib only.

  tasks.py new --slug add-login --title "Add login" --type feature --repos api,web [--description ...]
  tasks.py update 0002 [--status done] [--touch api/src/auth.py ...] [--description ...] [--branch ...]
  tasks.py show 0002
  tasks.py list
  tasks.py build-map
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

STATUSES = ("planned", "in_progress", "blocked", "done", "abandoned")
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


def find_task(tasks_root, task_id):
    task_id = task_id.split("_")[0].zfill(4)
    for d in task_dirs(tasks_root):
        if d.name.startswith(task_id + "_"):
            return d
    die(f"task {task_id} not found in {tasks_root}")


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
        "status": "in_progress",
        "repos": [r for r in (args.repos or "").split(",") if r],
        # no repos (e.g. an analysis task) -> no branch
        "branch": args.branch or (f"{args.type}/{task_id}-{slug.replace('_', '-')}" if args.type and args.repos else None),
        "description": args.description or "",
        "touched": [],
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
            "updated": meta.get("updated"),
        }
    # write-then-rename so a concurrent reader never sees a half-written map
    tmp = tasks_root / f".tasks_map.json.{os.getpid()}"
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(tasks_root / "tasks_map.json")
    return missing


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

    u = sub.add_parser("update")
    u.add_argument("task", help="task id (e.g. 0002 or 2)")
    u.add_argument("--status", choices=STATUSES)
    u.add_argument("--title")
    u.add_argument("--description")
    u.add_argument("--branch")
    u.add_argument("--repos", help="comma-separated, merged into the existing list")
    u.add_argument("--touch", nargs="+", help="paths/areas changed by this task (appended)")

    s = sub.add_parser("show")
    s.add_argument("task")
    sub.add_parser("list")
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
            print(f"{d.name:40} {m.get('status', '?'):12} {m.get('title', '')}")
    elif args.cmd == "build-map":
        tasks_root.mkdir(exist_ok=True)
        missing = build_map(tasks_root, project_dir)
        print(f"tasks_map.json: {len(task_dirs(tasks_root))} tasks" +
              (f" ({len(missing)} without task.json: {', '.join(missing)})" if missing else ""))


if __name__ == "__main__":
    main()
