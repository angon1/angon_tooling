"""Task operations: create, batch-create, update, close (each holds task_lock for the whole operation, including the map
rebuild), plus the composed reads `next` and `show`. Each returns the dict the CLI prints; a refusal raises
TaskError before anything is written. With the `team` key, create (new, new-batch), claim and release run as team
transactions (team.py), which hold task_lock themselves: their ops call the lock-free _new, _new_batch and _update and
rebuild the maps afterwards."""
import datetime as dt
import json
import os
import re
import shutil
from pathlib import Path

from angon.contracts import check, registry
from angon.tasks import gate, team, worktree
from angon.tasks.graph import after_close, ancestors, check_contracts, check_links, queue, work_parents
from angon.tasks.mapfile import build_map
from angon.tasks.team_merge import FLAG
from angon.tasks.store import (BACKLOG, FINISHED, ID_RE, PLANNING_TYPES, SOURCES, TaskError, all_meta,
                               append_to_section, check_model, check_type, create_task, derive_branch, ensure_backlog,
                               find_task, id_key, load_config,
                               normalize_repos, now, read_meta, refresh_memo_header, resolve_ids, slugify, task_dirs,
                               task_id_of, task_lock, ticket_of, write_meta)

BATCH_KEYS = {"ref", "slug", "title", "type", "repos", "depends_on", "description", "goal", "acceptance",
              "context", "external_ref", "contract", "contract_ref", "model", "status"}


def contract_registry(cfg):
    """{id: Contract} of the config; an invalid registry is a TaskError."""
    try:
        return registry.load(cfg)
    except registry.ContractError as exc:
        raise TaskError("contracts: the registry is invalid:\n  " + str(exc).replace("\n", "\n  ")) from None


def resolve_refs(tasks_root, contract_ref):
    """{contract id: "base" | task id in any form} -> {contract id: "base" | "NNNN"} of existing tasks."""
    return {cid: ref if ref == "base" else task_id_of(find_task(tasks_root, ref).name)
            for cid, ref in contract_ref.items()}


def ref_tasks(contract_ref):
    """The task ids a contract_ref points at: setting a ref adds them to depends_on (ADR 0013 section 2)."""
    return {ref for ref in contract_ref.values() if ref != "base"}


def new_task(tasks_root, project_dir, *, slug, title=None, type=None, repos=(), branch=None, description=None,
             status="in_progress", parent=None, depends_on=None, insert_before=None, source="chat",
             external_ref=None, contract=None, contract_ref=None, model=None, ticket=None, materials=None,
             stack=False):
    """Create one task. ticket: an external ticket number that becomes the id (ADR 0024); a task whose parent is a
    ticket-scheme task gets the id '<ticket>-N'. repos: names or aliases; depends_on: ids in any form. insert_before: the new task takes
    that task's place in the dependency chain (inherits its depends_on unless given; that task then depends on
    the new one). contract: contract ids this contract task freezes; contract_ref: {contract id: task id |
    "base"}, each referenced task is added to depends_on. model: the specialist's Agent model (store.MODELS).
    materials: a folder the user filled by hand, moved into <task dir>/materials/ and named in the memo's Context.
    An idea without a parent (not a roadmap/milestone) goes under the Backlog (store.ensure_backlog, ADR 0030).
    With the `team` key a create transaction (_team_create): in progress, the task is owned by the developer; the
    materials folder is copied in and removed only once the task is published. stack: record the start point on an
    unmerged dependency (worktree.stack_choice, task #0287); in progress only."""
    check_stack(stack, status)
    kw = dict(slug=slug, title=title, type=type, repos=repos, branch=branch, description=description, status=status,
              parent=parent, depends_on=depends_on, insert_before=insert_before, source=source,
              external_ref=external_ref, contract=contract, contract_ref=contract_ref, model=model, ticket=ticket,
              materials=materials, stack=stack)
    backend = team.backend_for(project_dir)
    if backend:
        owner = backend.me() if status == "in_progress" else None
        out = _team_create(tasks_root, project_dir, backend, f"new {slug}",
                           lambda: _new(tasks_root, project_dir, owner=owner, move_materials=False, **kw))
        if materials:
            shutil.rmtree(Path(materials).resolve())
        return out
    with task_lock(tasks_root):
        tasks_root.mkdir(exist_ok=True)
        out = _new(tasks_root, project_dir, **kw)
        build_map(tasks_root, project_dir)
    return out


