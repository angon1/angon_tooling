"""Two machines on one sync-client drive (ADR 0031, task #0267): each project_dir links `team/` to its own folder
under `drives/`, and FakeClient.sync() plays the sync client between those folders, writing the client's conflict-copy
names. Owner ids come from a global gitconfig per machine (`a@x`, `b@x`)."""
import contextlib
import os
import shutil
import sys
from datetime import date
from pathlib import Path

from conftest import Project, run

STYLES = ("gdrive", "onedrive", "dropbox")


def copy_name(rel, host, style, taken):
    """The name the client gives the losing version of `rel` (written on `host`)."""
    path = Path(rel)
    stem, suffix = path.stem, path.suffix
    if style == "onedrive":
        name = f"{stem}-{host.upper()}{suffix}"
    elif style == "dropbox":
        name = f"{stem} ({host}'s conflicted copy {date.today().isoformat()}){suffix}"
    else:
        n = 1
        while (name := f"{stem} ({n}){suffix}") in taken:
            n += 1
    return (path.parent / name).as_posix()


class FakeClient:
    """Syncs the folders {host: Path} like a sync client: a file new or changed since the last sync on one side is
    copied to the others; changed on two sides, the newest version keeps the name and every other one becomes a
    conflict copy (style: gdrive `x (1).ext`, onedrive `x-HOST.ext`, dropbox `x (host's conflicted copy <date>).ext`);
    a file deleted on one side, unchanged on the others, is deleted everywhere, and so is a dir (a renamed task dir)
    whose files are all unchanged since the last sync."""

    def __init__(self, folders, style="gdrive"):
        self.folders, self.style = folders, style
        self.seen = {}  # rel -> content at the last sync
        self.seen_dirs = set()  # dirs at the last sync

    def files(self, folder):
        return {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()}

    def dirs(self, folder):
        return {d.relative_to(folder).as_posix() for d in folder.rglob("*") if d.is_dir()}

    def sync(self):
        gone = self.seen_dirs - set.intersection(*(self.dirs(f) for f in self.folders.values()))
        for rel in sorted(gone):
            for folder in self.folders.values():
                d = folder / rel
                if d.is_dir() and all(p.read_bytes() == self.seen.get(p.relative_to(folder).as_posix())
                                      for p in d.rglob("*") if p.is_file()):
                    shutil.rmtree(d)
        trees = {host: self.files(folder) for host, folder in self.folders.items()}
        for folder in self.folders.values():  # empty dirs too (task subdirs)
            for other in self.folders.values():
                for d in other.rglob("*"):
                    if d.is_dir():
                        (folder / d.relative_to(other)).mkdir(parents=True, exist_ok=True)
        for rel in sorted(set().union(*trees.values())):
            versions = {host: tree[rel] for host, tree in trees.items() if rel in tree}
            contents = {host: p.read_bytes() for host, p in versions.items()}
            if rel in self.seen and len(versions) < len(self.folders) and \
                    all(c == self.seen[rel] for c in contents.values()):
                for p in versions.values():
                    p.unlink()
                continue
            changed = {h for h, c in contents.items() if c != self.seen.get(rel)} or set(contents)
            newest = max(changed, key=lambda h: versions[h].stat().st_mtime_ns)
            for host, content in contents.items():
                if host in changed and content != contents[newest]:
                    taken = {Path(r).name for t in trees.values() for r in t}
                    name = copy_name(rel, host, self.style, taken)
                    for folder in self.folders.values():
                        (folder / name).write_bytes(content)
            for folder in self.folders.values():
                target = folder / rel
                if not target.exists() or target.read_bytes() != contents[newest]:
                    target.write_bytes(contents[newest])
        first = next(iter(self.folders.values()))
        self.seen = {rel: p.read_bytes() for rel, p in self.files(first).items()}
        self.seen_dirs = self.dirs(first)


class DriveTeam:
    """machines {"A": Project, "B": Project}, rendered with team backend drive on drives/A and drives/B, and the
    client syncing them."""

    def __init__(self, root, style="gdrive", components=("core", "tasks")):
        self.root = Path(root)
        self.folders = {name: self.root / "drives" / name for name in ("A", "B")}
        self.client = FakeClient(self.folders, style)
        self.machines = {}
        for name, folder in self.folders.items():
            folder.mkdir(parents=True)
            (self.root / f"{name}.gitconfig").write_text(f"[user]\n\temail = {name.lower()}@x\n\tname = {name}\n")
            (self.root / name).mkdir()
            p = Project(self.root / name)
            p.config(components=list(components), repos=[], team={"backend": "drive", "remote": str(folder)})
            p.angon("render")
            self.machines[name] = p

    def dir(self, machine):
        return self.machines[machine].root

    def env(self, machine):
        return {"GIT_CONFIG_GLOBAL": str(self.root / f"{machine}.gitconfig")}

    def run(self, machine, *args, check=True):
        """tasks.py of that machine."""
        return run([sys.executable, str(self.dir(machine) / ".claude/angon/bin/tasks.py"), *args],
                   env=self.env(machine), check=check)

    @contextlib.contextmanager
    def on(self, machine):
        """In-process library calls as that machine's developer."""
        old = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ.update(self.env(machine))
        try:
            yield self.dir(machine)
        finally:
            if old is None:
                os.environ.pop("GIT_CONFIG_GLOBAL")
            else:
                os.environ["GIT_CONFIG_GLOBAL"] = old
