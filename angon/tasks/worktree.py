"""`tasks.py worktree add|remove` (ADR 0029): one git worktree per task on a git root with `repos[].worktrees: N`.

A task's worktree lives in a slot `worktrees/<root dir name>-<k>` (k = 1..N) under project_dir; task.json records it
as `worktree: {<git root>: <slot>}` (both relative to project_dir; absent when the task has none). The main checkout
of the root stays on the base branch. Never `--force`: git's refusals (a branch checked out elsewhere, a dirty
worktree) reach the user as TaskError, and nothing is recorded for a root that failed."""
from pathlib import Path

from angon import prs
from angon.contracts.check import git
from angon.tasks import gate
from angon.tasks.store import (FINISHED, base_branch, TaskError, all_meta, find_task, load_config, read_meta, task_id_of,
                               stacked_tasks, task_lock, write_meta)

SLOTS_DIR = "worktrees"


def slot_dir(root: str, k: int) -> str:
    """The slot path relative to project_dir: `worktrees/<root dir name>-<k>`."""
    return f"{SLOTS_DIR}/{Path(root).name}-{k}"


def start_point(cfg: dict, meta: dict, repo: str) -> str:
    """The ref a new task branch starts from: the task's recorded `start_point` of the repo's git root (stack_start),
    else the base branch."""
    return (meta.get("start_point") or {}).get(gate.root_key(cfg, repo)) or base_branch(cfg, repo)


def stack_start(project_dir: Path, cfg: dict, metas: dict, meta: dict) -> dict:
    """{git root: ref} of the task's branch roots that stack on a dependency (ADR 0029 decision 11, W8): a `done`
    dependency with a branch on the same root that is not merged (`_merged`: merge commit, ff, squash or rebase).
    The ref is the local branch, else `origin/<branch>` (no fetch); a branch on neither: merged and
    deleted. Dependencies in other roots, unfinished or abandoned ones are ignored. Several unmerged ones: the one
    that contains the others; diverging ones are refused (TaskError: one parent only). A root where the task branch
    already exists keeps its recorded start point (a resumed task is not re-stacked)."""
    out = {}
    deps = [metas[i] for i in meta.get("depends_on") or [] if metas.get(i, {}).get("status") == "done"]
    for root in gate.branch_dirs(cfg, meta):
        path = Path(project_dir) / root
        if _has_ref(path, meta["branch"]):
            if (meta.get("start_point") or {}).get(root):
                out[root] = meta["start_point"][root]
            continue
        repo = next(r for r in meta["repos"] if gate.root_key(cfg, r) == root)
        bases = [b for b in (base_branch(cfg, repo), f"origin/{base_branch(cfg, repo)}") if _has_ref(path, b)]
        refs = {}
        for dep in deps:
            if root not in gate.branch_dirs(cfg, dep):
                continue
            ref = next((r for r in (dep["branch"], f"origin/{dep['branch']}") if _has_ref(path, r)), None)
            if ref and not _merged(path, ref, dep["branch"], bases, base_branch(cfg, repo)):
                refs[ref] = dep["id"]
        tips = [r for r in refs if not any(o != r and _is_ancestor(path, r, o) for o in refs)]
        if len(tips) > 1:
            raise TaskError(f"task {meta['id']}: dependencies " + ", ".join(f"{refs[r]} ({r})" for r in tips)
                            + f" are done but not merged into {base_branch(cfg, repo)} on {root}, and they diverge: "
                            "a task stacks on one parent only (ADR 0029); merge all but one first")
        if tips:
            out[root] = tips[0]
    return out


def stack_choice(project_dir: Path, cfg: dict, metas: dict, meta: dict, stack: bool = False) -> tuple[dict, dict]:
    """(start_point, unmerged_dependency) of a task moving to in_progress (task #0287): the roots of stack_start are
    recorded when `conventions.stacked_tasks` is true, when `stack` (tasks.py --stack: stack this task once), or when
    the task branch already exists on that root (kept); otherwise the task starts from the base and the root is
    returned as {root: {"task": <dependency id>, "ref": <its branch>}} for the user to decide."""
    stacked = stack_start(project_dir, cfg, metas, meta)
    if stacked_tasks(cfg) or stack:
        return stacked, {}
    keep, unmerged = {}, {}
    for root, ref in stacked.items():
        if _has_ref(Path(project_dir) / root, meta["branch"]):
            keep[root] = ref
            continue
        unmerged[root] = {"task": dependency_of(metas, meta, ref), "ref": ref}
    return keep, unmerged


