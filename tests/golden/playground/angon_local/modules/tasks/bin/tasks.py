#!/usr/bin/env python3
"""Task bookkeeping for an angon project_dir.

Each task lives in tasks/NNNN_slug/ and owns a task.json. tasks/tasks_map.json is GENERATED from all
task.json files (build-map) — never edit it by hand. Stdlib only.

  tasks.py new --slug add-login --title "Add login" --type feature --repos api,web [--description ...]
               [--status planned|idea] [--parent 0001] [--depends-on 0002,0003] [--source materials]
               [--external-ref PROJ-12] [--insert-before 0012]
           (--insert-before: the new task takes 0012's place in the chain — it inherits 0012's depends_on
            unless given, and 0012 then depends on the new task instead of the dependencies it carries;
            e.g. a milestone inserted into a roadmap)
  tasks.py update 0002 [--status done] [--touch api/src/auth.py,web/x.py ... (repeatable)] [--description ...] [--branch ...]
                       [--repos api,web | --repos ""] [--parent 0001] [--depends-on 0002,0003] [--external-ref PROJ-12]
           (--repos replaces the list; the branch is derived when it needs one, cleared when it does not;
            closing a task (done/abandoned) also reports a parent whose children (ideas aside) are all finished,
            the queue, and `replan`: tasks whose dependency is abandoned or missing;
            --status in_progress also starts planned ancestors, listed in containers_started; idea/blocked
            ancestors stay as they are and are listed in containers_not_started)
  tasks.py show 0002
  tasks.py list
  tasks.py new-batch plan.json    a parent feature task + planned children in one call (angon-plan-tasks):
           {"source": "materials", "parent": {"slug": ..., "title": ..., "description": ...},
            "tasks": [{"ref": 1, "slug": ..., "title": ..., "type": "feature", "repos": ["api"],
                       "depends_on": [<earlier ref> | "<existing id>"], "description": ...,
                       "goal": ..., "acceptance": [...], "context": [...], "external_ref": ...}]}
           ("parent_id": "0007" instead of "parent" adds children to an existing task)
           Contract: ref is an int; depends_on is a list of ints (earlier refs) and 4-digit strings (existing
           ids, "0007"; "7" is rejected); type (optional, no branch without it) is one of conventions.task_types
           or roadmap/milestone. The whole plan is validated before the first task is created.
  tasks.py stats [--as-of DATE|DATETIME] [--json]
                                  read-only process and outcome metrics (closed/code tasks, tests in memo, plan,
                                  decisions, user decisions with a quote, fix within 14 days, feedback per 10 tasks)
                                  from tasks/ and notes/angon_feedback.md; a date alone means end of that day;
                                  a task is closed at its `closed` timestamp (set by update --status done; `updated`
                                  for older tasks)
Writers (new, new-batch, update) hold an exclusive lock on tasks/.lock (fcntl, POSIX only).
  tasks.py next [--parent 0001]   first planned work task whose dependencies (own + ancestors') are done,
                                  plus every ready task with a one-line reason (ready), the ready tasks that can
                                  run in parallel (parallel: no shared repo), what the rest wait on (waiting),
                                  ready milestones that have no tasks yet (needs_planning), and unfinished tasks
                                  with an abandoned or missing dependency (replan: remove or repoint it)
Planning hierarchy (all in tasks/): roadmap -> milestone -> tasks (blueprint, angon-plan-tasks --roadmap), or
story/feature parent -> tasks (one big story). roadmap/milestone are plan containers, never "next".
  tasks.py build-map             tasks/tasks_map.json + the human-readable status page (layout.status_page,
                                  default tasks/STATUS.md)
  tasks.py cleanup [--delete PATH ...]
                                  list project_dir cleanup candidates; --delete removes the listed ones (paths as
                                  listed; any non-candidate refuses the whole call, nothing is deleted)
Repos are validated against .claude/angon.config.json (an alias is stored as the repo name). A repo with
"workflow": "trunk" gets no task branch.

Planned tasks (from angon-plan-tasks) are started by setting --status in_progress (planned parents follow).
An idea (--status idea) is a suggestion that is not decided or needs planning first: listed in `next` (ideas),
never started from there; `update --status planned` turns it into work.
"""
import argparse
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import sys
from pathlib import Path

# idea: suggested, not decided or not planned enough to start (never "next"; `update --status planned` makes it work)
STATUSES = ("idea", "planned", "in_progress", "blocked", "done", "abandoned")
NEW_STATUSES = ("idea", "planned", "in_progress")
PLANNING_TYPES = ("roadmap", "milestone")  # plan containers: never worked on directly, no repos, no branch
SOURCES = ("chat", "materials", "tracker")  # where the task came from; "tracker" pairs with external_ref
TASK_DIR_RE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)$")
SUBDIRS = ("scripts", "logs", "tmp")
FINISHED = ("done", "abandoned")
ICON = {"done": "✅", "in_progress": "🔄", "planned": "⬜", "idea": "💡", "blocked": "⛔", "abandoned": "✖"}
DEFAULT_TASK_TYPES = ("feature", "bugfix", "hotfix", "analysis")  # conventions.task_types overrides it
CONFIG_REL = Path(".claude/angon.config.json")
DEFAULT_STATUS_PAGE = "tasks/STATUS.md"


