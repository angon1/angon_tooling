"""The sync adapter of the shared task layer (ADR 0031): one Backend interface, the transaction that every team
sync point runs through, and the backend of a project. Solo projects (no `team` key) never reach this module."""
from angon.tasks.store import TaskError, load_config, task_lock

ROUNDS = 3  # a transaction re-runs its op at most this many times on a rejected publish


class TeamError(TaskError):
    """A team sync failed; the message says what is kept and what to do."""


class TeamOffline(TeamError):
    """The team remote did not answer (network error or timeout)."""


class TeamConflict(TeamError):
    """Pulling hit a conflict; the local commits are kept unchanged. paths: the conflicting files."""

    def __init__(self, message, paths):
        super().__init__(message)
        self.paths = paths


class TeamRaceLost(TeamError):
    """The remote moved on every round of a transaction; the op is not applied."""


class Backend:
    """pull, publish (compare-and-swap) and claim (ADR 0031). A backend also has `tasks_root` (its task_lock dir)."""

    tasks_root = None

    def pull(self, what="checkpoint"):
        """Commit pending local changes (`what` names that commit), bring the remote's changes in.
        Returns {"pulled": n incoming commits, "changed": [top-level task dirs / "notes"]}."""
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

    def set_aside(self, rel):
        """Copy the local versions of the files under `rel` (a path in the team repo) that the remote lacks to
        `rel/.conflicts/<UTC time>-<host>/` and restore `rel` to the remote's version. Returns that dir, or None
        when nothing differs."""
        raise NotImplementedError

    def claim(self, task_id, op):
        """Claim a task: by default a transaction running `op` (ops.claim_task: check and set the owner)."""
        return transaction(self, op, f"claim {task_id}")


def label(owner):
    """How an owner is shown: the local part of the e-mail."""
    return owner.split("@")[0]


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
    from angon.tasks.team_git import GitBackend
    return GitBackend(project_dir / (team.get("path") or "team"), tasks_root=project_dir / "tasks", **kw)