def _new(tasks_root, project_dir, *, slug, title, type, repos, branch, description, status, parent, depends_on,
         insert_before, source, external_ref, contract, contract_ref, model, ticket, materials, owner=None,
         move_materials=True, stack=False):
    """new_task without task_lock and the map rebuild (the caller holds the lock: solo, or a team transaction).
    owner: the owner a team create sets; move_materials False copies the folder (a team round may be undone)."""
    if parent:
        find_task(tasks_root, parent)
    deps = resolve_ids(tasks_root, depends_on or [])  # fail before allocating a number
    cfg = load_config(project_dir)
    contract = dict.fromkeys(contract or [])
    refs = resolve_refs(tasks_root, contract_ref or {})
    if contract or refs:
        check_contracts(contract_registry(cfg), all_meta(tasks_root), contract, refs)
    before = None
    if insert_before:
        before = find_task(tasks_root, insert_before)
        team.check_owner(project_dir, read_meta(before))  # <before> takes the new task in its depends_on
        if not depends_on:  # take the place of <before> in the chain
            deps = read_meta(before).get("depends_on", [])
    deps = sorted(set(deps) | ref_tasks(refs), key=id_key)
    if insert_before:
        # <before> will depend on the new task
        check_links(all_meta(tasks_root), task_id_of(before.name), None, deps)
    check_type(cfg, type)
    check_model(model)
    if type in PLANNING_TYPES and repos:
        raise TaskError(f"a {type} is a plan container: it has no repos (its tasks do)")
    src = check_materials(tasks_root, project_dir, cfg, materials) if materials else None
    stacked, unmerged = {}, {}
    if status == "in_progress" and deps:  # W8: refuse diverging dependencies before anything is created
        draft = {"id": "new", "type": type, "slug": slug, "repos": normalize_repos(cfg, repos), "depends_on": deps}
        draft["branch"] = branch or derive_branch(draft, cfg)
        stacked, unmerged = worktree.stack_choice(project_dir, cfg, all_meta(tasks_root), draft, stack)
    if source == "chat" and (src or ticket is not None):
        source = "materials" if src else None  # a ticket task defaults to source tracker (create_task)
    if status == "idea" and not parent and type not in PLANNING_TYPES:  # ADR 0030
        parent = ensure_backlog(tasks_root, project_dir)
    d, meta = create_task(tasks_root, project_dir, {
        "slug": slug, "title": title, "type": type, "status": status, "repos": list(repos), "branch": branch,
        "description": description, "parent": task_id_of(parent) if parent else None,
        "depends_on": deps, "source": source,
        "external_ref": external_ref, "ticket": ticket, "contract": contract, "contract_ref": refs, "model": model,
        "owner": owner, "context": [f"materials/ (moved from {src})"] if src else None})
    if src:
        if move_materials:
            shutil.move(src, d / "materials")
        else:
            shutil.copytree(src, d / "materials")
    if stacked:
        meta["start_point"] = stacked
        write_meta(d, meta)
    out = {"task_dir": str(d.relative_to(project_dir)), **meta, **branch_output(load_config(project_dir), meta)}
    if unmerged:
        out["unmerged_dependency"] = unmerged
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
    return out


def _team_create(tasks_root, project_dir, backend, what, create):
    """Run `create` (a lock-free _new / _new_batch) as a team transaction (ADR 0031): ids are allocated on the
    freshly pulled state. After an undone round the task dirs and tasks/.ids reservations that round made are removed
    (git does not track empty subdirs, tmp/ or .ids), so the re-run leaves no gap and no stray dir. Maps rebuilt after."""
    made = {}

    def op():
        made["before"] = _created(tasks_root)
        return create()

    def rollback():
        dirs, ids = _created(tasks_root)
        for d in dirs - made["before"][0]:
            shutil.rmtree(d)
        for p in ids - made["before"][1]:
            p.rmdir()

    try:
        return team.transaction(backend, op, what, rollback=rollback)[0]
    finally:
        build_map(tasks_root, project_dir)


def _created(tasks_root):
    """(task dirs, tasks/.ids entries): what a create adds."""
    ids = tasks_root / ".ids"
    return set(task_dirs(tasks_root)), set(ids.iterdir()) if ids.exists() else set()


def check_materials(tasks_root, project_dir, cfg, materials):
    """The resolved materials folder; a missing one, one inside a repo or tasks/, one holding project_dir or a direct
    child of project_dir (tooling, repo, notes, docs) is refused (moving it would take tracked, task or tooling
    files along)."""
    src = Path(materials).resolve()
    if not src.is_dir():
        raise TaskError(f"--materials {materials}: not a folder")
    roots = [tasks_root.resolve(), *(gate.repo_path(project_dir, cfg, r["name"]).resolve() for r in cfg.get("repos", []))]
    root = Path(project_dir).resolve()
    if root.is_relative_to(src) or src.parent == root or any(src.is_relative_to(r) for r in roots):
        raise TaskError(f"--materials {materials}: inside a repo or tasks/, or holding or directly inside "
                        "project_dir; use a subfolder (e.g. notes/inbox/x) or a folder outside project_dir")
    return src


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
    parent_ticket = None
    if plan.get("parent"):
        p = plan["parent"]
        if set(p) - BATCH_KEYS - {"status"} or not p.get("slug"):
            raise TaskError("parent: needs a 'slug'; allowed keys: slug, title, type, description, goal, context, "
                            "external_ref")
        slugify(p["slug"])
        check_type(cfg, p.get("type", "feature"), "parent: ")
    elif plan.get("parent_id"):
        parent_ticket = ticket_of(read_meta(find_task(tasks_root, str(plan["parent_id"]))))
    refs = set()
    holders = all_meta(tasks_root)  # tasks a contract_ref may point at; plan refs join as they are checked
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
        check_model(t.get("model"), f"{where}: ")
        if t.get("status", "planned") not in ("planned", "idea"):
            raise TaskError(f"{where}: status must be planned or idea")
        if t.get("status") == "idea" and t.get("type") not in PLANNING_TYPES and not (
                plan.get("parent") or plan.get("parent_id")):  # ADR 0030: a parentless idea lives under the Backlog
            raise TaskError(f"{where}: an idea needs a parent in a batch (or tasks.py new --status idea: Backlog)")
        if parent_ticket and t.get("external_ref") not in (None, parent_ticket):
            raise TaskError(f"{where}: a task under ticket {parent_ticket} has external_ref {parent_ticket}, "
                            f"not {t['external_ref']!r}")
        if not isinstance(t.get("depends_on", []), list):
            raise TaskError(f"{where}: 'depends_on' must be a list")
        for dep in t.get("depends_on", []):
            if isinstance(dep, int) and not isinstance(dep, bool):
                if dep not in refs:
                    raise TaskError(f"{where}: depends_on ref {dep} must be an earlier task in the list")
            elif isinstance(dep, str) and ID_RE.fullmatch(dep):
                find_task(tasks_root, dep)  # an existing task id
            else:
                raise TaskError(f'{where}: depends_on {dep!r}: use 1 for a batch ref or "0001" for an existing task')
        if t.get("type") in PLANNING_TYPES and t.get("repos"):
            raise TaskError(f"{where}: a {t['type']} is a plan container: it has no repos (its tasks do)")
        if not isinstance(t.get("repos", []), list) or not isinstance(t.get("acceptance", []), list):
            raise TaskError(f"{where}: 'repos' and 'acceptance' must be lists")
        normalize_repos(cfg, t.get("repos", []))
        _validate_batch_contracts(tasks_root, cfg, t, where, refs, holders)
        refs.add(t["ref"])
        holders[t["ref"]] = {"contract": dict.fromkeys(t.get("contract", []))}