def die(msg):
    print(f"tasks: error: {msg}", file=sys.stderr)
    sys.exit(1)


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def default_project_dir():
    # .claude/angon/bin/tasks.py -> project_dir
    return Path(os.path.abspath(__file__)).parents[3]


def load_config(project_dir):
    try:
        return json.loads((project_dir / CONFIG_REL).read_text())
    except (OSError, ValueError):
        return {}


def repo_names(cfg):
    """{name or alias: repo name} from the config ({} without a config: repos are then taken as given)."""
    out = {}
    for r in cfg.get("repos", []):
        out[r["name"]] = r["name"]
        out[r.get("alias") or r["name"]] = r["name"]
    return out


def normalize_repos(cfg, repos):
    known = repo_names(cfg)
    if not known:
        return list(dict.fromkeys(repos))
    unknown = [r for r in repos if r not in known]
    if unknown:
        die(f"unknown repo(s) {unknown} (repos: {', '.join(sorted(set(known.values())))}; aliases work too)")
    return list(dict.fromkeys(known[r] for r in repos))


def task_types(cfg):
    """Allowed task types: conventions.task_types (or the defaults) plus the plan containers."""
    return tuple((cfg.get("conventions") or {}).get("task_types") or DEFAULT_TASK_TYPES) + PLANNING_TYPES


def check_type(cfg, typ, where=""):
    if typ is not None and typ not in task_types(cfg):
        die(f"{where}unknown type {typ!r} (types: {', '.join(task_types(cfg))})")


