"""Queries over the task graph ({id: meta}): ancestors, inherited dependencies, link checks, the queue.

Shapes: queue() -> {first, ready: [{id, title, type, repos, why}], parallel: [id], waiting: {id: [dep]},
needs_planning: [{id, title}], ideas: [{id, title}], replan: {id: [dep]}}. Nothing here reads or writes files.
"""
from angon.tasks.store import FINISHED, PLANNING_TYPES, TaskError


def ancestors(metas, tid):
    """Parent, grandparent, ... of a task, nearest first (stops at a cycle)."""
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


def check_links(metas, task_id, parent, depends_on):
    """TaskError when the parent or the dependencies would make task_id its own parent or dependency."""
    if parent == task_id or task_id in depends_on:
        raise TaskError(f"task {task_id} cannot be its own parent or dependency")
    if parent and task_id in ancestors(metas, parent):
        raise TaskError(f"parent cycle: {task_id} would (indirectly) be its own parent")
    # dependency cycle: walk depends_on from each new dependency; reaching task_id again is a cycle
    stack, seen = list(depends_on), set()
    while stack:
        t = stack.pop()
        if t == task_id:
            raise TaskError(f"dependency cycle: {task_id} would (indirectly) depend on itself")
        if t not in seen:
            seen.add(t)
            stack.extend(metas.get(t, {}).get("depends_on", []))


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


def after_close(metas, cfg, meta):
    """What closing this task unlocks: its parent when every child is finished (the coordinator checks the
    parent's exit criteria and closes it; ideas under it do not count), plus the queue
    (ready/parallel/needs_planning) and replan: tasks whose dependency is abandoned or missing."""
    out = {"parent_complete": None}
    parent = meta.get("parent")
    if parent and metas.get(parent, {}).get("status") not in FINISHED:
        kids = [m for m in metas.values() if m.get("parent") == parent and m.get("status") != "idea"]
        if kids and all(m.get("status") in FINISHED for m in kids):
            p = metas[parent]
            out["parent_complete"] = {"id": parent, "title": p.get("title"), "type": p.get("type")}
    q = queue(metas, cfg=cfg)
    out.update(ready=q["ready"], parallel=q["parallel"], needs_planning=q["needs_planning"], replan=q["replan"])
    return out