def dependency_of(metas: dict, meta: dict, ref: str) -> str | None:
    """The id of the task's dependency whose branch is `ref` (or `origin/<branch>`); None when none is."""
    return next((i for i in meta.get("depends_on") or []
                 if metas.get(i, {}).get("branch") in (ref, ref.removeprefix("origin/"))), None)


def _has_ref(path: Path, ref: str) -> bool:
    return git(path, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").returncode == 0


def _is_ancestor(path: Path, ref: str, of: str) -> bool:
    return git(path, "merge-base", "--is-ancestor", ref, of).returncode == 0


def _merged(path: Path, ref: str, branch: str, bases: list, base: str) -> bool:
    """Whether a dependency branch counts as merged into the base (task #0327), cheapest check first: an ancestor of
    a base ref (merge commit, ff), its changes already in a base ref (squash or rebase, offline), or its PR reported
    MERGED into `base` by gh (gh missing or failing: not merged)."""
    return (any(_is_ancestor(path, ref, b) for b in bases)
            or any(_same_content(path, ref, b) for b in bases)
            or _pr_merged(path, branch, base))


def _same_content(path: Path, ref: str, base_ref: str) -> bool:
    """Every file `ref` changed since its merge-base with `base_ref` has the same content in `base_ref` (none changed:
    True; no merge-base: False). --no-renames: a rename lists both paths, so a base that still has the old one
    differs."""
    proc = git(path, "diff", "--name-only", "-z", "--no-renames", f"{base_ref}...{ref}")
    if proc.returncode:  # no merge-base (unrelated histories)
        return False
    files = [f for f in proc.stdout.decode().split("\0") if f]
    return not files or git(path, "diff", "--quiet", ref, base_ref, "--", *files).returncode == 0


def _pr_merged(path: Path, branch: str, base: str) -> bool:
    """gh reports the branch's PR merged into `base` (a stacked dependency merged into its parent branch is not)."""
    pr, _ = prs.pr_view(path, branch)
    return bool(pr) and pr.get("state") == "MERGED" and pr.get("baseRefName") == base


def slot_exists(project_dir, slot: str) -> bool:
    """Whether a slot's dir is on disk: a done or abandoned task's recorded slot is taken only then (free_slot and
    the cap of graph.held_reason, task #0251)."""
    return (Path(project_dir) / slot).exists()


def free_slot(project_dir: Path, metas: dict, root: str, n: int) -> str:
    """The lowest slot of `root` that no unfinished task records and no path occupies; TaskError naming each slot's
    holder when all N are taken (a done or abandoned task that still records its slot: by id, with the remove
    command). Both rules: a stale dir is never adopted, a slot whose dir was deleted by hand is
    never handed out while a task still records it."""
    holders = {(m.get("worktree") or {}).get(root): m["id"] for m in metas.values()
               if m.get("status") not in FINISHED}
    finished = {(m.get("worktree") or {}).get(root): m for m in metas.values() if m.get("status") in FINISHED}
    taken = []
    for k in range(1, n + 1):
        slot = slot_dir(root, k)
        if slot in holders:
            taken.append(f"{slot}: task {holders[slot]}")
        elif slot_exists(project_dir, slot) and slot in finished:
            m = finished[slot]
            taken.append(f"{slot}: task {m['id']} ({m['status']}) still records it (tasks.py worktree remove {m['id']})")
        elif slot_exists(project_dir, slot):
            taken.append(f"{slot}: dir exists, no task records it (git -C {root} worktree list; remove it or "
                         f"git worktree remove)")
        else:
            return slot
    raise TaskError(f"git root {root}: all {n} worktree slots are taken: " + "; ".join(taken))


def add(tasks_root: Path, project_dir: Path, task: str) -> dict:
    """Give each worktree root of an in-progress task a slot with the task branch (created from start_point, or the
    existing branch checked out) and record it; a root already recorded with its slot dir present is kept."""
    project_dir = Path(project_dir)
    with task_lock(tasks_root):
        d = find_task(tasks_root, task)
        meta = read_meta(d) or {}
        tid = meta.get("id", task_id_of(task))
        if meta.get("status") != "in_progress":
            raise TaskError(f"task {tid} is {meta.get('status')}, not in progress: start it first "
                            f"(tasks.py update {tid} --status in_progress)")
        cfg = load_config(project_dir)
        roots, dirs = gate.worktree_roots(cfg), gate.worktree_dirs(cfg, meta)
        if not dirs:
            raise TaskError(f"task {tid} has no repo with repos[].worktrees (create its branch with git checkout -b)")
        others = {i: m for i, m in all_meta(tasks_root).items() if i != tid}
        record, added = dict(meta.get("worktree") or {}), []
        for root in dirs:
            if record.get(root) and (project_dir / record[root]).exists():
                added.append({"root": root, "slot": record[root], "kept": True})
                continue
            git(project_dir / root, "worktree", "prune")  # metadata of slot dirs deleted by hand
            slot = free_slot(project_dir, others, root, roots[root])
            repo = next(r for r in meta["repos"] if gate.root_key(cfg, r) == root)
            branch = meta["branch"]
            created = git(project_dir / root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode != 0
            start = start_point(cfg, meta, repo)
            proc = git(project_dir / root, "worktree", "add",  # --no-track: never the parent's upstream (#0237)
                       *(("--no-track", "-b", branch, str(project_dir / slot), start) if created
                         else (str(project_dir / slot), branch)))
            if proc.returncode:
                raise TaskError(f"git -C {root} worktree add {slot} failed: {proc.stderr.decode().strip()}"
                                + ("" if created else f"; if {branch} is checked out in another checkout, switch "
                                   f"that checkout back to {base_branch(cfg, repo)} first"))
            record[root] = slot
            meta["worktree"] = record
            write_meta(d, meta)
            added.append({"root": root, "slot": slot, "branch": branch, **({"start": start} if created else {}),
                          "created": created})
    return {"id": tid, "worktree": record, "added": added}


def remove(tasks_root: Path, project_dir: Path, task: str) -> dict:
    """`git worktree remove` (no force) every recorded slot of the task and clear its record; the branch stays. A slot
    dir deleted by hand is pruned. A slot not checked out on the task's branch (reused by another task after its dir
    was deleted by hand, task #0292) is never removed: listed as `skipped` with the reason, its record dropped. A dirty
    slot: TaskError, its record stays (roots removed before it are cleared)."""
    project_dir = Path(project_dir)
    with task_lock(tasks_root):
        d = find_task(tasks_root, task)
        meta = read_meta(d) or {}
        record, removed, skipped = dict(meta.get("worktree") or {}), [], []
        for root, slot in list(record.items()):
            entry = {"root": root, "slot": slot}
            if not (project_dir / slot).exists():
                git(project_dir / root, "worktree", "prune")
                removed.append({**entry, "missing": True})
            else:
                proc = git(project_dir / slot, "symbolic-ref", "-q", "--short", "HEAD")
                head = proc.stdout.decode().strip() if proc.returncode == 0 else ""
                if head != meta.get("branch"):
                    skipped.append({**entry, "reason": f"checked out on {head}, not this task's branch" if head
                                    else "not on a branch (detached HEAD or not a git worktree)"})
                else:
                    proc = git(project_dir / root, "worktree", "remove", str(project_dir / slot))
                    if proc.returncode:
                        raise TaskError(f"git -C {root} worktree remove {slot} failed: "
                                        f"{proc.stderr.decode().strip()}; commit or stash in {slot} first")
                    removed.append(entry)
            del record[root]
            if record:
                meta["worktree"] = record
            else:
                meta.pop("worktree", None)
            write_meta(d, meta)
    return {"id": meta.get("id"), "removed": removed, **({"skipped": skipped} if skipped else {}),
            "branch_kept": meta.get("branch")}
