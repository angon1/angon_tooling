"""The git backend of the shared task layer (ADR 0031): the team repo is a clone of `team.remote`, trunk-based.

pull commits pending local changes, fetches and rebases them onto origin; publish commits and pushes (a plain push:
a non-fast-forward rejection is the compare-and-swap's "remote moved"). Commits are `sync: <owner>@<host> <what>`,
made with --no-verify (bookkeeping, not code). Only fetch and push are network calls: no prompt, bounded by
`timeout`. A rebase conflict is resolved by the rules of ADR 0031 decision 8 (task #0263): task.json through the
`angon-task` merge driver (merge_driver, team_merge); any other file changed on both sides keeps the remote's version
and copies the local one to `<dir>/.conflicts/<UTC>-<host>/`; deleted on one side and changed on the other keeps the
changed one; the task gets `conflict: true`, and tasks/conflicts.log a line. A rebase left stopped by a killed sync is
aborted only after the working-tree edits made since are copied to `.conflicts/` (task #0274)."""
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from angon.tasks.store import SUBDIRS, TASK_DIR_RE, read_meta, write_meta
from angon.tasks.team import Backend, TeamConflict, TeamError, TeamOffline, host, label, log_conflict, stamp
from angon.tasks.team_merge import FLAG, merge_task_json

NETWORK_TIMEOUT = 30  # seconds per fetch or push
DEFAULT_TRUNK = "main"  # the trunk of a team remote that has no HEAD yet (an empty remote)
DRIVER = "angon-task"  # the merge driver .gitattributes names for tasks/*/task.json (render/team.py)
TASKS_BIN = ".claude/angon/bin/tasks.py"  # under project_dir: the driver runs `tasks.py merge-driver`
SYNCED = ".git/angon-synced"  # its mtime: the last fetch that reached the remote (synced_at; never in the remote)
MARKER = "^<<<<<<< "  # a conflict marker left in a committed file (sync --repair flags its task)


def merge_driver(base, ours, theirs, path):
    """`tasks.py merge-driver %O %A %B %P`: merge task.json field by field (team_merge) into `ours`. Inside pull's
    rebase `ours` is the remote and `theirs` the local commit being replayed. Logs every dropped value to
    tasks/conflicts.log (relative to the team clone). Returns the exit code: 1 when a side is not JSON, which leaves
    the file to the text-conflict rule."""
    try:
        o, a, b = (json.loads(Path(f).read_text() or "{}") for f in (base, ours, theirs))
    except ValueError:
        return 1
    merged, losses = merge_task_json(o, a, b)
    Path(ours).write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
    for field, kept, lost in losses:
        log_conflict(Path("tasks"), path, f"{field} changed on both sides", kept, lost)
    return 0


def register_driver(team_dir, tasks_bin):
    """Set `merge.angon-task.*` in the clone's .git/config (absolute paths: moving project_dir needs a render or
    `sync --repair`); True when something changed."""
    want = {f"merge.{DRIVER}.name": "angon task.json merge (ADR 0031)",
            f"merge.{DRIVER}.driver": f"{shlex.quote(sys.executable)} {shlex.quote(str(tasks_bin))} merge-driver "
                                      "%O %A %B %P"}
    changed = False
    for key, value in want.items():
        now = subprocess.run(["git", "-C", str(team_dir), "config", "--get", key], capture_output=True, text=True)
        if now.stdout.strip() != value:
            subprocess.run(["git", "-C", str(team_dir), "config", key, value], check=True, capture_output=True)
            changed = True
    return changed