def _validate_batch_contracts(tasks_root, cfg, t, where, refs, holders):
    """`contract` is a list of ids; `contract_ref` maps an id to an earlier ref, an existing "NNNN" or "base"."""
    contract, cref = t.get("contract", []), t.get("contract_ref", {})
    if not isinstance(contract, list) or not all(isinstance(c, str) for c in contract):
        raise TaskError(f"{where}: 'contract' must be a list of contract ids")
    if not isinstance(cref, dict):
        raise TaskError(f'{where}: \'contract_ref\' must be a map {{"<contract id>": <ref> | "0001" | "base"}}')
    for cid, ref in cref.items():
        if isinstance(ref, int) and not isinstance(ref, bool):
            if ref not in refs:
                raise TaskError(f"{where}: contract_ref.{cid} ref {ref} must be an earlier task in the list")
        elif isinstance(ref, str) and ID_RE.fullmatch(ref):
            find_task(tasks_root, ref)
        elif ref != "base":
            raise TaskError(f'{where}: contract_ref.{cid} {ref!r}: use 1 for a batch ref, "0001" for an existing '
                            'task or "base"')
    if contract or cref:
        try:
            check_contracts(contract_registry(cfg), holders, dict.fromkeys(contract), cref)
        except TaskError as exc:
            raise TaskError(f"{where}: {exc}") from None


def new_batch(tasks_root, project_dir, plan):
    """Create a planned feature from a plan dict (contract in the tasks.py docstring): an optional parent plus
    children. The whole plan is validated first: a bad plan creates nothing. With the `team` key a create
    transaction (_team_create): the refs resolve to the ids of the published round."""
    backend = team.backend_for(project_dir)
    if backend:
        return _team_create(tasks_root, project_dir, backend, f"new-batch {len(plan.get('tasks') or [])} tasks",
                            lambda: _new_batch(tasks_root, project_dir, plan))
    with task_lock(tasks_root):
        tasks_root.mkdir(exist_ok=True)
        result = _new_batch(tasks_root, project_dir, plan)
        build_map(tasks_root, project_dir)
    return result


def _new_batch(tasks_root, project_dir, plan):
    """new_batch without task_lock and the map rebuild (the caller holds the lock: solo, or a team transaction)."""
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
        cref = {cid: ids[r] if isinstance(r, int) else r for cid, r in t.get("contract_ref", {}).items()}
        deps = sorted({ids[d] if isinstance(d, int) else d for d in t.get("depends_on", [])} | ref_tasks(cref),
                      key=id_key)
        d, meta = create_task(tasks_root, project_dir, {
            **t, "status": t.get("status", "planned"), "parent": parent_id, "depends_on": deps, "source": source,
            "contract": dict.fromkeys(t.get("contract", [])), "contract_ref": cref})
        ids[t["ref"]] = meta["id"]
        rows.append({"ref": t["ref"], "id": meta["id"], "task_dir": str(d.relative_to(project_dir)),
                     "title": meta["title"], "branch": meta["branch"], "depends_on": deps})
    rewrite_plan_refs(tasks_root, ids)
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
                repos=None, type=None, touch=None, parent=None, depends_on=None, external_ref=None, contract=None,
                contract_ref=None, model=None, stack=False):
    """Change one task. None leaves a field as it is; for parent, external_ref and model "" clears it; repos and
    depends_on replace the list ([] clears it); touch appends paths not yet listed. contract (ids) and
    contract_ref ({id: task id | "base"}) replace the key ([] / {} remove it): a frozen hash is kept and cannot be
    removed; each referenced task is added to depends_on. type is checked as in new_task and can change only while
    the task is an idea or planned; a repos or type change re-derives a derived (or missing) branch, a branch set by
    hand stays. status done is refused (close_task);
    abandoned adds after_close (its worktree slot stays: `tasks.py worktree remove`); in_progress starts planned
    ancestors. A repos or branch change that would leave a recorded worktree slot behind is refused (ADR 0029).
    With the `team` key status in_progress is a claim (claim_task). stack: with status in_progress, record the start
    point on an unmerged dependency (worktree.stack_choice, task #0287)."""
    check_stack(stack, status)
    if status == "in_progress" and team.backend_for(project_dir):
        return claim_task(tasks_root, project_dir, task, title=title, description=description, branch=branch,
                          repos=repos, type=type, touch=touch, parent=parent, depends_on=depends_on,
                          external_ref=external_ref, contract=contract, contract_ref=contract_ref, model=model,
                          stack=stack)
    with task_lock(tasks_root):
        out = _update(tasks_root, project_dir, task, status=status, title=title, description=description,
                      branch=branch, repos=repos, type=type, touch=touch, parent=parent, depends_on=depends_on,
                      external_ref=external_ref, contract=contract, contract_ref=contract_ref, model=model,
                      stack=stack)
        build_map(tasks_root, project_dir)
    return out


