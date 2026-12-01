"""The git backend of the shared task layer (ADR 0031): the team repo is a clone of `team.remote`, trunk-based.

pull commits pending local changes, fetches and rebases them onto origin; publish commits and pushes (a plain push:
a non-fast-forward rejection is the compare-and-swap's "remote moved"). Commits are `sync: <owner>@<host> <what>`,
made with --no-verify (bookkeeping, not code). Only fetch and push are network calls: no prompt, bounded by
`timeout`. A rebase conflict is aborted (the local commits stay as they were) until conflict repair exists."""
import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from angon.tasks.store import SUBDIRS, TASK_DIR_RE
from angon.tasks.team import Backend, TeamConflict, TeamError, TeamOffline

NETWORK_TIMEOUT = 30  # seconds per fetch or push
DEFAULT_TRUNK = "main"  # the trunk of a team remote that has no HEAD yet (an empty remote)


class GitBackend(Backend):
    def __init__(self, team_dir, tasks_root, timeout=NETWORK_TIMEOUT):
        self.dir, self.tasks_root, self.timeout = team_dir, tasks_root, timeout
        self.last_pull = None

    def git(self, *args, network=False, check=True):
        """Run git in the team clone; a failing call raises TeamError (check) and a silent remote TeamOffline."""
        try:
            proc = subprocess.run(["git", "-C", str(self.dir), *args], capture_output=True, text=True,
                                  timeout=self.timeout if network else None,
                                  env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        except subprocess.TimeoutExpired:
            raise TeamOffline(f"team: the remote gave no answer within {self.timeout} s") from None
        if check and proc.returncode:
            raise TeamError(f"team: git {args[0]} failed: {proc.stderr.strip()}")
        return proc

    def ok(self, *args):
        return self.git(*args, check=False).returncode == 0

    def out(self, *args):
        return self.git(*args).stdout.strip()

    # -- state -------------------------------------------------------------------------------------------------
    def trunk(self):
        """origin/HEAD's branch when the clone knows it, else DEFAULT_TRUNK."""
        ref = self.git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False).stdout.strip()
        return ref.split("/", 1)[1] if ref.startswith("origin/") else DEFAULT_TRUNK

    def head(self):
        proc = self.git("rev-parse", "-q", "--verify", "HEAD", check=False)
        return proc.stdout.strip() if proc.returncode == 0 else None

    def origin(self, trunk):
        """The fetched origin/<trunk> sha, None while the remote has no trunk."""
        proc = self.git("rev-parse", "-q", "--verify", f"refs/remotes/origin/{trunk}", check=False)
        return proc.stdout.strip() if proc.returncode == 0 else None

    def unpublished(self):
        if not self.head():
            return 0
        theirs = self.origin(self.trunk())
        return int(self.out("rev-list", "--count", f"{theirs}..HEAD" if theirs else "HEAD"))

    def identity(self):
        """<owner>@<host> of the commit message: user.email's local part (else user.name) of the team clone."""
        email = self.git("config", "user.email", check=False).stdout.strip()
        owner = email.split("@")[0] or self.git("config", "user.name", check=False).stdout.strip()
        if not owner:
            raise TeamError(f"team: set `git config user.email` in {self.dir.name}/ (it is your owner id)")
        return f"{owner}@{platform.node().split('.')[0]}"

    def me(self):
        email = self.git("config", "user.email", check=False).stdout.strip()
        if not email:
            raise TeamError(f"team: set `git config user.email` in {self.dir.name}/ (it is your owner id)")
        return email

    def set_aside(self, rel):
        theirs = self.origin(self.trunk())
        if not theirs:
            return None
        self.stage()
        changed = self.out("diff", "--cached", "--name-only", theirs, "--", rel).splitlines()
        if not changed:
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        kept = self.dir / rel / ".conflicts" / f"{stamp}-{platform.node().split('.')[0]}"
        for f in changed:
            src = self.dir / f
            if src.exists():
                dest = kept / Path(f).relative_to(rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        self.git("restore", f"--source={theirs}", "--staged", "--worktree", "--", rel)
        return kept

    # -- steps -------------------------------------------------------------------------------------------------
    def on_trunk(self, trunk):
        """An unborn HEAD (a clone of an empty remote) is pointed at the trunk; no commits, nothing moves."""
        if not self.head():
            self.git("symbolic-ref", "HEAD", f"refs/heads/{trunk}")

    def stage(self):
        """Stage what a publish sends: everything not gitignored (the one place an ownership filter hooks in)."""
        self.git("add", "-A")

    def commit_pending(self, what):
        """Commit staged changes as `sync: <owner>@<host> <what>`; False when there was nothing to commit."""
        self.stage()
        if self.ok("diff", "--cached", "--quiet"):
            return False
        self.git("commit", "-q", "--no-verify", "-m", f"sync: {self.identity()} {what}")
        return True

    def fetch(self):
        proc = self.git("fetch", "-q", "origin", network=True, check=False)
        if proc.returncode:
            raise TeamOffline(f"team: cannot reach the team remote: {proc.stderr.strip()}")

    def pull(self, what="checkpoint"):
        self.identity()  # fail before anything is committed or run
        if (self.dir / ".git/rebase-merge").exists() or (self.dir / ".git/rebase-apply").exists():
            self.git("rebase", "--abort")  # left by a sync that was killed; runs under task_lock
        trunk = self.trunk()
        self.on_trunk(trunk)
        self.commit_pending(what)
        self.fetch()
        theirs, mine = self.origin(trunk), self.head()
        self.last_pull = {"pulled": 0, "changed": []}
        if not theirs or theirs == mine:
            return self.last_pull
        span = [theirs, "--not", mine] if mine else [theirs]
        files = self.out("log", "--format=", "--name-only", *span).split()
        changed = {"notes" if f.startswith("notes/") else "/".join(f.split("/")[:2])
                   for f in files if f.startswith("notes/") or (f.startswith("tasks/") and f.count("/") >= 2)}
        self.last_pull = {"pulled": int(self.out("rev-list", "--count", *span)), "changed": sorted(changed)}
        if not mine:
            self.git("checkout", "-q", "-B", trunk, f"refs/remotes/origin/{trunk}")
        elif not self.ok("rebase", "-q", f"refs/remotes/origin/{trunk}"):
            paths = self.out("diff", "--name-only", "--diff-filter=U").split()
            self.git("rebase", "--abort")
            raise TeamConflict(f"team: your local changes conflict with the remote in {', '.join(paths) or '?'}; "
                               f"nothing lost: your local commits are kept unchanged (conflict repair comes with "
                               f"`tasks.py sync --resolve`, ADR 0031)", paths)
        for rel in changed:  # git carries no empty dir: give the task dirs that came in their subdirs
            d = self.dir / rel
            if rel.startswith("tasks/") and TASK_DIR_RE.match(d.name) and d.is_dir():
                for sub in SUBDIRS:
                    (d / sub).mkdir(exist_ok=True)
        return self.last_pull

    def publish(self, what):
        trunk = self.trunk()
        self.on_trunk(trunk)
        self.commit_pending(what)
        mine = self.head()
        if not mine or mine == self.origin(trunk):
            return True
        proc = self.git("push", "--porcelain", "--no-verify", "origin", f"HEAD:refs/heads/{trunk}", network=True,
                        check=False)
        refused = [line for line in proc.stdout.splitlines() if line.startswith("!")]
        if any("[rejected]" in line for line in refused):
            return False
        if refused:
            raise TeamError(f"team: the remote refused the push: {refused[0]} {proc.stderr.strip()}")
        if proc.returncode:
            raise TeamOffline(f"team: cannot reach the team remote: {proc.stderr.strip()}")
        return True

    def undo(self, mark):
        if mark:
            self.git("reset", "-q", "--keep", mark)
            return
        if not self.head():
            return
        for rel in self.out("ls-tree", "-r", "--name-only", "HEAD").splitlines():  # the op made the first commit
            path = self.dir / rel
            path.unlink(missing_ok=True)
            for parent in path.parents:
                if parent == self.dir or any(parent.iterdir()):
                    break
                shutil.rmtree(parent)
        self.git("update-ref", "-d", "HEAD")
        self.git("read-tree", "--empty")
