"""Queries over the task graph ({id: meta}): ancestors, inherited dependencies, link checks, the queue.

Shapes: queue() -> {first, ready: [{id, title, type, repos, why}], parallel: [id], held: {id: reason},
waiting: {id: [dep]}, needs_planning: [{id, title}], ideas: [{id, title}], replan: {id: [dep]}}, plus with `me` (a team,
ADR 0031) also_in_progress: [{id, title, owner, repos, touched}] and overlaps: [line]. Nothing here reads or writes
files.
"""
from angon.contracts import registry
from angon.tasks.store import BACKLOG, FINISHED, PLANNING_TYPES, TaskError, id_key
from angon.tasks.team import label
from angon.tasks.team_merge import FLAG
from angon.tasks.worktree import dependency_of, slot_exists, stack_start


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
    return sorted(set(deps), key=id_key)


def unblocks(metas):
    """{id: how many unfinished work tasks (ideas excluded) wait on it, directly or through other tasks}; ids nobody
    waits on are absent. A wait is pending_deps (own and inherited), so a task under milestone M2 counts for what M2
    waits on. Containers (planning types, tasks with work children) with open descendants are not waiters; a pending
    container dependency passes the wait on to its open work descendants, so a ready task in M1 counts the work
    waiting on M1 (task #0250). An open container with no open descendants (a milestone not decomposed yet) counts
    as one waiter: it stands for work not planned yet (task #0293)."""
    open_ids = [t for t, m in metas.items() if m.get("status") not in FINISHED and m.get("status") != "idea"]
    has_open = {a for t in open_ids for a in ancestors(metas, t)}  # only containers have open descendants
    waiters = [t for t in open_ids if t not in has_open]
    under = {}  # container -> its waiting descendants
    for t in waiters:
        for a in ancestors(metas, t):
            under.setdefault(a, []).append(t)
    count = {}
    for tid in waiters:
        seen, stack = set(), pending_deps(metas, tid)
        while stack:
            d = stack.pop()
            if d not in seen and d in metas:
                seen.add(d)
                stack += pending_deps(metas, d)
                stack += under.get(d, [])
        for d in seen:
            count[d] = count.get(d, 0) + 1
    return count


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
    (contracts: {id: Contract}), no id is in both keys, and each `contract_ref` value is "base" or a task in metas
    (any key: ids, or plan refs in a batch) whose `contract` holds that id."""
    for cid in list(contract) + list(contract_ref):
        if cid not in contracts:
            raise TaskError(f"unknown contract {cid!r} (registry: {', '.join(sorted(contracts)) or 'empty'})")
    for cid in contract:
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
    pending, own and inherited; also a planned milestone with pending deps, task #0249), ready. `parents` is work_parents(metas), passed when asking for many tasks."""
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
        if meta.get("type") == "milestone":
            if pending:
                return "waiting", pending
            if not has_work:
                return "needs_planning", []
        return "container", pending
    return ("waiting", pending) if pending else ("ready", [])