def check_stack(stack, status):
    """--stack belongs to the move to in_progress (task #0287)."""
    if stack and status != "in_progress":
        raise TaskError("--stack needs --status in_progress: it stacks the task on an unmerged dependency as it starts")


def _update(tasks_root, project_dir, task, *, status=None, title=None, description=None, branch=None, repos=None,
            type=None, touch=None, parent=None, depends_on=None, external_ref=None, contract=None, contract_ref=None,
            model=None, claim_by=None, stack=False):
    """update_task without task_lock and the map rebuild (the caller holds the lock: solo, or a team transaction).
    claim_by: the owner a claim sets; a new owner drops the previous owner's `worktree` (a slot on their machine)."""
    d = find_task(tasks_root, task)
    meta = read_meta(d)
    if not meta:
        raise TaskError(f"{d}/task.json missing")
    if claim_by is None:  # a claim checks the owner itself (claim_task)
        team.check_owner(project_dir, meta)
    if status == "done":
        raise TaskError("done comes only from `tasks.py close <id>` (it runs the close checks, ADR 0013); "
                        "update sets the other statuses")
    if status:
        meta["status"] = status
        meta.pop("closed", None)
    if claim_by:
        if meta.get("owner") not in (None, claim_by):
            meta.pop("worktree", None)
        meta["owner"] = claim_by
    if description is not None:
        meta["description"] = description
    if title:
        meta["title"] = title
    cfg = load_config(project_dir)
    old_branch = meta.get("branch")
    old_derived = derive_branch(meta, cfg)
    if type is not None and type != meta.get("type"):
        if meta.get("type") == BACKLOG:
            raise TaskError(f"task {meta['id']} is the Backlog: only the tooling manages it, its type cannot change")
        check_type(cfg, type)
        if meta.get("status") not in ("idea", "planned"):
            raise TaskError(f"task {meta['id']} is {meta.get('status')}: its type (and branch) can change only "
                            "while it is an idea or planned")
        meta["type"] = type
    if repos is not None:
        meta["repos"] = normalize_repos(cfg, repos)
    if meta.get("type") in PLANNING_TYPES and meta.get("repos"):
        raise TaskError(f"a {meta['type']} is a plan container: it has no repos (its tasks do)")
    if repos is not None or type is not None:
        derived = derive_branch(meta, cfg)
        by_hand = old_branch and old_branch != old_derived
        meta["branch"] = (old_branch if by_hand else derived) if derived else None
    if branch:
        meta["branch"] = branch
    orphaned = {root: slot for root, slot in (meta.get("worktree") or {}).items()
                if root not in gate.worktree_dirs(cfg, meta) or meta.get("branch") != old_branch}
    if orphaned:
        root, slot = next(iter(orphaned.items()))
        raise TaskError(f"task {meta['id']} has worktree {slot} on {root}: the new repos or branch would leave "
                        f"it behind; tasks.py worktree remove {meta['id']} first (then worktree add again)")
    if parent is not None:
        meta["parent"] = task_id_of(parent) if parent else None
        if meta["parent"]:
            find_task(tasks_root, meta["parent"])
    if depends_on is not None:
        meta["depends_on"] = resolve_ids(tasks_root, depends_on)
    if external_ref is not None:
        if ticket_of(meta) and external_ref != ticket_of(meta):
            raise TaskError(f"task {meta['id']} belongs to ticket {ticket_of(meta)}: its external_ref is the "
                            "ticket and cannot change (ADR 0024)")
        meta["external_ref"] = external_ref or None
    if model is not None:
        check_model(model or None)
        meta.pop("model", None)
        if model:
            meta["model"] = model
    if contract is not None or contract_ref is not None:
        _update_contract_keys(tasks_root, cfg, meta, contract, contract_ref)
    check_links(all_meta(tasks_root), meta["id"], meta.get("parent"), meta.get("depends_on", []))
    for t in touch or []:
        if t and t not in meta["touched"]:
            meta["touched"].append(t)
    unmerged = {}
    if status == "in_progress":  # W8: the start point of a branch not created yet (ADR 0029 decision 11)
        stacked, unmerged = worktree.stack_choice(project_dir, cfg, all_meta(tasks_root), meta, stack)
        meta.pop("start_point", None)
        if stacked:
            meta["start_point"] = stacked
    write_meta(d, meta)
    refresh_memo_header(d, meta)
    started, not_started = start_ancestors(tasks_root, meta)
    out = {**meta, **branch_output(cfg, meta)} if status == "in_progress" else dict(meta)
    if unmerged:
        out["unmerged_dependency"] = unmerged
    if started:
        out["containers_started"] = started
    if not_started:
        out["containers_not_started"] = not_started
    if status in FINISHED:
        out["after_close"] = after_close(all_meta(tasks_root), load_config(project_dir), meta, team.me(project_dir),
                                       project_dir)
    return out