class GitBackend(Backend):
    def __init__(self, team_dir, tasks_root, timeout=NETWORK_TIMEOUT):
        self.dir, self.tasks_root, self.timeout = team_dir, tasks_root, timeout
        self.last_pull = None
        self.kept_out = []  # task dirs of another owner that stage() set aside (stage)

    def git(self, *args, network=False, check=True, text=True):
        """Run git in the team clone; a failing call raises TeamError (check) and a silent remote TeamOffline.
        text=False: stdout as bytes (a file's content)."""
        try:
            proc = subprocess.run(["git", "-C", str(self.dir), *args], capture_output=True, text=text,
                                  timeout=self.timeout if network else None,
                                  env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        except subprocess.TimeoutExpired:
            raise TeamOffline(f"team: the remote gave no answer within {self.timeout} s") from None
        if check and proc.returncode:
            stderr = proc.stderr if text else proc.stderr.decode(errors="replace")
            raise TeamError(f"team: git {args[0]} failed: {stderr.strip()}")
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
        return f"{owner}@{host()}"

    def me(self):
        email = self.git("config", "user.email", check=False).stdout.strip()
        if not email:
            raise TeamError(f"team: set `git config user.email` in {self.dir.name}/ (it is your owner id)")
        return email

    def set_aside(self, rel, rule=None):
        theirs = self.origin(self.trunk())
        if not theirs:
            return None
        if (self.dir / rel).exists():  # not stage(): its ownership filter calls set_aside
            self.git("add", "-A", "--", rel)
        else:
            self.git("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", rel)
        changed = self.out("diff", "--cached", "--name-only", theirs, "--", rel).splitlines()
        if not changed:
            return None
        kept = self.dir / rel / ".conflicts" / f"{stamp()}-{host()}"
        for f in changed:
            src = self.dir / f
            if src.exists():
                dest = kept / Path(f).relative_to(rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        self.git("restore", f"--source={theirs}", "--staged", "--worktree", "--", rel)
        if rule is None:
            owner = (read_meta(self.dir / rel) or {}).get("owner")
            rule = f"claimed by {label(owner) if owner else 'another owner'}"
        log_conflict(self.tasks_root, rel, rule, "remote", str(kept.relative_to(self.dir)))
        return kept

    def owner(self, rel, theirs):
        """The owner of task dir `rel`: its task.json in the working tree, else the remote's (a deleted dir)."""
        meta = read_meta(self.dir / rel)
        if meta is None:
            proc = self.git("show", f"{theirs}:{rel}/task.json", check=False)
            try:
                meta = json.loads(proc.stdout) if proc.returncode == 0 else {}
            except ValueError:
                meta = {}
        return meta.get("owner")

    def rebasing(self):
        return (self.dir / ".git/rebase-merge").exists() or (self.dir / ".git/rebase-apply").exists()

    @staticmethod
    def home(path):
        """(the dir that holds the `.conflicts/` copy of `path`, True when it is a task dir): tasks/<task dir>,
        notes, or "" (the team root)."""
        parts = path.split("/")
        if parts[0] == "tasks" and len(parts) > 2 and TASK_DIR_RE.match(parts[1]):
            return "/".join(parts[:2]), True
        return ("notes", False) if parts[0] == "notes" else ("", False)

    def flag(self, rel):
        """Set `conflict: true` in the task.json of task dir `rel` and stage it; a task.json the other side deleted
        comes back first (from HEAD, else from the commit being replayed)."""
        d = self.dir / rel
        if not (d / "task.json").exists() and not self.ok("checkout", "HEAD", "--", f"{rel}/task.json"):
            self.ok("checkout", "REBASE_HEAD", "--", f"{rel}/task.json")
        meta = read_meta(d)
        if meta is not None:
            meta[FLAG] = True
            write_meta(d, meta)
            self.git("add", "--", f"{rel}/task.json")

    def resolve_rebase(self):
        """Finish a rebase stopped by conflicts (ADR 0031 decision 8): for each conflicting path keep the remote's
        version and copy the local one to `<dir>/.conflicts/<UTC>-<host>/` (changed on both sides), or keep the
        changed side (deleted on the other); flag its task and log it; continue (skip a commit left empty) until
        the rebase is done. Returns [{path, rule, kept, copy}]. A stop with no conflicting path, or any failure
        while resolving, aborts the rebase and raises TeamConflict (local commits kept)."""
        try:
            return self._resolve_rebase()
        except TeamConflict:
            raise
        except Exception as e:
            if self.rebasing():
                self.git("rebase", "--abort", check=False)
            raise TeamConflict(f"team: resolving the rebase onto the remote failed ({e}); nothing lost: your local "
                               "commits are kept unchanged (`tasks.py sync --repair`, then retry)", []) from e

    def _resolve_rebase(self):
        when, resolved = f"{stamp()}-{host()}", []
        while self.rebasing():
            paths = self.out("diff", "--name-only", "--diff-filter=U").splitlines()
            if not paths:
                self.git("rebase", "--abort")
                raise TeamConflict("team: the rebase onto the remote stopped with no conflicting file; nothing lost: "
                                   "your local commits are kept unchanged (`tasks.py sync --repair`, then retry)", [])
            flagged = set()
            for path in paths:
                stages = {line.split()[2] for line in self.out("ls-files", "-u", "--", path).splitlines()}
                home, is_task = self.home(path)
                entry = {"path": path, "copy": None}
                if {"2", "3"} <= stages:
                    copy = self.dir / home / ".conflicts" / when / (Path(path).relative_to(home) if home else path)
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(self.git("show", f":3:{path}", text=False).stdout)
                    self.git("checkout", "--ours", "--", path)
                    entry.update(rule="changed on both sides", kept="remote", copy=str(copy.relative_to(self.dir)))
                elif "3" in stages:
                    self.git("checkout", "--theirs", "--", path)
                    entry.update(rule="deleted on the remote, changed locally", kept="local")
                else:
                    self.git("checkout", "--ours", "--", path)
                    entry.update(rule="deleted locally, changed on the remote", kept="remote")
                self.git("add", "--", path)
                log_conflict(self.tasks_root, path, entry["rule"], entry["kept"], entry["copy"] or "the deletion")
                resolved.append(entry)
                if is_task:
                    flagged.add(home)
            for rel in sorted(flagged):
                self.flag(rel)
            if self.ok("diff", "--cached", "--quiet", "HEAD"):
                self.git("rebase", "--skip", check=False)
            else:
                self.git("-c", "core.editor=true", "rebase", "--continue", check=False)
        return resolved

    def abort_rebase(self):
        """Abort a rebase left stopped by a killed sync; first copy the working-tree files changed since (vs HEAD)
        to `<dir>/.conflicts/<UTC>-<host>/` and log them: the abort resets them."""
        when = f"{stamp()}-{host()}"
        for path in self.out("diff", "--name-only", "HEAD").splitlines():
            src = self.dir / path
            if not src.is_file():
                continue
            home, _ = self.home(path)
            copy = self.dir / home / ".conflicts" / when / (Path(path).relative_to(home) if home else path)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, copy)
            log_conflict(self.tasks_root, path, "changed during a stopped rebase (aborted)", "the state before the sync",
                         str(copy.relative_to(self.dir)))
        self.git("rebase", "--abort")

    def repair(self):
        fixed = []
        if self.rebasing():
            self.abort_rebase()
            fixed.append("aborted a stopped rebase")
        if register_driver(self.dir, self.tasks_root.parent / TASKS_BIN):
            fixed.append(f"registered the task.json merge driver ({DRIVER})")
        root = self.dir / "tasks"
        dirs = sorted(p for p in root.iterdir() if p.is_dir() and TASK_DIR_RE.match(p.name)) if root.is_dir() else []
        for d in dirs:
            for sub in SUBDIRS:
                if not (d / sub).is_dir():
                    (d / sub).mkdir()
                    fixed.append(f"created tasks/{d.name}/{sub}/")
        for path in self.git("grep", "-l", "-E", MARKER, "--", "tasks", check=False).stdout.split():
            rel, is_task = self.home(path)
            meta = read_meta(self.dir / rel) if is_task else None
            if meta is not None and not meta.get(FLAG):
                meta[FLAG] = True
                write_meta(self.dir / rel, meta)
                fixed.append(f"flagged {rel}: conflict markers in {path}")
        return fixed

    # -- steps -------------------------------------------------------------------------------------------------
    def on_trunk(self, trunk):
        """An unborn HEAD (a clone of an empty remote) is pointed at the trunk; no commits, nothing moves."""
        if not self.head():
            self.git("symbolic-ref", "HEAD", f"refs/heads/{trunk}")

    def stage(self):
        """Stage what a publish sends: everything not gitignored, except a change to a task dir another developer
        owns (ADR 0031 decision 5, C5), uncommitted or in a local commit the remote lacks: that dir is set aside
        (copied to `.conflicts/`, restored to the remote's version, logged) and listed in self.kept_out
        ({path, rule, kept, copy}) for the pull's `conflicts`. The owner is read from the working tree, so a claim
        or take-over that has just written `owner` passes."""
        self.git("add", "-A")
        theirs = self.origin(self.trunk())
        if not theirs:
            return
        dirs = {self.home(p) for p in self.out("diff", "--cached", "--name-only", theirs).splitlines()}
        me = None
        for rel in sorted(d for d, is_task in dirs if is_task):
            owner = self.owner(rel, theirs)
            if not owner:
                continue
            me = me or self.me()  # only now: a sync touching no owned dir needs no user.email
            if owner != me:
                rule = f"owned by {label(owner)}: not published"
                kept = self.set_aside(rel, rule)
                if kept:
                    self.kept_out.append({"path": rel, "rule": rule, "kept": "remote",
                                          "copy": str(kept.relative_to(self.dir))})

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
        (self.dir / SYNCED).touch()

    def synced_at(self):
        path = self.dir / SYNCED
        return path.stat().st_mtime if path.exists() else None

    def pull(self, what="checkpoint"):
        self.identity()  # fail before anything is committed or run
        if self.rebasing():
            self.abort_rebase()  # left by a sync that was killed; runs under task_lock
        trunk = self.trunk()
        self.on_trunk(trunk)
        self.kept_out = []
        self.commit_pending(what)
        kept_out = self.kept_out
        self.fetch()
        theirs, mine = self.origin(trunk), self.head()
        self.last_pull = {"pulled": 0, "changed": [], "conflicts": list(kept_out)}
        if not theirs or theirs == mine:
            return self.last_pull
        span = [theirs, "--not", mine] if mine else [theirs]
        files = self.out("log", "--format=", "--name-only", *span).split()
        changed = {"notes" if f.startswith("notes/") else "/".join(f.split("/")[:2])
                   for f in files if f.startswith("notes/") or (f.startswith("tasks/") and f.count("/") >= 2)}
        self.last_pull = {"pulled": int(self.out("rev-list", "--count", *span)), "changed": sorted(changed),
                          "conflicts": list(kept_out)}
        if not mine:
            self.git("checkout", "-q", "-B", trunk, f"refs/remotes/origin/{trunk}")
        else:
            proc = self.git("rebase", "-q", f"refs/remotes/origin/{trunk}", check=False)
            if proc.returncode:
                self.last_pull["conflicts"] += self.resolve_rebase()
            if not self.ok("merge-base", "--is-ancestor", theirs, "HEAD"):  # a rebase that refused to start
                raise TeamError(f"team: the rebase did not run: {(proc.stderr or proc.stdout).strip()}")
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
        if any("[rejected]" in line or "cannot lock ref" in line for line in refused):  # a lost ref lock: a race too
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
