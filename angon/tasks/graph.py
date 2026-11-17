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


def check_contracts(contracts, metas, contract, contract_ref):
    """TaskError unless a task's contract keys are valid (ADR 0013 section 2): every id is in the registry
    (contracts: {id: Contract}), a `contract` id is not narrative (nothing to freeze), no id is in both keys, and each
    `contract_ref` value is "base" or a task in metas (any key: ids, or plan refs in a batch) whose `contract`
    holds that id."""
    for cid in list(contract) + list(contract_ref):
        if cid not in contracts:
            raise TaskError(f"unknown contract {cid!r} (registry: {', '.join(sorted(contracts)) or 'empty'})")
    for cid in contract:
        if contracts[cid].type == "narrative":
            raise TaskError(f"contract {cid!r} is narrative: it has no file to freeze, so no contract task")
        if cid in contract_ref:
            raise TaskError(f"a task cannot hold both contract.{cid} and contract_ref.{cid}")
    for cid, ref in contract_ref.items():
        if ref != "base" and cid not in (metas.get(ref, {}).get("contract") or {}):
            raise TaskError(f"contract_ref.{cid}: task {ref} has no contract.{cid} (not a contract task for it)")


def work_parents(metas):
    """Ids that have at least one child that is not an idea (ideas are not planned work)."""
    return {m.get("parent") for m in metas.values() if m.get("status") != "idea"}


def readiness(metas, tid, parents=None):
    """Where one task stands, as (state, deps): the one rule `queue` (`next`) and the roadmap's `after` column share.

    States, checked in this order: replan (unfinished, deps = its dead dependencies: abandoned or missing), idea,
    not_planned (any other status), needs_planning (a planned milestone without work children and nothing
    pending), container (a planning container or a task with work children; deps = pending), waiting (deps =
    pending, own and inherited), ready. `parents` is work_parents(metas), passed when asking for many tasks."""
    meta = metas[tid]
    status = meta.get("status")
    dead = [d for d in meta.get("depends_on") or [] if d not in metas or metas[d].get("status") == "abandoned"]
    if dead and status not in FINISHED:
        return "replan", dead
    if status == "idea":
        return "idea", []
    if status != "planned":
        return "not_planned", []
    pending = pending_deps(metas, tid)
    has_work = tid in (work_parents(metas) if parents is None else parents)
    if meta.get("type") in PLANNING_TYPES or has_work:
        if meta.get("type") == "milestone" and not has_work and not pending:
            return "needs_planning", []
        return "container", pending
    return ("waiting", pending) if pending else ("ready", [])


def queue(metas, scope=None, cfg=None):
    """The planning queue (same rules as `next`): first ready task id, every ready task with a one-line reason,
    a parallel set (ready tasks with pairwise disjoint repos; tasks without repos share the coordinator's
    slot), what the rest wait on, ready milestones without tasks, ideas (not plannable work yet), and replan:
    unfinished tasks with a dependency that is abandoned or does not exist (never waited on, never unblocked).
    Each task's state comes from readiness()."""
    parents = work_parents(metas)
    alias = {r["name"]: r.get("alias") or r["name"] for r in (cfg or {}).get("repos", [])}
    first, waiting, needs_planning, ready, ideas, replan = None, {}, [], [], [], {}
    for tid, meta in sorted(metas.items()):
        if scope and scope not in ancestors(metas, tid):
            continue
        state, deps = readiness(metas, tid, parents)
        entry = {"id": tid, "title": meta.get("title")}
        if state == "replan":
            replan[tid] = deps
        elif state == "idea":
            ideas.append(entry)
        elif state == "needs_planning":
            needs_planning.append(entry)
        elif state == "waiting":
            waiting[tid] = deps
        elif state == "ready":
            own = meta.get("depends_on") or []
            repos = meta.get("repos", [])
            why = (f"dependencies done ({', '.join(own)})" if own else "no dependencies") + \
                  (f"; repos {', '.join(alias.get(r, r) for r in repos)}" if repos else "; no repo (coordinator work)")
            ready.append({**entry, "type": meta.get("type"), "repos": repos, "why": why})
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