def claim_task(tasks_root, project_dir, task, *, take_over=None, **update):
    """Start a task in a team project (ADR 0031): a claim transaction that pulls, checks that the task has no owner
    or is mine, sets owner, status in_progress and the planned ancestors (_update with `update`), and publishes.
    Another owner: the local changes to the task dir are set aside (Backend.set_aside) and TaskError `claimed by
    <owner>`; take_over (the reason) claims it anyway and logs the reason in the memo's Progress log."""
    backend = team_backend(project_dir, "claim")
    me = backend.me()
    task_id = task_id_of(task)  # resolved inside op, after its pull: the task may come from another machine

    def op():
        d = find_task(tasks_root, task_id)
        owner = (read_meta(d) or {}).get("owner")
        if owner not in (None, me) and not take_over:
            kept = backend.set_aside(str(d.relative_to(project_dir)))
            raise TaskError(f"task {task_id} is claimed by {team.label(owner)} ({owner})"
                            + (f"; your local changes to it are kept in {kept.relative_to(backend.dir)}/" if kept else "")
                            + f"; pick another task (tasks.py next) or, with the user's ok, "
                              f"tasks.py claim {task_id} --take-over --reason \"...\"")
        out = _update(tasks_root, project_dir, task_id, status="in_progress", claim_by=me, **update)
        if take_over and owner not in (None, me):
            append_to_section(d, "Progress log", [f"- {now()[:16].replace('T', ' ')}: taken over from "
                                                  f"{team.label(owner)} by {team.label(me)}: {take_over}"])
        return out

    try:
        return backend.claim(task_id, op, take_over=bool(take_over))[0]
    finally:
        build_map(tasks_root, project_dir)


def release_task(tasks_root, project_dir, task):
    """Give a claimed task up (team transaction, its owner only): remove `owner`; in_progress returns to planned.
    Refused for a finished task and while a worktree slot is recorded."""
    backend = team_backend(project_dir, "release")
    me = backend.me()
    task_id = task_id_of(find_task(tasks_root, task).name)

    def op():
        d = find_task(tasks_root, task_id)
        meta = read_meta(d)
        owner = meta.get("owner")
        if not owner:
            raise TaskError(f"task {task_id} is not claimed: nothing to release")
        if owner != me:
            raise TaskError(f"task {task_id} is owned by {team.label(owner)} ({owner}): only its owner releases it "
                            f"(tasks.py claim {task_id} --take-over --reason \"...\" takes it over)")
        if meta.get("status") in FINISHED:
            raise TaskError(f"task {task_id} is {meta['status']}: a finished task keeps its owner")
        if meta.get("worktree"):
            raise TaskError(f"task {task_id} records worktree slots: tasks.py worktree remove {task_id} first")
        meta.pop("owner")
        if meta.get("status") == "in_progress":
            meta["status"] = "planned"
        write_meta(d, meta)
        return meta

    try:
        return backend.release(task_id, op)[0]
    finally:
        build_map(tasks_root, project_dir)


def resolve_task(tasks_root, project_dir, task):
    """`tasks.py sync --resolve <id|notes>` (ADR 0031): a transaction that clears the task's `conflict` flag (its owner,
    or anyone for an unowned task) and, once published, deletes its `.conflicts/`. `notes` deletes notes/.conflicts/
    (the notes flag). No flag: TaskError."""
    backend = team_backend(project_dir, "sync --resolve")
    if task == "notes":
        kept = project_dir / "notes" / ".conflicts"
        if not kept.is_dir():
            raise TaskError("notes/.conflicts/ does not exist: nothing to resolve")
        shutil.rmtree(kept)
        return {"resolved": "notes", "removed": "notes/.conflicts/"}
    me = backend.me()
    task_id = task_id_of(find_task(tasks_root, task).name)

    def op():
        d = find_task(tasks_root, task_id)
        meta = read_meta(d)
        if not meta.get(FLAG):
            raise TaskError(f"task {task_id} has no conflict flag: nothing to resolve")
        owner = meta.get("owner")
        if owner not in (None, me):
            raise TaskError(f"task {task_id} is owned by {team.label(owner)} ({owner}): only its owner resolves it")
        meta.pop(FLAG)
        write_meta(d, meta)
        return d

    try:
        d = team.transaction(backend, op, f"resolve {task_id}")[0]
    finally:
        build_map(tasks_root, project_dir)
    kept = d / ".conflicts"
    removed = f"{kept.relative_to(project_dir)}/" if kept.is_dir() else None
    shutil.rmtree(kept, ignore_errors=True)  # only after the publish: offline, the copies stay with the flag
    return {"resolved": task_id, "removed": removed}


def sync_team(tasks_root, project_dir, what, publish=True, backend=None):
    """A team sync point (ADR 0031 decision 4, task #0265): pull the team repo and, with `publish`, publish it (a
    transaction), then rebuild the derived files. None without the `team` key. Returns {"synced": True, **the pull,
    "published", "rounds"} (pull only: no published/rounds), or when the remote is unreachable {"synced": False,
    "offline": True, "unpublished": n, "error"}: nothing lost. Any other TeamError is raised."""
    backend = backend or team.backend_for(project_dir)
    if backend is None:
        return None
    try:
        if publish:
            published, rounds = team.transaction(backend, backend.unpublished, what)
            return {"synced": True, **backend.last_pull, "published": published, "rounds": rounds}
        with task_lock(tasks_root):
            return {"synced": True, **backend.pull(what)}
    except team.TeamOffline as exc:
        return {"synced": False, "offline": True, "unpublished": backend.unpublished(), "error": str(exc)}
    finally:
        build_map(tasks_root, project_dir)


