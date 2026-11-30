"""`tasks.py worktree add|remove` (ADR 0029): one git worktree per task on a git root with `repos[].worktrees: N`.

A task's worktree lives in a slot `worktrees/<root dir name>-<k>` (k = 1..N) under project_dir; task.json records it
as `worktree: {<git root>: <slot>}` (both relative to project_dir; absent when the task has none). The main checkout
of the root stays on the base branch. Never `--force`: git's refusals (a branch checked out elsewhere, a dirty
worktree) reach the user as TaskError, and nothing is recorded for a root that failed."""
from pathlib import Path

from angon.contracts.check import base_branch, git
from angon.tasks import gate
from angon.tasks.store import (FINISHED, TaskError, all_meta, find_task, load_config, read_meta, task_id_of,
                               task_lock, write_meta)

SLOTS_DIR = "worktrees"


def slot_dir(root: str, k: int) -> str:
    """The slot path relative to project_dir: `worktrees/<root dir name>-<k>`."""
    return f"{SLOTS_DIR}/{Path(root).name}-{k}"


def start_point(cfg: dict, meta: dict, repo: str) -> str:
    """The ref a new task branch starts from: the base branch (the seam for the parent-branch start point, W8)."""
    return base_branch(cfg, repo)


def free_slot(project_dir: Path, metas: dict, root: str, n: int) -> str:
    """The lowest slot of `root` that no unfinished task records and no path occupies; TaskError naming each slot's
    holder when all N are taken. Both rules: a stale dir is never adopted, a slot whose dir was deleted by hand is
    never handed out while a task still records it."""
    holders = {(m.get("worktree") or {}).get(root): m["id"] for m in metas.values()
               if m.get("status") not in FINISHED}
    taken = []
    for k in range(1, n + 1):
        slot = slot_dir(root, k)
        if slot in holders:
            taken.append(f"{slot}: task {holders[slot]}")
        elif (Path(project_dir) / slot).exists():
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
            proc = git(project_dir / root, "worktree", "add", str(project_dir / slot),
                       *(("-b", branch, start) if created else (branch,)))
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
    dir deleted by hand is pruned. A dirty slot: TaskError, its record stays (roots removed before it are cleared)."""
    project_dir = Path(project_dir)
    with task_lock(tasks_root):
        d = find_task(tasks_root, task)
        meta = read_meta(d) or {}
        record, removed = dict(meta.get("worktree") or {}), []
        for root, slot in list(record.items()):
            entry = {"root": root, "slot": slot}
            if (project_dir / slot).exists():
                proc = git(project_dir / root, "worktree", "remove", str(project_dir / slot))
                if proc.returncode:
                    raise TaskError(f"git -C {root} worktree remove {slot} failed: {proc.stderr.decode().strip()}; "
                                    f"commit or stash in {slot} first")
            else:
                git(project_dir / root, "worktree", "prune")
                entry["missing"] = True
            del record[root]
            if record:
                meta["worktree"] = record
            else:
                meta.pop("worktree", None)
            write_meta(d, meta)
            removed.append(entry)
    return {"id": meta.get("id"), "removed": removed, "branch_kept": meta.get("branch")}
