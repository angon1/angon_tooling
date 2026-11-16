"""Task operations: create, batch-create, update (each holds task_lock for the whole operation, including the map
rebuild), plus the composed reads `next` and `show`. Each returns the dict the CLI prints; a refusal raises
TaskError before anything is written."""
import json
import re

from angon.tasks.graph import after_close, ancestors, check_links, queue
from angon.tasks.mapfile import build_map
from angon.tasks.store import (FINISHED, PLANNING_TYPES, SOURCES, TaskError, all_meta, check_type, create_task,
                               derive_branch, find_task, load_config, normalize_repos, now, read_meta,
                               refresh_memo_header, resolve_ids, slugify, task_id_of, task_lock, write_meta)

BATCH_KEYS = {"ref", "slug", "title", "type", "repos", "depends_on", "description", "goal", "acceptance",
              "context", "external_ref"}


def new_task(tasks_root, project_dir, *, slug, title=None, type=None, repos=(), branch=None, description=None,
             status="in_progress", parent=None, depends_on=None, insert_before=None, source="chat",
             external_ref=None):
    """Create one task. repos: names or aliases; depends_on: ids in any form. insert_before: the new task takes
    that task's place in the dependency chain (inherits its depends_on unless given; that task then depends on
    the new one)."""
    with task_lock(tasks_root):
        tasks_root.mkdir(exist_ok=True)
        if parent:
            find_task(tasks_root, parent)
        deps = resolve_ids(tasks_root, depends_on or [])  # fail before allocating a number
        before = None
        if insert_before:
            before = find_task(tasks_root, insert_before)
            if not depends_on:  # take the place of <before> in the chain
                deps = read_meta(before).get("depends_on", [])
            # <before> will depend on the new task
            check_links(all_meta(tasks_root), task_id_of(before.name), None, deps)
        check_type(load_config(project_dir), type)
        if type in PLANNING_TYPES and repos:
            raise TaskError(f"a {type} is a plan container: it has no repos (its tasks do)")
        d, meta = create_task(tasks_root, project_dir, {
            "slug": slug, "title": title, "type": type, "status": status, "repos": list(repos), "branch": branch,
            "description": description, "parent": task_id_of(parent) if parent else None,
            "depends_on": deps, "source": source, "external_ref": external_ref})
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
            bmeta["depends_on"] = [x for x in old if x not in deps] + [meta["id"]]
            write_meta(before, bmeta)
            out["inserted_before"] = {"id": bmeta["id"], "depends_on_was": old, "depends_on_now": bmeta["depends_on"],
                                      "todo": "update the roadmap/plan table rows (order, titles, versions) by hand"}
        build_map(tasks_root, project_dir)
    return out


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


def _validate_batch(tasks_root, cfg, plan, children):
    """Check the whole plan (parent, slugs, types, refs, deps, repos) before anything is created."""
    if plan.get("parent"):
        p = plan["parent"]
        if set(p) - BATCH_KEYS - {"status"} or not p.get("slug"):
            raise TaskError("parent: needs a 'slug'; allowed keys: slug, title, type, description, goal, context, "
                            "external_ref")
        slugify(p["slug"])
        check_type(cfg, p.get("type", "feature"), "parent: ")
    elif plan.get("parent_id"):
        find_task(tasks_root, str(plan["parent_id"]))
    refs = set()
    for i, t in enumerate(children):
        where = f"tasks[{i}]"
        unknown = set(t) - BATCH_KEYS
        if unknown:
            raise TaskError(f"{where}: unknown keys {sorted(unknown)} (allowed: {sorted(BATCH_KEYS)})")
        if not t.get("slug") or "ref" not in t:
            raise TaskError(f"{where}: 'ref' (a local number) and 'slug' are required")
        if not isinstance(t["ref"], int) or isinstance(t["ref"], bool):
            raise TaskError(f"{where}: 'ref' must be an integer")
        if t["ref"] in refs:
            raise TaskError(f"{where}: duplicate ref {t['ref']}")
        slugify(t["slug"])
        check_type(cfg, t.get("type"), f"{where}: ")
        if not isinstance(t.get("depends_on", []), list):
            raise TaskError(f"{where}: 'depends_on' must be a list")
        for dep in t.get("depends_on", []):
            if isinstance(dep, int) and not isinstance(dep, bool):
                if dep not in refs:
                    raise TaskError(f"{where}: depends_on ref {dep} must be an earlier task in the list")
            elif isinstance(dep, str) and re.fullmatch(r"\d{4}", dep):
                find_task(tasks_root, dep)  # an existing task id
            else:
                raise TaskError(f'{where}: depends_on {dep!r}: use 1 for a batch ref or "0001" for an existing task')
        if t.get("type") in PLANNING_TYPES and t.get("repos"):
            raise TaskError(f"{where}: a {t['type']} is a plan container: it has no repos (its tasks do)")
        if not isinstance(t.get("repos", []), list) or not isinstance(t.get("acceptance", []), list):
            raise TaskError(f"{where}: 'repos' and 'acceptance' must be lists")
        normalize_repos(cfg, t.get("repos", []))
        refs.add(t["ref"])