def team_backend(project_dir, cmd):
    """The team backend; TaskError in a solo project."""
    backend = team.backend_for(project_dir)
    if backend is None:
        raise TaskError(f"{cmd} needs the team config key (ADR 0031); in this project `tasks.py update <id> "
                        "--status in_progress` starts a task")
    return backend


def _update_contract_keys(tasks_root, cfg, meta, contract, contract_ref):
    """Set contract / contract_ref on meta (in place) and validate the result."""
    if contract is not None:
        old = meta.get("contract") or {}
        frozen = [cid for cid, sha in old.items() if sha and cid not in contract]
        if frozen:
            raise TaskError(f"contract.{frozen[0]} is frozen (immutable): a further change is a new contract task")
        meta["contract"] = {cid: old.get(cid) for cid in contract}
    if contract_ref is not None:
        meta["contract_ref"] = resolve_refs(tasks_root, contract_ref)
        meta["depends_on"] = sorted(set(meta.get("depends_on", [])) | ref_tasks(meta["contract_ref"]))
    for key in ("contract", "contract_ref"):
        if not meta.get(key):
            meta.pop(key, None)
    check_contracts(contract_registry(cfg), all_meta(tasks_root), meta.get("contract") or {},
                    meta.get("contract_ref") or {})


def start_ancestors(tasks_root, meta):
    """A task that is in progress starts its planned parent, grandparent, ... (milestone -> roadmap); a Backlog
    ancestor is never started nor reported (ADR 0030).
    Returns (ids it started, {id: status} of idea/blocked ancestors it left alone), nearest first.
    The caller holds task_lock."""
    if meta.get("status") != "in_progress":
        return [], {}
    metas = all_meta(tasks_root)
    ups = [(a, metas.get(a, {}).get("status")) for a in ancestors(metas, meta["id"])
           if metas.get(a, {}).get("type") != BACKLOG]
    started = [a for a, st in ups if st == "planned"]
    for a in started:
        write_meta(find_task(tasks_root, a), {**metas[a], "status": "in_progress"})
    return started, {a: st for a, st in ups if st in ("idea", "blocked")}


def next_report(tasks_root, project_dir, parent=None):
    """`next`: the first planned work task (most tasks unblocked, then lowest id: graph.unblocks) whose dependencies (own + ancestors') are done and that can
    start now (no busy repo, no contract conflict: graph.queue), plus the queue. Parents and planning items (roadmap, milestone) are never next; a ready milestone without tasks is
    in needs_planning. parent limits it to that task's descendants. In a team (ADR 0031, task #0264) only my or unowned
    tasks run; also_in_progress and overlaps show other developers' work. A team pulls first (task #0265); a failed
    pull is not fatal: the queue of the local state, plus stale_since (the last sync, None: never) and sync_error."""
    backend, error = team.backend_for(project_dir), None
    if backend:
        try:
            synced = sync_team(tasks_root, project_dir, "next", publish=False, backend=backend)
            error = None if synced["synced"] else synced["error"]
        except team.TeamError as exc:
            error = str(exc)
    metas = all_meta(tasks_root) if tasks_root.exists() else {}
    q = queue(metas, task_id_of(parent) if parent else None, load_config(project_dir), team.me(project_dir),
              project_dir)
    nxt = None
    if q["first"]:
        d = find_task(tasks_root, q["first"])
        nxt = {"task_dir": str(d.relative_to(project_dir)), **metas[q["first"]]}
    # ready: dependencies done; parallel: the subset that can start now together (graph.queue); held: why the rest not
    out = {"next": nxt, "ready": q["ready"], "parallel": q["parallel"], "held": q["held"], "waiting": q["waiting"],
           "needs_planning": q["needs_planning"], "ideas": q["ideas"], "replan": q["replan"]}
    if "also_in_progress" in q:
        out.update(also_in_progress=q["also_in_progress"], overlaps=q["overlaps"])
    busy = any(m.get("status") in ("in_progress", "blocked") and m.get("type") not in PLANNING_TYPES
               and m["id"] not in work_parents(metas) for m in metas.values())
    if not metas:
        out["message"] = ("no tasks yet: plan the project with /angon-plan-tasks --roadmap <description>, or start "
                          "one piece of work with /angon-new-task")
    elif not (q["ready"] or q["waiting"] or q["needs_planning"] or q["replan"] or busy):  # ideas are not queue
        out["message"] = "backlog done, waiting for new tasks"
    if error:
        at = backend.synced_at()
        out.update(stale_since=dt.datetime.fromtimestamp(at).isoformat(timespec="seconds") if at else None,
                   sync_error=error)
    return out


def show_task(tasks_root, project_dir, task):
    """task.json of one task plus its task_dir (relative to project_dir), branch_dirs and worktree_dirs
    (branch_output)."""
    d = find_task(tasks_root, task)
    meta = read_meta(d) or {}
    return {"task_dir": str(d.relative_to(project_dir)), **meta, **branch_output(load_config(project_dir), meta)}


def branch_output(cfg, meta):
    """{"branch_dirs": {dir: start point}} (gate.branch_dirs; the start: worktree.start_point, the stacked dependency
    branch or the repo's base) plus "worktree_dirs" (gate.worktree_dirs, ADR 0029) when it is non-empty."""
    repo_of = {gate.root_key(cfg, r): r for r in reversed(meta.get("repos") or [])}
    out = {"branch_dirs": {d: worktree.start_point(cfg, meta, repo_of[d]) for d in gate.branch_dirs(cfg, meta)}}
    wt = gate.worktree_dirs(cfg, meta)
    return {**out, "worktree_dirs": wt} if wt else out