@contextlib.contextmanager
def task_lock(tasks_root):
    """One writer at a time in tasks/: an exclusive flock on tasks/.lock (released when the process dies)."""
    tasks_root.mkdir(exist_ok=True)
    with open(tasks_root / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def trunk_repos(cfg):
    return {r["name"] for r in cfg.get("repos", []) if r.get("workflow") == "trunk"}


def derive_branch(meta, cfg):
    """{type}/{id}-{slug-with-hyphens} when the task has a type and a repo that takes task branches."""
    if not meta.get("type") or not [r for r in meta.get("repos", []) if r not in trunk_repos(cfg)]:
        return None
    return f"{meta['type']}/{meta['id']}-{meta['slug'].replace('_', '-')}"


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
    if parent and task_id in ancestors(metas, parent):
        die(f"parent cycle: {task_id} would (indirectly) be its own parent")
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


MEMO_HEADER_RE = re.compile(r"^\*\*Type:\*\* .*\| \*\*Started:\*\* (\S*)$", re.M)


def memo_header(meta, started):
    return (f"**Type:** {meta.get('type') or ''} | **Repos:** {', '.join(meta.get('repos', [])) or '-'} | "
            f"**Branch:** {meta.get('branch') or ''} | **Started:** {started}")


def refresh_memo_header(d, meta):
    """Rewrite the memo's Type/Repos/Branch line after an update (the rest of the memo is never touched)."""
    memo = d / "memo.md"
    if not memo.exists():
        return
    text = memo.read_text()
    new = MEMO_HEADER_RE.sub(lambda m: memo_header(meta, m.group(1)), text, count=1)
    if new != text:
        memo.write_text(new)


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
    cfg = load_config(project_dir)
    repos = normalize_repos(cfg, spec.get("repos") or [])
    d, task_id = allocate_dir(tasks_root, slug)
    typ = spec.get("type")
    meta = {
        "id": task_id,
        "slug": slug,
        "title": spec.get("title") or spec["slug"].replace("-", " ").replace("_", " "),
        "type": typ,
        "status": spec.get("status") or "in_progress",
        "repos": repos,
        # no repos (e.g. an analysis task) or only trunk repos -> no branch
        "branch": spec.get("branch") or derive_branch({"type": typ, "id": task_id, "slug": slug, "repos": repos}, cfg),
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
    before = None
    if args.insert_before:
        before = find_task(tasks_root, args.insert_before)
        if not args.depends_on:  # take the place of <before> in the chain
            depends_on = read_meta(before).get("depends_on", [])
        check_links(tasks_root, task_id_of(before.name), None, depends_on)  # <before> will depend on the new task
    check_type(load_config(project_dir), args.type)
    if args.type in PLANNING_TYPES and args.repos:
        die(f"a {args.type} is a plan container: it has no repos (its tasks do)")
    d, meta = create_task(tasks_root, project_dir, {
        "slug": args.slug, "title": args.title, "type": args.type, "status": args.status,
        "repos": [r for r in (args.repos or "").split(",") if r], "branch": args.branch,
        "description": args.description, "parent": task_id_of(args.parent) if args.parent else None,
        "depends_on": depends_on, "source": args.source, "external_ref": args.external_ref})
    out = {"task_dir": str(d.relative_to(project_dir)), **meta}
    started, not_started = start_ancestors(tasks_root, meta)
    if started:
        out["containers_started"] = started
    if not_started:
        out["containers_not_started"] = not_started
    if before:
        bmeta = read_meta(before)
        old = bmeta.get("depends_on", [])
        # edges the new task carries are now implied through it; every other edge of <before> stays
        bmeta["depends_on"] = [x for x in old if x not in depends_on] + [meta["id"]]
        write_meta(before, bmeta)
        out["inserted_before"] = {"id": bmeta["id"], "depends_on_was": old, "depends_on_now": bmeta["depends_on"],
                                  "todo": "update the roadmap/plan table rows (order, titles, versions) by hand"}
    build_map(tasks_root, project_dir)
    print(json.dumps(out, indent=2, ensure_ascii=False))


def rewrite_plan_refs(tasks_root, ids):
    """Plan texts say `#3` for the plan-local ref 3; in the created memos and descriptions that becomes the
    real task id (`#0067`). Numbers that are no ref of this plan stay as they are."""
    pattern = re.compile(r"(?<![\w#&])#(\d{1,3})\b")
    sub = lambda text: pattern.sub(lambda m: f"#{ids[int(m.group(1))]}" if int(m.group(1)) in ids else m.group(0),
                                   text)
    for tid in ids.values():
        d = find_task(tasks_root, tid)
        memo = d / "memo.md"
        if memo.exists():
            memo.write_text(sub(memo.read_text()))
        meta = read_meta(d) or {}
        if meta.get("description") and sub(meta["description"]) != meta["description"]:
            meta["description"] = sub(meta["description"])
            write_meta(d, meta)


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
    cfg = load_config(project_dir)
    # everything is checked before the first task is created: a bad plan leaves no dirs behind
    if plan.get("parent"):
        p = plan["parent"]
        if set(p) - BATCH_KEYS - {"status"} or not p.get("slug"):
            die("parent: needs a 'slug'; allowed keys: slug, title, type, description, goal, context, external_ref")
        slugify(p["slug"])
        check_type(cfg, p.get("type", "feature"), "parent: ")
    elif plan.get("parent_id"):
        find_task(tasks_root, str(plan["parent_id"]))
    refs = set()
    for i, t in enumerate(children):
        where = f"tasks[{i}]"
        unknown = set(t) - BATCH_KEYS
        if unknown:
            die(f"{where}: unknown keys {sorted(unknown)} (allowed: {sorted(BATCH_KEYS)})")
        if not t.get("slug") or "ref" not in t:
            die(f"{where}: 'ref' (a local number) and 'slug' are required")
        if not isinstance(t["ref"], int) or isinstance(t["ref"], bool):
            die(f"{where}: 'ref' must be an integer")
        if t["ref"] in refs:
            die(f"{where}: duplicate ref {t['ref']}")
        slugify(t["slug"])
        check_type(cfg, t.get("type"), f"{where}: ")
        if not isinstance(t.get("depends_on", []), list):
            die(f"{where}: 'depends_on' must be a list")
        for dep in t.get("depends_on", []):
            if isinstance(dep, int) and not isinstance(dep, bool):
                if dep not in refs:
                    die(f"{where}: depends_on ref {dep} must be an earlier task in the list")
            elif isinstance(dep, str) and re.fullmatch(r"\d{4}", dep):
                find_task(tasks_root, dep)  # an existing task id
            else:
                die(f'{where}: depends_on {dep!r}: use 1 for a batch ref or "0001" for an existing task')
        if t.get("type") in PLANNING_TYPES and t.get("repos"):
            die(f"{where}: a {t['type']} is a plan container: it has no repos (its tasks do)")
        if not isinstance(t.get("repos", []), list) or not isinstance(t.get("acceptance", []), list):
            die(f"{where}: 'repos' and 'acceptance' must be lists")
        normalize_repos(cfg, t.get("repos", []))
        refs.add(t["ref"])
    parent_id = None
    if plan.get("parent"):
        p = plan["parent"]
        parent_dir, pmeta = create_task(tasks_root, project_dir, {**p, "type": p.get("type", "feature"), "repos": [],
                                                                   "status": "planned", "source": source})
        parent_id = pmeta["id"]
    elif plan.get("parent_id"):
        parent_dir = find_task(tasks_root, str(plan["parent_id"]))
        parent_id = task_id_of(parent_dir.name)
    ids, rows = {}, []
    for t in children:
        deps = sorted({ids[d] if isinstance(d, int) else d for d in t.get("depends_on", [])})
        d, meta = create_task(tasks_root, project_dir, {**t, "status": "planned", "parent": parent_id,
                                                         "depends_on": deps, "source": source})
        ids[t["ref"]] = meta["id"]
        rows.append({"ref": t["ref"], "id": meta["id"], "task_dir": str(d.relative_to(project_dir)),
                     "title": meta["title"], "branch": meta["branch"], "depends_on": deps})
    rewrite_plan_refs(tasks_root, ids)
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
        if args.status == "done":
            meta["closed"] = now()
        else:
            meta.pop("closed", None)
    if args.description is not None:
        meta["description"] = args.description
    if args.title:
        meta["title"] = args.title
    cfg = load_config(project_dir)
    if args.repos is not None:
        meta["repos"] = normalize_repos(cfg, [r.strip() for r in args.repos.split(",") if r.strip()])
        derived = derive_branch(meta, cfg)
        meta["branch"] = (meta.get("branch") or derived) if derived else None
    if args.branch:
        meta["branch"] = args.branch
    if args.parent is not None:
        meta["parent"] = task_id_of(args.parent) if args.parent else None
        if meta["parent"]:
            find_task(tasks_root, meta["parent"])
    if args.depends_on is not None:
        meta["depends_on"] = resolve_ids(tasks_root, args.depends_on)
    if args.external_ref is not None:
        meta["external_ref"] = args.external_ref or None
    check_links(tasks_root, meta["id"], meta.get("parent"), meta.get("depends_on", []))
    for t in (x.strip() for v in args.touch or [] for x in v.split(",")):
        if t and t not in meta["touched"]:
            meta["touched"].append(t)
    write_meta(d, meta)
    refresh_memo_header(d, meta)
    started, not_started = start_ancestors(tasks_root, meta)
    build_map(tasks_root, project_dir)
    out = dict(meta)
    if started:
        out["containers_started"] = started
    if not_started:
        out["containers_not_started"] = not_started
    if args.status in FINISHED:
        out["after_close"] = after_close(tasks_root, project_dir, meta)
    print(json.dumps(out, indent=2, ensure_ascii=False))


def start_ancestors(tasks_root, meta):
    """A task that is in progress starts its planned parent, grandparent, ... (milestone -> roadmap).
    Returns (ids it started, {id: status} of idea/blocked ancestors it left alone), nearest first."""
    if meta.get("status") != "in_progress":
        return [], {}
    metas = all_meta(tasks_root)
    ups = [(a, metas.get(a, {}).get("status")) for a in ancestors(metas, meta["id"])]
    started = [a for a, st in ups if st == "planned"]
    for a in started:
        write_meta(find_task(tasks_root, a), {**metas[a], "status": "in_progress"})
    return started, {a: st for a, st in ups if st in ("idea", "blocked")}


def after_close(tasks_root, project_dir, meta):
    """What closing this task unlocks: its parent when every child is finished (the coordinator checks the
    parent's exit criteria and closes it; ideas under it do not count), plus the queue
    (ready/parallel/needs_planning) and replan: tasks whose dependency is abandoned or missing."""
    metas = all_meta(tasks_root)
    out = {"parent_complete": None}
    parent = meta.get("parent")
    if parent and metas.get(parent, {}).get("status") not in FINISHED:
        kids = [m for m in metas.values() if m.get("parent") == parent and m.get("status") != "idea"]
        if kids and all(m.get("status") in FINISHED for m in kids):
            p = metas[parent]
            out["parent_complete"] = {"id": parent, "title": p.get("title"), "type": p.get("type")}
    q = queue(metas, cfg=load_config(project_dir))
    out.update(ready=q["ready"], parallel=q["parallel"], needs_planning=q["needs_planning"], replan=q["replan"])
    return out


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
    write_status_page(tasks_root, project_dir, out)
    return missing


def status_page(tmap, cfg):
    """Markdown: roadmap -> milestones -> tasks, then the other top-level trees, with status icons. Broken
    links are shown, not hidden: a missing parent or dependency is marked, and tasks in a parent cycle (never
    reached from a top-level task) get their own section."""
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    tasks = {k[:4]: {**v, "id": k[:4]} for k, v in tmap.items() if v.get("status")}
    kids = {}
    for t in tasks.values():
        kids.setdefault(t.get("parent"), []).append(t)

    def line(t, depth):
        deps = t.get("depends_on") or []
        after = (f" · after {', '.join(d if d in tasks else f'{d} (missing)' for d in deps)}"
                 if deps and t.get("type") != "milestone" else "")
        orphan = f" · parent {t['parent']} missing" if t.get("parent") and t["parent"] not in tasks else ""
        repos = f" · {', '.join(alias.get(r, r) for r in t.get('repos') or [])}" if t.get("repos") else ""
        return (f"{'  ' * depth}- {ICON.get(t['status'], '?')} **{t['id']}** {t.get('title') or ''} — "
                f"_{t.get('type') or 'task'}_{repos}{after}{orphan}")

    shown = set()

    def tree(t, depth, out):
        shown.add(t["id"])
        out.append(line(t, depth))
        for c in sorted(kids.get(t["id"], []), key=lambda x: x["id"]):
            tree(c, depth + 1, out)

    work = [t for t in tasks.values() if t.get("type") not in PLANNING_TYPES]
    counts = [(s, sum(t["status"] == s for t in work)) for s in ICON]
    out = ["# Status", "", "> Generated from the task files by `tasks.py build-map` — do not edit by hand.",
           "> " + (" · ".join(f"{ICON[s]} {s.replace('_', ' ')} {n}" for s, n in counts if n) or "no tasks yet")]
    top = sorted((t for t in tasks.values() if t.get("parent") not in tasks), key=lambda x: x["id"])
    roadmaps = [t for t in top if t.get("type") == "roadmap"]
    if roadmaps:
        out += ["", "## Roadmap"]
        for r in roadmaps:
            tree(r, 0, out)
    others = [t for t in top if t.get("type") != "roadmap"]
    if others:
        out += ["", "## Other tasks" if roadmaps else "## Tasks"]
        for t in others:
            tree(t, 0, out)
    cycle = sorted((t for t in tasks.values() if t["id"] not in shown), key=lambda x: x["id"])
    if cycle:
        out += ["", "## Broken links (parent cycle)"] + [line(t, 0) for t in cycle]
    return "\n".join(out) + "\n"


def write_status_page(tasks_root, project_dir, tmap):
    cfg = load_config(project_dir)
    rel = (cfg.get("layout") or {}).get("status_page") or DEFAULT_STATUS_PAGE
    path = project_dir / rel
    text = status_page(tmap, cfg)
    if not path.exists() or path.read_text() != text:  # unchanged -> untouched (it may be a tracked file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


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


def queue(metas, scope=None, cfg=None):
    """The planning queue (same rules as `next`): first ready task id, every ready task with a one-line reason,
    a parallel set (ready tasks with pairwise disjoint repos; tasks without repos share the coordinator's
    slot), what the rest wait on, ready milestones without tasks, ideas (not plannable work yet), and replan:
    unfinished tasks with a dependency that is abandoned or does not exist (never waited on, never unblocked)."""
    parents = {m.get("parent") for m in metas.values()}
    first, waiting, needs_planning, ready, ideas, replan = None, {}, [], [], [], {}
    for tid, meta in sorted(metas.items()):
        if scope and scope not in ancestors(metas, tid):
            continue
        dead = [d for d in meta.get("depends_on") or [] if d not in metas or metas[d].get("status") == "abandoned"]
        if dead and meta.get("status") not in FINISHED:
            replan[tid] = dead
            continue
        if meta.get("status") == "idea":
            ideas.append({"id": tid, "title": meta.get("title")})
            continue
        if meta.get("status") != "planned":
            continue
        pending = pending_deps(metas, tid)
        if meta.get("type") in PLANNING_TYPES or tid in parents:
            if meta.get("type") == "milestone" and tid not in parents and not pending:
                needs_planning.append({"id": tid, "title": meta.get("title")})
            continue
        if pending:
            waiting[tid] = pending
            continue
        deps = meta.get("depends_on") or []
        repos = meta.get("repos", [])
        alias = {r["name"]: r.get("alias") or r["name"] for r in (cfg or {}).get("repos", [])}
        why = (f"dependencies done ({', '.join(deps)})" if deps else "no dependencies") + \
              (f"; repos {', '.join(alias.get(r, r) for r in repos)}" if repos else "; no repo (coordinator work)")
        ready.append({"id": tid, "title": meta.get("title"), "type": meta.get("type"), "repos": repos, "why": why})
        first = first or tid
    parallel, used = [], set()
    for t in ready:
        lanes = set(t["repos"]) or {"(coordinator)"}
        if not lanes & used:
            parallel.append(t["id"])
            used |= lanes
    return {"first": first, "ready": ready, "parallel": parallel, "waiting": waiting,
            "needs_planning": needs_planning, "ideas": ideas, "replan": replan}


def cmd_next(args, tasks_root, project_dir):
    """The first planned work task (lowest id) whose dependencies (own + ancestors') are done. Parents and
    planning items (roadmap, milestone) are never 'next'; a ready milestone without tasks is reported in
    needs_planning instead."""
    metas = all_meta(tasks_root) if tasks_root.exists() else {}
    q = queue(metas, task_id_of(args.parent) if args.parent else None, load_config(project_dir))
    nxt = None
    if q["first"]:
        d = find_task(tasks_root, q["first"])
        nxt = {"task_dir": str(d.relative_to(project_dir)), **metas[q["first"]]}
    # ready: everything startable now; parallel: the subset that can run at the same time (no shared repo)
    print(json.dumps({"next": nxt, "ready": q["ready"], "parallel": q["parallel"], "waiting": q["waiting"],
                      "needs_planning": q["needs_planning"], "ideas": q["ideas"], "replan": q["replan"]},
                     indent=2, ensure_ascii=False))


LARGE_LOGS = 5 * 1024 * 1024  # logs/ of a finished task above this size is a cleanup candidate
LOGS_KEEP = "KEEP"  # logs/KEEP (one line: why) marks a large logs/ as kept on purpose: never listed again
KEEP_IN_PROJECT_DIR = {"CLAUDE.md", "CLAUDE.local.md", "angon_tooling", "angon_local", "tasks", "notes", "docs"}


def by_hand(project_dir, path):
    """A top-level directory (a fresh clone, a data dir, the old envs/) is never deleted by cleanup."""
    path = path.rstrip("/")
    return "/" not in path and (path == "envs" or (project_dir / path).is_dir())


def cleanup_candidates(tasks_root, project_dir):
    """Cleanup candidates as (path relative to project_dir, reason): unexpected top-level entries, old render
    backups, an applied config draft, notes/scratch files, tmp/ and large logs/ of finished tasks."""
    cfg = load_config(project_dir)
    manifest_path = project_dir / ".claude/angon/manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        manifest = {}
    rendered = manifest_path.stat().st_mtime if manifest_path.exists() else None
    # project-owned files are never candidates: setup scripts, the seeded Makefile, layout.keep_in_project_dir
    keep = KEEP_IN_PROJECT_DIR | set(manifest.get("root_entries", []))
    keep |= set((cfg.get("layout") or {}).get("keep_in_project_dir") or [])
    keep |= {Path(r.get("path", r["name"])).parts[0] for r in cfg.get("repos", [])}
    out = []
    for p in sorted(project_dir.iterdir()):
        if p.name.startswith(".") or p.name in keep or re.fullmatch(r"setup_\w+\.sh", p.name):
            continue
        note = " (old env model: move the values into each repo's .env yourself first)" if p.name == "envs" else ""
        if by_hand(project_dir, p.name):
            note += "; not deleted by cleanup: decide by hand"
        out.append((f"{p.name}{'/' if p.is_dir() else ''}", f"not part of the project layout{note}"))
    backups = project_dir / "notes" / "angon_backup"
    if backups.is_dir() and rendered:
        out += [(f"notes/angon_backup/{p.name}{'/' if p.is_dir() else ''}", "backup from before the last render")
                for p in sorted(backups.iterdir()) if p.stat().st_mtime < rendered]
    draft, config_path = project_dir / "notes" / "angon.config.draft.json", project_dir / CONFIG_REL
    if draft.is_file() and config_path.is_file() and draft.read_bytes() == config_path.read_bytes():
        out.append(("notes/angon.config.draft.json", "already applied (identical to the config)"))
    scratch = project_dir / "notes" / "scratch"
    if scratch.is_dir():
        out += [(f"notes/scratch/{p.name}", "scratch file: delete, or move it into a task dir")
                for p in sorted(scratch.iterdir())]
    for tid, meta in sorted(all_meta(tasks_root).items()) if tasks_root.exists() else []:
        if meta.get("status") not in FINISHED:
            continue
        d = find_task(tasks_root, tid)
        tmp, logs = d / "tmp", d / "logs"
        if tmp.is_dir() and any(tmp.iterdir()):
            size = sum(f.stat().st_size for f in tmp.rglob("*") if f.is_file())
            out.append((f"{tmp.relative_to(project_dir)}/", f"tmp of a {meta['status']} task ({size // 1024} KB)"))
        size = sum(f.stat().st_size for f in logs.rglob("*") if f.is_file()) if logs.is_dir() else 0
        if size > LARGE_LOGS and not (logs / LOGS_KEEP).exists():
            out.append((f"{logs.relative_to(project_dir)}/", f"logs of a {meta['status']} task ({size // 1024} KB): "
                        f"delete, or keep on purpose → write the reason to logs/{LOGS_KEEP}"))
    return out


def cmd_cleanup(args, tasks_root, project_dir):
    """List the cleanup candidates, or with --delete remove the listed paths (all validated first)."""
    cands = {path.rstrip("/"): path for path, _ in cleanup_candidates(tasks_root, project_dir)}
    if args.delete is None:
        print("\n".join(f"{p} — {r}" for p, r in cleanup_candidates(tasks_root, project_dir)) or "nothing to clean up")
        return
    refused = [p for p in args.delete if p.rstrip("/") not in cands]
    if refused:
        die(f"not cleanup candidates, nothing deleted: {', '.join(refused)}")
    refused = [p for p in args.delete if by_hand(project_dir, p)]
    if refused:
        die(f"top-level directories are not deleted by cleanup, decide by hand (nothing deleted): {', '.join(refused)}")
    for p in args.delete:
        target = project_dir / p.rstrip("/")
        shutil.rmtree(target) if target.is_dir() and not target.is_symlink() else target.unlink()
        print(f"removed {cands[p.rstrip('/')]}")


# commands that change task.json files hold task_lock: concurrent read-modify-write never loses an update
CODE_TYPES = ("feature", "bugfix", "hotfix", "refactor")
FIX_TYPES = ("bugfix", "hotfix")
FEEDBACK_REL = Path("notes/angon_feedback.md")
FEEDBACK_RE = re.compile(r"^- (\d{4}-\d\d-\d\d) \[([^\]]+)\]", re.M)
USER_QUOTE_RE = re.compile(r"User decided[^\n]*[\"\u201c\u201e]")
NOT_AVAILABLE = ("close checks green first time (needs M3)", "red CI after a push (needs CI)")


def parse_as_of(text):
    """ISO timestamp for --as-of: a date alone means the end of that day; None means now."""
    if not text:
        return now()
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        die(f"--as-of: not a date or datetime: {text}")
    if len(text) <= 10:
        parsed = parsed.replace(hour=23, minute=59, second=59)
    return parsed.isoformat(timespec="seconds")


def memo_section(text, name):
    """Body of the `## name` section of a memo, HTML comments stripped."""
    m = re.search(rf"^## {name}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S).strip() if m else ""


def shared_area(a, b):
    """Two touched paths overlap: identical or one is a directory prefix of the other, sharing >= 2 components."""
    pa, pb = Path(a).parts, Path(b).parts
    n = min(len(pa), len(pb))
    return n >= 2 and pa[:n] == pb[:n]


def collect_stats(project_dir, as_of):
    """Metrics of tasks created and closed up to as_of (ISO), read-only."""
    tasks_root = project_dir / "tasks"
    closed = {}  # id -> (meta, dir, closed timestamp)
    created = {}
    for d in task_dirs(tasks_root) if tasks_root.exists() else []:
        meta = read_meta(d)
        if not meta or meta.get("created", "") > as_of:
            continue
        created[meta["id"]] = meta
        if meta.get("status") == "done" and meta.get("type") not in PLANNING_TYPES:
            when = meta.get("closed") or meta.get("updated", "")
            if when <= as_of:
                closed[meta["id"]] = (meta, d, when)
    code = {i: v for i, v in closed.items() if v[0].get("type") in CODE_TYPES}

    def text(d, name):
        return (d / name).read_text() if (d / name).exists() else ""

    process = {
        "closed": len(closed),
        "code": len(code),
        "tests_in_memo": sum(1 for _, d, _ in code.values() if memo_section(text(d, "memo.md"), "Tests")),
        "plan": sum(1 for _, d, _ in code.values() if (d / "implementation_plan.md").exists()),
        "decisions": sum(1 for _, d, _ in closed.values() if (d / "decisions.md").exists()),
        "user_decisions_quoted": sum(1 for _, d, _ in closed.values()
                                     if USER_QUOTE_RE.search(text(d, "decisions.md"))),
    }

    fixes, fixed = [], set()
    for fid, (fmeta, _, _) in code.items():
        if fmeta["type"] not in FIX_TYPES:
            continue
        born = dt.datetime.fromisoformat(fmeta["created"])
        for xid, (xmeta, _, when) in code.items():
            if xid == fid:
                continue
            age = born - dt.datetime.fromisoformat(when)
            if not dt.timedelta(0) <= age <= dt.timedelta(days=14):
                continue
            linked = xid in fmeta.get("depends_on", []) or xid == fmeta.get("parent")
            area = any(shared_area(a, b) for a in fmeta.get("touched", []) for b in xmeta.get("touched", []))
            if linked or area:
                fixes.append({"fix": fid, "after": xid})
                fixed.add(xid)

    counts = {}
    entries = 0
    fb = project_dir / FEEDBACK_REL
    for day, cats in FEEDBACK_RE.findall(fb.read_text() if fb.exists() else ""):
        if day > as_of[:10]:
            continue
        entries += 1
        for cat in {c.strip() for c in re.split(r"[|,]", cats) if c.strip()}:
            counts[cat] = counts.get(cat, 0) + 1
    per10 = lambda n: round(n / len(closed) * 10, 1) if closed else 0
    outcome = {
        "fix_within_14d": {"count": len(fixed), "of": len(code), "fixes": fixes},
        "feedback": {"entries": entries, "per_10_tasks": per10(entries),
                     "by_category": {c: {"n": n, "per_10": per10(n)}
                                     for c, n in sorted(counts.items(), key=lambda kv: -kv[1])}},
        "close_checks_green_first_time": None,
        "red_ci_after_push": None,
    }
    containers = sum(1 for m in created.values() if m.get("status") == "done" and m.get("type") in PLANNING_TYPES)
    return {"as_of": as_of, "process": process, "outcome": outcome, "not_available": list(NOT_AVAILABLE),
            "containers": containers}


def format_stats(s):
    p, o = s["process"], s["outcome"]
    pct = lambda n, of, unit: f"{round(n * 100 / of)}% of {unit}" if of else "-"
    fx, fb = o["fix_within_14d"], o["feedback"]
    cats = ", ".join(f"{c} {v['per_10']}" for c, v in list(fb["by_category"].items())[:5])
    rows = [
        f"angon stats as of {s['as_of']} (closed = done, containers excluded)",
        "process",
        f"  closed tasks                 {p['closed']:4}   (+{s['containers']} milestones/roadmaps, not counted)",
        f"  code tasks                   {p['code']:4}   feature/bugfix/hotfix/refactor",
        f"  tests in memo                {p['tests_in_memo']:4}   {pct(p['tests_in_memo'], p['code'], 'code')}",
        f"  implementation_plan.md       {p['plan']:4}   {pct(p['plan'], p['code'], 'code')}",
        f"  decisions.md                 {p['decisions']:4}   {pct(p['decisions'], p['closed'], 'closed')}",
        f"  user decisions with quote    {p['user_decisions_quoted']:4}   {pct(p['user_decisions_quoted'], p['closed'], 'closed')}",
        "outcome",
        f"  fix within 14 days           {fx['count']:4}   {pct(fx['count'], fx['of'], 'code tasks')} (closed code tasks that got a "
        "bugfix/hotfix, linked or same area)",
        f"  feedback per 10 tasks        {fb['per_10_tasks']:4}   {cats}",
        "  close checks green 1st time  not available yet (M3)",
        "  red CI after a push          not available yet (needs CI)",
    ]
    return "\n".join(rows)


def cmd_stats(args, project_dir):
    s = collect_stats(project_dir, parse_as_of(args.as_of))
    if args.json:
        print(json.dumps({k: v for k, v in s.items() if k != "containers"}, indent=2, ensure_ascii=False))
    else:
        print(format_stats(s))


WRITERS = {"new": cmd_new, "new-batch": cmd_new_batch, "update": cmd_update}


def main():
    ap = argparse.ArgumentParser(prog="tasks", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(default_project_dir()))
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new")
    n.add_argument("--slug", required=True)
    n.add_argument("--title")
    n.add_argument("--type")
    n.add_argument("--repos", help="comma-separated repo names or aliases")
    n.add_argument("--branch", help="override the derived branch name")
    n.add_argument("--description")
    n.add_argument("--status", choices=NEW_STATUSES, default="in_progress")
    n.add_argument("--parent", help="id of the parent (feature) task")
    n.add_argument("--depends-on", help="comma-separated ids of tasks that must be done first")
    n.add_argument("--insert-before", help="id: the new task takes that task's place in the dependency chain "
                                           "(inherits its depends_on unless given; that task then depends on it)")
    n.add_argument("--source", choices=SOURCES, default="chat")
    n.add_argument("--external-ref", help="tracker key (e.g. a Jira/ADO id)")

    u = sub.add_parser("update")
    u.add_argument("task", help="task id (e.g. 0002 or 2)")
    u.add_argument("--status", choices=STATUSES)
    u.add_argument("--title")
    u.add_argument("--description")
    u.add_argument("--branch")
    u.add_argument("--repos", help="comma-separated names or aliases, replaces the list ('' clears it)")
    u.add_argument("--touch", nargs="+", action="extend",
                   help="paths/areas changed by this task (appended; repeatable, commas split)")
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
    st = sub.add_parser("stats")
    st.add_argument("--as-of", help="date (end of that day) or datetime; default now")
    st.add_argument("--json", action="store_true")
    c = sub.add_parser("cleanup")
    c.add_argument("--delete", nargs="+", metavar="PATH", help="delete these listed candidates (all or nothing)")

    args = ap.parse_args()
    project_dir = Path(args.project_dir).resolve()
    tasks_root = project_dir / "tasks"

    if args.cmd in WRITERS:
        with task_lock(tasks_root):
            WRITERS[args.cmd](args, tasks_root, project_dir)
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
    elif args.cmd == "stats":
        cmd_stats(args, project_dir)
    elif args.cmd == "cleanup":
        cmd_cleanup(args, tasks_root, project_dir)
    elif args.cmd == "build-map":
        tasks_root.mkdir(exist_ok=True)
        missing = build_map(tasks_root, project_dir)
        print(f"tasks_map.json: {len(task_dirs(tasks_root))} tasks" +
              (f" ({len(missing)} without task.json: {', '.join(missing)})" if missing else ""))


if __name__ == "__main__":
    main()
# local override of the upstream file (golden marker)
