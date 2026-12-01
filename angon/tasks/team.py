"""The sync adapter of the shared task layer (ADR 0031): one Backend interface, the transaction that every team
sync point runs through, and the backend of a project. Solo projects (no `team` key) never reach this module."""
import json
import platform
from datetime import datetime, timezone

from angon.tasks.store import TaskError, load_config, task_lock

ROUNDS = 3  # a transaction re-runs its op at most this many times on a rejected publish
CONFLICTS_LOG = "conflicts.log"  # tasks/conflicts.log: one line per value or file version a sync dropped (local only)


class TeamError(TaskError):
    """A team sync failed; the message says what is kept and what to do."""


class TeamOffline(TeamError):
    """The team remote did not answer (network error or timeout)."""


class TeamConflict(TeamError):
    """Pulling stopped in a state the conflict rules do not cover; the local commits are kept unchanged.
    paths: the files involved."""

    def __init__(self, message, paths):
        super().__init__(message)
        self.paths = paths


class TeamRaceLost(TeamError):
    """The remote moved on every round of a transaction; the op is not applied."""


class Backend:
    """pull, publish (compare-and-swap) and claim (ADR 0031). A backend also has `tasks_root` (its task_lock dir)."""

    tasks_root = None
    synced_by_client = False  # True: a sync client moves the files, the tool never pulls or publishes (drive)

    def pull(self, what="checkpoint"):
        """Commit pending local changes (`what` names that commit), bring the remote's changes in; conflicts are
        resolved by the rules of ADR 0031 decision 8 (nothing lost, `conflict` flag, tasks/conflicts.log).
        Returns {"pulled": n incoming commits, "changed": [top-level task dirs / "notes"],
        "conflicts": [{path, rule, kept, copy}]}."""
        raise NotImplementedError

    def publish(self, what):
        """Commit pending local changes as one commit and send them; False when the remote moved (lost race)."""
        raise NotImplementedError

    def head(self):
        """A mark of the local state, for undo."""
        raise NotImplementedError

    def undo(self, mark):
        """Drop what was committed locally after `mark` (a lost round of a transaction)."""
        raise NotImplementedError

    def unpublished(self):
        """Number of local commits the remote does not have."""
        raise NotImplementedError

    def me(self):
        """The current developer's owner id (task.json `owner`); TeamError when it is not set."""
        raise NotImplementedError

    def synced_at(self):
        """Time (epoch seconds) of the last pull that reached the remote, None before the first one."""
        raise NotImplementedError

    def set_aside(self, rel, rule=None):
        """Copy the local versions of the files under `rel` (a path in the team repo) that the remote lacks to
        `rel/.conflicts/<UTC time>-<host>/` and restore `rel` to the remote's version; log it in tasks/conflicts.log
        under `rule` (default: `claimed by <owner>`, a lost claim). Returns that dir, or None when nothing differs."""
        raise NotImplementedError

    def repair(self):
        """Restore the local state of the team clone (a stopped rebase, the merge driver registration, task subdirs,
        committed conflict markers flagged); returns what was fixed, [] when nothing needed it."""
        raise NotImplementedError

    def claim(self, task_id, op, take_over=False):
        """Claim a task: by default a transaction running `op` (ops.claim_task: check and set the owner); take_over:
        the claim replaces another owner's (op checks the owner itself). Returns (op result, rounds)."""
        return transaction(self, op, f"claim {task_id}")

    def release(self, task_id, op):
        """Give a claimed task up: by default a transaction running `op` (ops.release_task). Returns (op result,
        rounds)."""
        return transaction(self, op, f"release {task_id}")


def label(owner):
    """How an owner is shown: the local part of the e-mail."""
    return owner.split("@")[0]


def me(project_dir):
    """The current developer's owner id (Backend.me, one `git config` call), or None in a solo project."""
    backend = backend_for(project_dir)
    return backend.me() if backend else None


def other_owner(project_dir, meta):
    """The task's owner when it is another developer than the current one (ADR 0031 decision 5), else None. A task
    without an owner and a solo project (no `team` key) never reach git."""
    owner = (meta or {}).get("owner")
    if not owner:
        return None
    backend = backend_for(project_dir)
    return owner if backend and owner != backend.me() else None


def check_owner(project_dir, meta):
    """TaskError when another developer owns the task: only its owner writes its task dir (ADR 0031)."""
    owner = other_owner(project_dir, meta)
    if owner:
        tid = meta.get("id")
        raise TaskError(f"task {tid} is owned by {label(owner)} ({owner}): only its owner writes its task dir "
                        f"(ADR 0031); ask them, or take it over: tasks.py claim {tid} --take-over --reason \"...\"")


def host():
    """This machine's short name (the `<host>` of commits and `.conflicts/<UTC>-<host>/`)."""
    return platform.node().split(".")[0]


def stamp():
    """The `<UTC>` of a `.conflicts/<UTC>-<host>/` dir."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def log_conflict(tasks_root, path, rule, kept, lost):
    """Append one line to tasks/conflicts.log: what was decided for `path` and what was dropped (a value or the path
    of the kept copy)."""
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    shown = [v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in (kept, lost)]
    with open(tasks_root / CONFLICTS_LOG, "a") as f:
        f.write(f"{at} {host()} {path}: {rule}; kept {shown[0]}, lost {shown[1]}\n")


def transaction(backend, op, what, rounds=ROUNDS, rollback=None):
    """Pull, run `op()` on the fresh state, publish; on a rejected publish undo the op's commit and repeat, at most
    `rounds` times, then raise TeamRaceLost. Any failure leaves the op unapplied. Holds task_lock throughout, so `op`
    must not take it, and must be re-runnable (read the state anew on every call). Pending local changes are committed
    by the pull under the same `what`. rollback(): called right after every undo, before the next pull, to remove what
    the op made that git does not track (new dirs, id reservations). Returns (op result, rounds)."""
    with task_lock(backend.tasks_root):
        for n in range(1, rounds + 1):
            backend.pull(what)
            mark = backend.head()
            try:
                result = op()
                if backend.publish(what):
                    return result, n
            except TeamError:
                backend.undo(mark)
                if rollback:
                    rollback()
                raise
            backend.undo(mark)
            if rollback:
                rollback()
    raise TeamRaceLost(f"team: the remote moved {rounds} times during '{what}'; it was not applied — retry")


def backend_for(project_dir, **kw):
    """The project's backend, or None without the `team` key (solo)."""
    team = load_config(project_dir).get("team")
    if not isinstance(team, dict):
        return None
    if team.get("backend") == "drive":
        from angon.tasks.team_drive import DriveBackend
        return DriveBackend(project_dir / (team.get("path") or "team"), tasks_root=project_dir / "tasks", **kw)
    from angon.tasks.team_git import GitBackend
    return GitBackend(project_dir / (team.get("path") or "team"), tasks_root=project_dir / "tasks", **kw)