def test_task(tasks_root, project_dir, task, repo=None, check_name=None):
    """`test` (ADR 0017): run the configured commands of the task's repos verbatim (default test and lint; check_name:
    test | lint | a close_check) and record each run in test_runs plus one line under the memo's ## Tests. The tree
    and HEAD are taken before a run; the commands run without task_lock (they can be slow). Full output goes to
    the task's logs/test_<alias>_<check>.log. Returns {"runs": [record + log + summary (+ tail when red)], "ok": all
    green}; the commands run in the task's working tree (gate.work_path: its worktree slot, ADR 0029); summary: the
    last 3 non-empty output lines (the runner's counts line). With VIRTUAL_ENV or CONDA_PREFIX
    set in the process env, the record and the memo line name it as `env` (that path only, no other env value)."""
    d = find_task(tasks_root, task)
    meta = read_meta(d) or {}
    team.check_owner(project_dir, meta)
    cfg = load_config(project_dir)
    repos = meta.get("repos") or []
    if repo:
        name = normalize_repos(cfg, [repo])[0]
        if name not in repos:
            raise TaskError(f"repo {name} is not in task {meta['id']} (repos: {', '.join(repos) or 'none'})")
        repos = [name]
    plan = []
    for name in repos:
        cmds = gate.commands(gate.repo_entry(cfg, name))
        picked = [check_name] if check_name else ["test", "lint"]
        plan += [(name, c, cmds[c]) for c in picked if c in cmds]
    if not plan:
        what = f"check {check_name}" if check_name else "test or lint command"
        raise TaskError(f"task {meta['id']}: no configured {what} in {', '.join(repos) or 'no repos'} "
                        "(repos[].test_command, lint_command, close_checks)")
    runs = []
    for name, c, cmd in plan:
        path = gate.work_path(project_dir, cfg, meta, name)
        gate.require_git(path, name)
        head, tree = gate._git_out(path, "rev-parse", "HEAD"), gate.tree_of(path, gate.part_prefix(cfg, name))
        proc = check.run_command(project_dir, name, path, cmd)
        log = d / "logs" / f"test_{gate.alias(cfg, name)}_{c}.log"
        log.parent.mkdir(exist_ok=True)
        log.write_text(proc.stdout + proc.stderr)
        rec = {"repo": name, "check": c, "cmd": cmd, "head_sha": head, "tree": tree, "ok": proc.returncode == 0,
               "at": now()}
        if tool_env := os.environ.get("VIRTUAL_ENV") or os.environ.get("CONDA_PREFIX"):
            rec["env"] = tool_env
        lines = (proc.stdout + proc.stderr).splitlines()
        out = {**rec, "log": str(log.relative_to(project_dir)),
               "summary": "\n".join([x for x in lines if x.strip()][-3:])}
        if not rec["ok"]:
            out["tail"] = "\n".join(lines[-20:])
        runs.append((rec, out))
    with task_lock(tasks_root):
        meta = read_meta(d)
        meta["test_runs"] = meta.get("test_runs", []) + [rec for rec, _ in runs]
        write_meta(d, meta)
        append_to_section(d, "Tests", [
            f"- {rec['at'][:16].replace('T', ' ')} tasks.py test: {rec['repo']} {rec['check']} "
            f"{'OK' if rec['ok'] else 'FAILED'} at {rec['head_sha'][:7]} — `{rec['cmd']}`"
            + (f" in env `{rec['env']}`" if rec.get("env") else "") for rec, _ in runs])
    return {"runs": [out for _, out in runs], "ok": all(rec["ok"] for rec, _ in runs)}


def skippable(cfg, meta):
    """The check names --skip accepts for this task: the built-in and contract command checks but gate.UNSKIPPABLE,
    plus every close_check configured in its repos."""
    return tuple(n for n in gate.RESERVED if n not in gate.UNSKIPPABLE) + tuple(
        c["name"] for r in meta.get("repos") or [] for c in gate.repo_entry(cfg, r).get("close_checks") or [])


