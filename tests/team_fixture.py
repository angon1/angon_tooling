"""Two machines joined to one team remote (ADR 0031, task #0259): a bare repo on disk and two rendered project_dirs
A and B (`user.email` a@x and b@x in their team clones). Reused by the team tasks (0260-0266)."""
import contextlib
import sys
from pathlib import Path

from conftest import Project, git_repo, run


def bare(root, files=None, branch="main"):
    """A bare team remote under `root`: empty (HEAD on `branch`), or holding one commit with `files`."""
    remote = root / "remotes" / "team.git"
    if files:
        seed = git_repo(root / "remotes" / "seed", files)
        run(["git", "clone", "-q", "--bare", str(seed), str(remote)])
    else:
        run(["git", "init", "-q", "--bare", "-b", branch, str(remote)])
    return remote


class Team:
    """machines {"A": Project, "B": Project}, each rendered with `team` pointing at `remote` (and `repos`,
    `components`: default core and tasks)."""

    def __init__(self, root, remote=None, repos=(), components=("core", "tasks")):
        self.root = root
        self.remote = remote or bare(root)
        self.machines = {}
        for name in ("A", "B"):
            p = Project(_mkdir(root / name))
            p.config(components=list(components), repos=list(repos), team={"backend": "git", "remote": str(self.remote)})
            p.angon("render")
            run(["git", "-C", str(p.root / "team"), "config", "user.email", f"{name.lower()}@x"])
            run(["git", "-C", str(p.root / "team"), "config", "user.name", name])
            self.machines[name] = p

    def dir(self, machine):
        return self.machines[machine].root

    def run(self, machine, *args, check=True):
        """tasks.py of that machine."""
        return run([sys.executable, str(self.dir(machine) / ".claude/angon/bin/tasks.py"), *args], check=check)

    def hook(self, machine, name="session_status.py", event=None):
        """A hook of that machine (default: the session status at startup); its stdout."""
        return self.machines[machine].hook(name, event if event is not None else {"source": "startup"}).stdout

    def git(self, machine, *args, check=True):
        """git in that machine's team clone."""
        return run(["git", "-C", str(self.dir(machine) / "team"), *args], check=check)

    def write(self, machine, rel, text):
        path = self.dir(machine) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def backend(self, machine, **kw):
        from angon.tasks import team
        return team.backend_for(self.dir(machine), **kw)

    def remote_log(self, ref="main"):
        """Subjects of the remote's `ref`, newest first ([] while it has none)."""
        out = run(["git", "--git-dir", str(self.remote), "log", "--format=%s", ref], check=False)
        return out.stdout.splitlines() if out.returncode == 0 else []

    def remote_files(self, ref="main"):
        return run(["git", "--git-dir", str(self.remote), "ls-tree", "-r", "--name-only", ref]).stdout.split()

    @contextlib.contextmanager
    def offline(self):
        """The remote is unreachable inside the block."""
        away = self.remote.with_name("team.git.away")
        self.remote.rename(away)
        try:
            yield
        finally:
            away.rename(self.remote)


def _mkdir(path):
    Path(path).mkdir(parents=True)
    return path


def solo(root, name="S"):
    """A rendered project without `team` (core, tasks) under root/<name>: the starting point of `tasks.py team init`
    and `join` (task #0266)."""
    p = Project(_mkdir(Path(root) / name))
    p.config(components=["core", "tasks"], repos=[])
    p.angon("render")
    return p


def add_team(p, remote):
    """Put the `team` key into p's config (as apply-config would); no render."""
    p.config(components=["core", "tasks"], repos=[], team={"backend": "git", "remote": str(remote)})
