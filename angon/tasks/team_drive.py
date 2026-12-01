"""The drive backend of the shared task layer (ADR 0031, task #0267): the team path links to a folder that a sync
client (OneDrive, Google Drive, Dropbox) keeps in sync. tasks.py never syncs it: pull and publish do nothing, and a
claim is best effort. A claim creates `<task dir>/claim.lock` exclusively ({owner, host, at}), waits SETTLE seconds
for the client, re-reads the lock with the client's conflict copies (`claim*.lock`) and holds for the earliest lock
(`at`, then owner). The owner id is the global `git config user.email` (there is no clone with its own config)."""
import json
import os
import subprocess
import time
from datetime import datetime, timezone

from angon.tasks.store import TaskError, find_task, task_lock
from angon.tasks.team import Backend, TeamError, host, label, transaction

LOCK = "claim.lock"  # the claim lock in a task dir; the client's copies of it match claim*.lock
SETTLE = 15  # seconds a claim waits for the sync client before it re-reads the lock


class DriveBackend(Backend):
    synced_by_client = True

    def __init__(self, team_dir, tasks_root, timeout=None, settle=SETTLE):
        self.dir, self.tasks_root, self.settle = team_dir, tasks_root, settle
        self.last_pull = None

    def pull(self, what="checkpoint"):
        self.last_pull = {"pulled": 0, "changed": [], "conflicts": []}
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
        return []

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