def held_reason(cfg, task, running, picked, metas, alias, root=None, cap=None, others=(), slots=None,
                project_dir=None):
    """Why a ready task cannot start now, or None: a repo or git root busy with an in-progress work task (running,
    id order; `root`: {repo name: git root}, parts of one root are one busy unit, ADR 0026), a contract conflict
    with one of them (ADR 0013 section 3; only when cfg has `contracts`), or, against the tasks already picked for
    the parallel set, a shared repo or git root, the one coordinator slot, a contract conflict. A git root in `cap`
    ({git root: N}, repos[].worktrees, ADR 0029) is never busy or shared: it holds the task only when N running or
    picked tasks touch it (a task on several of its parts takes one slot), counting as well every other task that
    records a slot on it (`worktree`: blocked, done, abandoned; the slot is taken until `worktree remove`; a done or
    abandoned task's slot only while its dir exists under `project_dir`, the rule of worktree.free_slot, task #0251;
    without `project_dir` the record alone counts; a picked task counts once). On such a
    root with several parts a part is busy, one task at a time, while a running, picked or blocked task with a slot on
    the root has it (task #0246). A task flagged `conflict` (ADR 0031) is held first. In a team (task #0264) `others`
    (other owners' in-progress tasks) hold only by a contract conflict, and `slots` ({id: meta}, default metas: the
    tasks that are mine or unowned) are the only ones whose `worktree` record counts."""
    if task.get(FLAG):
        return "conflict (tasks.py sync --resolve)"
    slots = metas if slots is None else slots
    name = lambda r: alias.get(r, r)
    root = root or {}
    cap = cap or {}
    roots = lambda t: [root.get(r, r) for r in t.get("repos", [])]
    multi = {g for g in cap if list(root.values()).count(g) > 1}
    exclusive = lambda r: root.get(r, r) not in cap or root.get(r, r) in multi
    kind = lambda r: "part" if root.get(r, r) in multi else "repo"
    repos = task.get("repos", [])
    for g in dict.fromkeys(roots(task)):
        if g in cap:
            users = [f"{o['id']} {'in progress' if o in running else 'picked'}" for o in running + picked
                     if g in roots(o)]
            users += [f"{o['id']} {o.get('status')} (holds {o['worktree'][g]})" for o in slots.values()
                      if o is not task and o not in running and o not in picked and g in (o.get("worktree") or {})
                      and (o.get("status") not in FINISHED or project_dir is None
                           or slot_exists(project_dir, o["worktree"][g]))]
            if len(users) >= cap[g]:
                return f"git root {g} full ({cap[g]} worktrees: " + ", ".join(users) + ")"
    for other in running:
        shared = [r for r in repos if r in other.get("repos", []) and exclusive(r)]
        if shared:
            return f"{kind(shared[0])} {name(shared[0])} busy ({other['id']} in progress)"
        if same := [g for g in roots(task) if g in roots(other) and g not in cap]:
            return f"git root {same[0]} busy ({other['id']} in progress)"
    for tid, other in sorted(slots.items(), key=lambda kv: id_key(kv[0])):
        if other is not task and other.get("status") == "blocked":
            if shared := [r for r in repos if r in other.get("repos", []) and root.get(r, r) in multi
                          and root.get(r, r) in (other.get("worktree") or {})]:
                return f"part {name(shared[0])} busy ({tid} blocked)"
    gated = bool(cfg.get("contracts"))
    contract = lambda other: registry.conflicts(cfg, task, other, metas) if gated else []
    for other in running + picked + list(others):
        if other in picked:
            shared = [r for r in repos if r in other.get("repos", []) and exclusive(r)]
            if shared:
                return f"shares {kind(shared[0])} {name(shared[0])} with {other['id']}"
            if same := [g for g in roots(task) if g in roots(other) and g not in cap]:
                return f"shares git root {same[0]} with {other['id']}"
            if not repos and not other.get("repos"):
                return f"coordinator slot taken by {other['id']}"
        if ids := contract(other):
            return f"contract {', '.join(ids)} with {other['id']} (no shared frozen ref)"
    return None


def _touch_overlap(mine, theirs):
    """The shorter of each pair of paths that are equal or where one is a directory prefix of the other."""
    out = []
    for a in mine:
        for b in theirs:
            x, y = sorted((a, b), key=lambda p: len(p.rstrip("/")))
            if y.rstrip("/") == x.rstrip("/") or y.startswith(x.rstrip("/") + "/"):
                out.append(x)
    return list(dict.fromkeys(out))


def _unmerged_why(project_dir, cfg, metas, meta):
    """`; dependency <id> not merged (<ref>)` per root of a ready task that would stack on a done, unmerged
    dependency (worktree.stack_start, task #0299); '' when none."""
    try:
        stacked = stack_start(project_dir, cfg, metas, meta)
    except TaskError:
        return "; done dependencies not merged and diverging (one parent only)"
    return "".join(f"; dependency {dep} not merged ({ref})" for ref in stacked.values()
                   if (dep := dependency_of(metas, meta, ref)))