def new_batch(tasks_root, project_dir, plan):
    """Create a planned feature from a plan dict (contract in the tasks.py docstring): an optional parent plus
    children. The whole plan is validated first: a bad plan creates nothing."""
    with task_lock(tasks_root):
        tasks_root.mkdir(exist_ok=True)
        source = plan.get("source", "chat")
        if source not in SOURCES:
            raise TaskError(f"source must be one of {SOURCES}")
        children = plan.get("tasks")
        if not children:
            raise TaskError("the plan has no 'tasks'")
        cfg = load_config(project_dir)
        _validate_batch(tasks_root, cfg, plan, children)
        parent_id = None
        if plan.get("parent"):
            p = plan["parent"]
            parent_dir, pmeta = create_task(tasks_root, project_dir, {
                **p, "type": p.get("type", "feature"), "repos": [], "status": "planned", "source": source})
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
        if parent_id:  # keep the input next to plan.md, with the real ids; a later batch never overwrites one
            out, n = parent_dir / "plan.json", 1
            while out.exists():
                n += 1
                out = parent_dir / f"plan_{n}.json"
            out.write_text(json.dumps({**plan, "created": result}, indent=2, ensure_ascii=False) + "\n")
            result["plan_file"] = str(out.relative_to(project_dir))
    return result


def update_task(tasks_root, project_dir, task, *, status=None, title=None, description=None, branch=None,
                repos=None, touch=None, parent=None, depends_on=None, external_ref=None):
    """Change one task. None leaves a field as it is; for parent and external_ref "" clears it; repos and
    depends_on replace the list ([] clears it); touch appends paths not yet listed. Closing (done/abandoned)
    adds after_close; in_progress starts planned ancestors."""
    with task_lock(tasks_root):
        d = find_task(tasks_root, task)
        meta = read_meta(d)
        if not meta:
            raise TaskError(f"{d}/task.json missing")
        if status:
            meta["status"] = status
            if status == "done":
                meta["closed"] = now()
            else:
                meta.pop("closed", None)
        if description is not None:
            meta["description"] = description
        if title:
            meta["title"] = title
        cfg = load_config(project_dir)
        if repos is not None:
            meta["repos"] = normalize_repos(cfg, repos)
            derived = derive_branch(meta, cfg)
            meta["branch"] = (meta.get("branch") or derived) if derived else None
        if branch:
            meta["branch"] = branch
        if parent is not None:
            meta["parent"] = task_id_of(parent) if parent else None
            if meta["parent"]:
                find_task(tasks_root, meta["parent"])
        if depends_on is not None:
            meta["depends_on"] = resolve_ids(tasks_root, depends_on)
        if external_ref is not None:
            meta["external_ref"] = external_ref or None
        check_links(all_meta(tasks_root), meta["id"], meta.get("parent"), meta.get("depends_on", []))
        for t in touch or []:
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
        if status in FINISHED:
            out["after_close"] = after_close(all_meta(tasks_root), load_config(project_dir), meta)
    return out


def start_ancestors(tasks_root, meta):
    """A task that is in progress starts its planned parent, grandparent, ... (milestone -> roadmap).
    Returns (ids it started, {id: status} of idea/blocked ancestors it left alone), nearest first.
    The caller holds task_lock."""
    if meta.get("status") != "in_progress":
        return [], {}
    metas = all_meta(tasks_root)
    ups = [(a, metas.get(a, {}).get("status")) for a in ancestors(metas, meta["id"])]
    started = [a for a, st in ups if st == "planned"]
    for a in started:
        write_meta(find_task(tasks_root, a), {**metas[a], "status": "in_progress"})
    return started, {a: st for a, st in ups if st in ("idea", "blocked")}


def next_report(tasks_root, project_dir, parent=None):
    """`next`: the first planned work task (lowest id) whose dependencies (own + ancestors') are done, plus the
    queue. Parents and planning items (roadmap, milestone) are never next; a ready milestone without tasks is
    in needs_planning. parent limits it to that task's descendants."""
    metas = all_meta(tasks_root) if tasks_root.exists() else {}
    q = queue(metas, task_id_of(parent) if parent else None, load_config(project_dir))
    nxt = None
    if q["first"]:
        d = find_task(tasks_root, q["first"])
        nxt = {"task_dir": str(d.relative_to(project_dir)), **metas[q["first"]]}
    # ready: everything startable now; parallel: the subset that can run at the same time (no shared repo)
    return {"next": nxt, "ready": q["ready"], "parallel": q["parallel"], "waiting": q["waiting"],
            "needs_planning": q["needs_planning"], "ideas": q["ideas"], "replan": q["replan"]}


def show_task(tasks_root, project_dir, task):
    """task.json of one task plus its task_dir (relative to project_dir)."""
    d = find_task(tasks_root, task)
    return {"task_dir": str(d.relative_to(project_dir)), **(read_meta(d) or {})}
