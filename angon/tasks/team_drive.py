"""The drive backend of the shared task layer (ADR 0031, task #0267): the team path links to a folder that a sync
client (OneDrive, Google Drive, Dropbox) keeps in sync. tasks.py never syncs it: pull and publish do nothing, and a
claim is best effort. A claim creates `<task dir>/claim.lock` exclusively ({owner, host, at}), waits SETTLE seconds
for the client, re-reads the lock with the client's conflict copies (`claim*.lock`) and holds for the earliest lock
(`at`, then owner). The owner id is the global `git config user.email` (there is no clone with its own config).

Every sync point (pull) and `sync --repair` scan the task dirs and notes/ for the client's conflict copies (task
#0268) and resolve them by the git side's rules (ADR 0031 decision 8): a task.json copy is merged by the field rules
(team_merge, C3), any other copy is moved to `<dir>/.conflicts/<UTC>-<host>/` under the original name (C4), several
claim locks keep the earliest as `claim.lock` and its owner (C1); two task dirs with one local id (tasks/.ids syncs
through the drive, but two machines can reserve one id before the client meets) keep the one created first and
renumber the other, unless it is in progress or blocked (flagged only); tasks naming the renumbered id as `parent` or
in `depends_on` are flagged. Each case flags the task and logs to tasks/conflicts.log. Copies of machine-local files
(render/team.py LOCAL_ONLY) and the top-level tasks/ files (derived) are never scanned. A copy is `x (N).ext` or
Dropbox's `x (… conflicted copy …).ext` next to `x.ext`: a user's own `x (1).ext` beside `x.ext` is taken for a copy
too (set aside, nothing lost). OneDrive's `x-<HOST>.ext` is not matched: it is indistinguishable from `report-2.md`."""
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

from angon.render.team import LOCAL_ONLY
from angon.tasks.store import (TaskError, dir_id, find_task, read_meta, taken_ids, task_dirs, task_lock, ticket_of,
                               write_meta)
from angon.tasks.team import Backend, TeamError, host, label, log_conflict, stamp, transaction
from angon.tasks.team_merge import FLAG, merge_task_json

LOCK = "claim.lock"  # the claim lock in a task dir; the client's copies of it match claim*.lock
SETTLE = 15  # seconds a claim waits for the sync client before it re-reads the lock
COPY_STEMS = (re.compile(r"(.+) \(\d+\)"),  # Google Drive: `x (1).ext`
              re.compile(r"(.+) \([^()]*conflicted copy[^()]*\)"))  # Dropbox: `x (host's conflicted copy <date>).ext`
COPY_RULE = "changed on two machines (sync-client copy)"


def copy_of(name, names):
    """The file name that `name` is a sync client's conflict copy of, when that file is in `names`; else None."""
    suffix = Path(name).suffix
    stem = name[:len(name) - len(suffix)]
    stems = [m.group(1) for r in COPY_STEMS if (m := r.fullmatch(stem))]
    return next((s + suffix for s in stems if s + suffix in names), None)


def local_only(rel):
    """True for a path (relative to the team dir) of a machine-local file (render/team.py LOCAL_ONLY)."""
    for pattern in LOCAL_ONLY:
        pat = pattern.rstrip("/")
        if "/" not in pat:
            if any(fnmatch(part, pat) for part in rel.split("/")):
                return True
        elif fnmatch(rel, pat) or fnmatch(rel, pat + "/*"):
            return True
    return False