def close_task(tasks_root, project_dir, task, *, additive=(), skip=(), reason=None):
    """`close`: the one way to `done` (ADR 0013 section 4, ADR 0017). A work task first passes the close gate
    (gate.gate_rows: green recorded runs at the branch tree, close checks by path, companion paths) and, with a
    `contracts` registry, the contract checks of check.task_check (generate/codegen only for repos with a diff);
    red: TaskError naming every failing check, nothing written. additive: contracts whose additive source change is
    accepted (recorded in the task's decisions.md); skip: checks by name not required or run (never test, lint or
    uncommitted; stored in close_skipped and listed as `skipped`); both need reason. Then a contract task freezes its
    contracts, the task becomes done (`closed`, after_close) and, with contracts, the binding check rewrites the
    state file. Containers: no checks. An abandoned task is refused. The checks run before task_lock is taken: their
    commands can be slow. Green: the task's worktree slots are removed first (worktree.remove, never --force; a
    dirty slot refuses close and nothing is written; the branch stays; listed as `worktree_removed`, ADR 0029; a slot
    not on the task's branch is left in place: `worktree_skipped`, task #0292)."""
    if (additive or skip) and not (reason or "").strip():
        raise TaskError("--additive and --skip need --reason")
    d = find_task(tasks_root, task)
    meta = read_meta(d)
    if not meta:
        raise TaskError(f"{d}/task.json missing")
    team.check_owner(project_dir, meta)
    if meta.get("status") == "done":
        raise TaskError(f"task {meta['id']} is already done")
    if meta.get("status") == "abandoned":
        raise TaskError(f"task {meta['id']} is abandoned: abandoned is final; reopen it with "
                        "`tasks.py update <id> --status in_progress` to deliver it")
    cfg = load_config(project_dir)
    for name in skip:
        if name in gate.UNSKIPPABLE:
            raise TaskError(f"--skip {name}: never skipped: make it green with `python3 .claude/angon/bin/tasks.py "
                            f"test {meta['id']}`" if name != "uncommitted" else
                            f"--skip {name}: never skipped: commit or stash the work first")
        if name not in skippable(cfg, meta):
            raise TaskError(f"--skip {name}: not a check name (one of {', '.join(skippable(cfg, meta))})")
    contracts = bool(cfg.get("contracts"))
    rows = []
    if meta.get("type") not in PLANNING_TYPES:
        rows = _close_checks(project_dir, cfg, meta, additive, skip, contracts)
    elif additive or skip:
        raise TaskError(f"no checks apply to task {meta['id']}: drop --additive/--skip")
    wt = worktree.remove(tasks_root, project_dir, task) if meta.get("worktree") else {}
    with task_lock(tasks_root):
        meta = read_meta(d)
        if contracts:
            for cid, digest in (meta.get("contract") or {}).items():
                if not digest:  # a rerun after a failed freeze keeps what is already frozen
                    meta = {**meta, "contract": {**meta["contract"], cid: check.freeze(project_dir, meta, cid)[1]}}
        stamp = now()
        meta.update(status="done", closed=stamp)
        if skip:
            meta["close_skipped"] = meta.get("close_skipped", []) + [
                {"check": name, "reason": reason, "at": stamp} for name in skip]
        write_meta(d, meta)
        refresh_memo_header(d, meta)
        for r in rows:
            if r.get("additive"):
                with (d / "decisions.md").open("a") as f:
                    f.write(f"- {stamp[:10]} Agent decision (tasks.py close --additive {r['contract']}): "
                            f"{r['repo']} {r['detail']}; accepted without a new contract task. Reason: {reason}\n")
        build_map(tasks_root, project_dir)
        out = {**meta, "after_close": after_close(all_meta(tasks_root), cfg, meta, team.me(project_dir), project_dir)}
    if rows:
        out["checks"] = rows
    if wt.get("removed"):
        out["worktree_removed"] = wt["removed"]
    if wt.get("skipped"):
        out["worktree_skipped"] = wt["skipped"]
    if skip:
        out["skipped"] = [{"check": name, "reason": reason} for name in skip]
    if contracts:
        check.write_state(project_dir, cfg, check.binding_check(project_dir, cfg))
    backend = team.backend_for(project_dir)
    if backend:  # the close stands whatever the sync says (ADR 0031 decision 4, task #0265)
        try:
            synced = sync_team(tasks_root, project_dir, f"close {meta['id']}", backend=backend)
        except team.TeamError as exc:
            synced = {"synced": False, "unpublished": backend.unpublished(), "error": str(exc)}
        out["published"] = synced["synced"]
        if not synced["synced"]:
            out.update(unpublished=synced["unpublished"], message=f"closed locally, not published ({synced['error']}): "
                                                                  "nothing lost, the next sync publishes it")
        elif synced.get("conflicts"):
            out["conflicts"] = synced["conflicts"]
    return out


def _close_checks(project_dir, cfg, meta, additive, skip, contracts):
    """The gate rows plus the contract rows (with --additive and --skip applied); TaskError when a flag does not fit
    or a check fails."""
    changed = gate.changed_paths(project_dir, cfg, meta)
    rows = gate.uncommitted_rows(project_dir, cfg, meta) + gate.gate_rows(project_dir, cfg, meta, changed, skip)
    try:
        if contracts:
            rows += check.task_check(project_dir, cfg, meta, skip=skip, changed=set(changed))
    except registry.ContractError as exc:
        raise TaskError(f"close {meta['id']}: {exc}") from None
    for cid in additive:
        src = next((r for r in rows if r.get("contract") == cid and r["check"] == "source"), None)
        if src is None:
            raise TaskError(f"--additive {cid}: task {meta['id']} has no source check of {cid}")
        if src.get("change") != "additive":
            kind = src.get("change") or ("no change" if src["ok"] else "not compared")
            raise TaskError(f"--additive {cid}: the source change is {kind} ({src['detail']}); only an additive "
                            "change passes, a breaking one needs a new contract task")
        src.update(ok=True, additive=True)
    for name in skip:
        if not any(r["check"] == name for r in rows):
            raise TaskError(f"--skip {name}: no {name} check applies to task {meta['id']}")
    failed = [r for r in rows if not r["ok"]]
    if failed:
        raise TaskError(f"close {meta['id']} refused, failing checks:\n" + "\n".join(
            f"  {' '.join(filter(None, (r.get('contract'), r['repo'], r['check'])))}: {r['detail']}" for r in failed)
            + ("\n  (an additive source change passes with --additive <contract> --reason \"...\")"
               if any(r.get("change") == "additive" for r in failed) else "")
            + ("\n  (a check that cannot apply here: --skip <check> --reason \"...\")"
               if any(r["check"] not in ("source", "copy", *gate.UNSKIPPABLE) for r in failed) else ""))
    return rows