def queue(metas, scope=None, cfg=None, me=None, project_dir=None):
    """The planning queue (same rules as `next`): every ready task with a one-line reason, ordered by how many tasks
    wait on it (unblocks(), most first) then by id; the parallel set, picked greedily in that order: ready tasks that touch no repo of an in-progress work task (1 agent per repo;
    parts of one git root count as one repo, ADR 0026; a root with repos[].worktrees: N takes up to N tasks,
    ADR 0029, one per part of a monorepo root, task #0246), share no repo or git root with each other (tasks without repos share the coordinator's slot) and, with `contracts` in
    cfg, have no contract conflict with an in-progress or picked task (ADR 0013 section 3); first = the first
    of that set; held: {id: reason} for every other ready task; what the rest wait on, ready milestones without tasks, ideas (not plannable work yet), and replan:
    unfinished tasks with a dependency that is abandoned or does not exist (never waited on, never unblocked).
    Each task's state comes from readiness(); with `project_dir`, a ready task's why names a done dependency whose
    branch is not merged (_unmerged_why). `project_dir`: also where a done or abandoned task's slot dir is looked
    up (held_reason). `me` (a team, ADR 0031, task #0264): only work tasks owned by me or by
    nobody run; other owners' in-progress work tasks never hold (except a contract conflict) and are listed in
    also_in_progress; overlaps warns of a picked task on their repo and of intersecting `touched` paths."""
    parents = work_parents(metas)
    cfg = cfg or {}
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    root = {r["name"]: r.get("git_root") or r.get("path", r["name"]) for r in cfg.get("repos", [])}
    cap = {root[r["name"]]: r["worktrees"] for r in cfg.get("repos", []) if r.get("worktrees")}
    if cfg.get("contracts"):
        try:
            registry.load(cfg)
        except registry.ContractError as exc:
            raise TaskError("contracts: the registry is invalid:\n  " + str(exc).replace("\n", "\n  ")) from None
    waiting, needs_planning, ready, ideas, replan = {}, [], [], [], {}
    for tid, meta in sorted(metas.items(), key=lambda kv: id_key(kv[0])):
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
            if project_dir and meta.get("branch") and any(metas.get(i, {}).get("status") == "done"
                                                          and metas[i].get("branch") for i in own):
                why += _unmerged_why(project_dir, cfg, metas, meta)
            ready.append({**entry, "type": meta.get("type"), "repos": repos, "why": why})
    counts = unblocks(metas)
    ready.sort(key=lambda t: -counts.get(t["id"], 0))  # stable: ties keep id order
    for t in ready:
        if n := counts.get(t["id"]):
            t["why"] += f"; unblocks {n}"
    mine = lambda m: me is None or not m.get("owner") or m["owner"] == me
    work = [m for tid, m in sorted(metas.items(), key=lambda kv: id_key(kv[0])) if m.get("status") == "in_progress"
            and m.get("type") not in PLANNING_TYPES and tid not in parents]
    running = [m for m in work if mine(m)]
    others = [m for m in work if not mine(m)]
    slots = {tid: m for tid, m in metas.items() if mine(m)}
    parallel, held, picked = [], {}, []
    for t in ready:
        why = held_reason(cfg, metas[t["id"]], running, picked, metas, alias, root, cap, others, slots,
                          project_dir)
        if why:
            held[t["id"]] = why
        else:
            parallel.append(t["id"])
            picked.append(metas[t["id"]])
    first = parallel[0] if parallel else None
    out = {"first": first, "ready": ready, "parallel": parallel, "held": held, "waiting": waiting,
           "needs_planning": needs_planning, "ideas": ideas, "replan": replan}
    if me is None:
        return out
    multi = {g for g in cap if list(root.values()).count(g) > 1}
    overlaps = []
    for p in picked:
        for o in others:
            if shared := [r for r in p.get("repos", []) if r in o.get("repos", [])]:
                kind = "part" if root.get(shared[0], shared[0]) in multi else "repo"
                overlaps.append(f"{p['id']} shares {kind} {alias.get(shared[0], shared[0])} with {o['id']} "
                                f"({label(o['owner'])}, in progress)")
    for m in running:
        for o in others:
            if paths := _touch_overlap(m.get("touched") or [], o.get("touched") or []):
                overlaps.append(f"{m['id']} and {o['id']} ({label(o['owner'])}) both touch {', '.join(paths)}")
    also = [{"id": o["id"], "title": o.get("title"), "owner": label(o["owner"]), "repos": o.get("repos", []),
             "touched": o.get("touched", [])} for o in others]
    return {**out, "also_in_progress": also, "overlaps": overlaps}


def after_close(metas, cfg, meta, me=None, project_dir=None):
    """What closing this task unlocks: its parent when every child is finished (the coordinator checks the
    parent's exit criteria and closes it; ideas under it do not count; never the Backlog, ADR 0030), plus the queue
    (ready/parallel/held/needs_planning) and replan: tasks whose dependency is abandoned or missing. `me`,
    `project_dir`: as in queue."""
    out = {"parent_complete": None}
    parent = meta.get("parent")
    if parent and metas.get(parent, {}).get("status") not in FINISHED and metas.get(parent, {}).get("type") != BACKLOG:
        kids = [m for m in metas.values() if m.get("parent") == parent and m.get("status") != "idea"]
        if kids and all(m.get("status") in FINISHED for m in kids):
            p = metas[parent]
            out["parent_complete"] = {"id": parent, "title": p.get("title"), "type": p.get("type")}
    q = queue(metas, cfg=cfg, me=me, project_dir=project_dir)
    out.update(ready=q["ready"], parallel=q["parallel"], held=q["held"], needs_planning=q["needs_planning"], replan=q["replan"])
    return out