class DriveBackend(Backend):
    synced_by_client = True

    def __init__(self, team_dir, tasks_root, timeout=None, settle=SETTLE):
        self.dir, self.tasks_root, self.settle = team_dir, tasks_root, settle
        self.last_pull = None

    def pull(self, what="checkpoint"):
        self.last_pull = {"pulled": 0, "changed": [], "conflicts": self.scan()}
        return self.last_pull

    def publish(self, what):
        return True

    def head(self):
        return None

    def undo(self, mark):
        pass

    def unpublished(self):
        return 0

    def synced_at(self):
        return None

    def set_aside(self, rel, rule=None):
        return None  # one copy of the files: nothing to restore

    def repair(self):
        return [f"{e['path']}: {e['rule']}" for e in self.scan()]

    # -- the conflict-copy scanner (task #0268) ----------------------------------------------------------------
    def scan(self):
        """Resolve duplicate ids, then the client's conflict copies in every task dir and in notes/; returns
        [{path, rule, kept, copy}] like the git backend's pull. Runs under task_lock; a second run returns []."""
        tasks = self.dir / "tasks"
        out = self.dedupe_ids(tasks) if tasks.is_dir() else []
        for d in task_dirs(tasks) if tasks.is_dir() else []:
            out += self.resolve_copies(d, task=True)
        if (self.dir / "notes").is_dir():
            out += self.resolve_copies(self.dir / "notes", task=False)
        return out

    def rel(self, path):
        return path.relative_to(self.dir).as_posix()

    def copies(self, base, task):
        """[(copy, original)] under `base`, machine-local files and claim locks (settle_locks) left out."""
        out, names = [], {}
        for p in sorted(base.rglob("*")):
            if not p.is_file() or local_only(self.rel(p)) or (task and p.parent == base and
                                                             fnmatch(p.name, "claim*.lock")):
                continue
            if p.parent not in names:
                names[p.parent] = {q.name for q in p.parent.iterdir()}
            original = copy_of(p.name, names[p.parent])
            if original and original != p.name:
                out.append((p, p.with_name(original)))
        return out

    def aside(self, base, when, copy, original):
        """Move `copy` to base/.conflicts/<when>/ under the original's path (the copy's own name when taken)."""
        dest = base / ".conflicts" / when / original.relative_to(base)
        if dest.exists():
            dest = dest.with_name(copy.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        copy.replace(dest)
        return self.rel(dest)

    def resolve_copies(self, base, task):
        """Resolve the copies under `base` (a task dir or notes/): task.json merged (C3), others set aside (C4), the
        claim locks settled (C1); the task is flagged once."""
        when, out = f"{stamp()}-{host()}", []
        meta = read_meta(base) if task else None
        for copy, original in self.copies(base, task):
            path = self.rel(original)
            if task and original == base / "task.json":
                try:
                    other = json.loads(copy.read_text())
                except (OSError, ValueError):
                    other = None
                if isinstance(other, dict):
                    meta, losses = merge_task_json({}, meta or {}, other, self.me())
                    for field, kept, lost in losses:
                        log_conflict(self.tasks_root, path, f"{field} {COPY_RULE}", kept, lost)
                    out.append({"path": path, "rule": COPY_RULE, "kept": "merged",
                                "copy": self.aside(base, when, copy, original)})
                    continue
            kept = self.aside(base, when, copy, original)
            log_conflict(self.tasks_root, path, COPY_RULE, "the plain file", kept)
            out.append({"path": path, "rule": COPY_RULE, "kept": "the plain file", "copy": kept})
        owner = self.settle_locks(base, when, out) if task else None
        if out and meta is not None:
            meta[FLAG] = True
            if owner:
                meta["owner"] = owner
            write_meta(base, meta)
        return out

    def settle_locks(self, d, when, out):
        """Several claim locks (C1): keep the earliest as claim.lock, set the others aside; returns the holder's
        owner when another owner's lock was set aside (the task's owner follows the lock), else None."""
        locks = self.locks(d)
        if len(locks) < 2:
            return None
        held = min(locks, key=lambda p: (locks[p]["at"], locks[p]["owner"]))
        owner = locks[held]["owner"]
        lost = sorted({lock["owner"] for p, lock in locks.items() if p != held})
        copy = None
        for p in locks:
            if p != held:
                copy = self.aside(d, when, p, d / LOCK)
        if held.name != LOCK:
            held.replace(d / LOCK)
        rule = "claimed on two machines (sync-client copy)"
        log_conflict(self.tasks_root, self.rel(d / LOCK), rule, owner, ", ".join(lost))
        out.append({"path": self.rel(d / LOCK), "rule": rule, "kept": owner, "copy": copy})
        return owner if lost != [owner] else None

    def dedupe_ids(self, tasks):
        """Task dirs that share an id (two machines reserved it in tasks/.ids before the client synced): the one
        created first (then by dir name) keeps it, the others get the next free local id, flagged. A ticket-scheme
        duplicate (the ticket is the id) and an in-progress or blocked one (its owner writes to its dir) are flagged,
        not renumbered. References are not rewritten: the tasks naming a renumbered id as `parent` or in `depends_on`
        are flagged and listed in its log line."""
        groups, out = {}, []
        for d in task_dirs(tasks):
            groups.setdefault(dir_id(d), []).append(d)
        for tid, dirs in groups.items():
            metas = {d: read_meta(d) for d in dirs}
            if len(dirs) < 2 or None in metas.values():  # a task.json still on its way
                continue
            first, *later = sorted(dirs, key=lambda d: (metas[d].get("created", ""), d.name))
            for d in later:
                meta = metas[d]
                kept = ("ticket id" if "-" in tid or ticket_of(meta) else
                        meta.get("status") if meta.get("status") in ("in_progress", "blocked") else None)
                if kept:
                    if not meta.get(FLAG):
                        meta[FLAG] = True
                        write_meta(d, meta)
                        rule = (f"duplicate ticket id {tid}" if kept == "ticket id" else
                                f"duplicate id {tid} ({kept})")
                        log_conflict(self.tasks_root, self.rel(d), rule, self.rel(first),
                                     "nothing: flagged, not renumbered")
                        out.append({"path": self.rel(d), "rule": rule, "kept": self.rel(d), "copy": None})
                    continue
                new = self.free_id(tasks)
                dest = tasks / f"{new}_{d.name.split('_', 1)[1]}"
                d.rename(dest)
                (tasks / ".ids" / new).mkdir(parents=True, exist_ok=True)
                meta.update(id=new, **{FLAG: True})
                write_meta(dest, meta)
                referrers = self.flag_referrers(tasks, tid, (first, dest))
                rule = (f"duplicate id {tid}: renumbered to {new}; references to {tid} mean {self.rel(first)}"
                        + (f"; check the references of {', '.join(referrers)} (flagged)" if referrers else ""))
                log_conflict(self.tasks_root, self.rel(d), rule, self.rel(first), self.rel(dest))
                out.append({"path": self.rel(d), "rule": rule, "kept": self.rel(dest), "copy": None})
        return out

    @staticmethod
    def flag_referrers(tasks, tid, skip):
        """Flag the tasks (other than the dirs in `skip`) whose `parent` or `depends_on` names `tid`; their ids."""
        out = []
        for d in task_dirs(tasks):
            meta = read_meta(d)
            if d in skip or not meta or (meta.get("parent") != tid and tid not in (meta.get("depends_on") or [])):
                continue
            meta[FLAG] = True
            write_meta(d, meta)
            out.append(dir_id(d))
        return out

    @staticmethod
    def free_id(tasks):
        """The next local id after the highest local task dir (not tasks/.ids, which may lag behind the client, so
        machines repairing at once pick the same one), skipping taken ids."""
        numbers = [int(dir_id(d)) for d in task_dirs(tasks)
                   if "-" not in dir_id(d) and not ticket_of(read_meta(d) or {})]
        n, taken = max(numbers, default=0) + 1, taken_ids(tasks)
        while f"{n:04d}" in taken:
            n += 1
        return f"{n:04d}"

    def me(self):
        email = subprocess.run(["git", "config", "--global", "user.email"], capture_output=True,
                               text=True).stdout.strip()
        if not email:
            raise TeamError("team: set `git config --global user.email` (it is your owner id on the team drive)")
        return email

    # -- the claim lock ----------------------------------------------------------------------------------------
    def wait(self):
        """The settle window: time for the sync client to bring in another machine's lock."""
        time.sleep(self.settle)

    @staticmethod
    def locks(d):
        """{path: {owner, host, at}} of the claim lock in task dir `d` and the client's copies of it; a file that is
        not lock JSON (being written by the client) is left out."""
        out = {}
        for p in sorted(d.glob("claim*.lock")):
            try:
                lock = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(lock, dict) and lock.get("owner") and lock.get("at"):
                out[p] = lock
        return out

    def holder(self, d):
        """The lock that holds the task: the earliest `at` (then owner) of all versions; None without a lock."""
        locks = self.locks(d).values()
        return min(locks, key=lambda lock: (lock["at"], lock["owner"])) if locks else None

    def drop_mine(self, d, me):
        for p, lock in self.locks(d).items():
            if lock["owner"] == me:
                p.unlink()

    def claim(self, task_id, op, take_over=False):
        """Take the lock (unless it is mine already), wait, re-read; the earliest lock holds. Another owner's lock:
        TaskError `claimed by <owner>` with my lock removed; take_over replaces every lock version first. A failing
        op removes the lock it was given."""
        with task_lock(self.tasks_root):
            d = find_task(self.tasks_root, task_id)
            me = self.me()
            held = self.holder(d)
            if held and held["owner"] == me:
                return op(), 1
            if held and not take_over:
                raise self.lost(task_id, held)
            for p in self.locks(d) if take_over else ():
                p.unlink()
            lock = {"owner": me, "host": host(),
                    "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
            try:
                fd = os.open(d / LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise self.lost(task_id, self.holder(d) or {"owner": "another owner"}) from None
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(lock) + "\n")
            self.wait()
            held = self.holder(d)
            if held and held["owner"] != me:
                self.drop_mine(d, me)
                raise self.lost(task_id, held)
            try:
                return op(), 1
            except Exception:
                self.drop_mine(d, me)
                raise

    def release(self, task_id, op):
        out = transaction(self, op, f"release {task_id}")
        for p in self.locks(find_task(self.tasks_root, task_id)):
            p.unlink()
        return out

    @staticmethod
    def lost(task_id, lock):
        owner = lock["owner"]
        return TaskError(f"task {task_id} is claimed by {label(owner)} ({owner}) — drive backend, best effort: the "
                         f"earliest claim lock holds; pick another task (tasks.py next) or, with the user's ok, "
                         f"tasks.py claim {task_id} --take-over --reason \"...\"")
