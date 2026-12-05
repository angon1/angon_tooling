"""`angon.py upgrade [--ref vX.Y.Z]` (task #0244): upgrade a git checkout of angon_tooling in one command.

Refuses a dirty or non-git checkout, fetches tags (forced: a tag moved upstream replaces the local one, task #0288),
checks out the ref (a tag only, task #0254: a fetch does not move local branches; default: the newest stable vX.Y.Z
tag, never a pre-release such as vX.Y.Z-exp.N), then runs render and doctor of the **checked-out** code in a
subprocess (this process still holds the old code). Migration notes count from the instance manifest's
tooling_version (task #0296), else the checkout's VERSION. It never applies a pending config draft: render validates the
installed config with the new code.
"""
import re
import subprocess
import sys
from pathlib import Path

from angon.config.base import DRAFT_REL, TOOLING_ROOT, die
from angon.manifest import instance_version

SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")
SECTION = re.compile(r"^## \[(\d+\.\d+\.\d+)\]", re.M)


def semver(text):
    """(major, minor, patch) of a bare `X.Y.Z` or tag `vX.Y.Z`; None for anything else (pre-release included)."""
    m = SEMVER.fullmatch(text.removeprefix("v"))
    return tuple(map(int, m.groups())) if m else None


def newest_tag(names):
    """The highest `vX.Y.Z` tag by number, or None; pre-release and other tags are ignored."""
    tags = [n for n in names if n.startswith("v") and semver(n)]
    return max(tags, key=semver, default=None)


def crossed_migrations(changelog, old, new):
    """Versions V with old < V <= new whose CHANGELOG section has a "### Migration from" heading, in file order."""
    lo, hi = semver(old), semver(new)
    if not lo or not hi:
        return []
    parts = SECTION.split(changelog)  # [head, version, body, version, body, ...]
    return [v for v, body in zip(parts[1::2], parts[2::2])
            if lo < semver(v) <= hi and "### Migration from" in body]


def git(tooling, *args):
    proc = subprocess.run(["git", "-C", str(tooling), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        die(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def read(path):
    return path.read_text().strip() if path.exists() else ""


def angon(tooling, project_dir, cmd):
    """Run `cmd` of the checked-out angon.py; its output streams through. Return its exit code."""
    sys.stdout.flush()
    return subprocess.run([sys.executable, str(tooling / "scripts" / "angon.py"),
                           "--project-dir", str(project_dir), cmd]).returncode


def upgrade(tooling, project_dir, ref):
    """Check out `ref` (default: the newest vX.Y.Z tag) in `tooling`, then render and doctor `project_dir` with it.
    Return render's exit code when it fails, else doctor's."""
    tooling, project_dir = Path(tooling), Path(project_dir)
    if not (tooling / ".git").exists():
        die('angon_tooling is not a git checkout (release archive): update it by hand, README "Updating"')
    if git(tooling, "status", "--porcelain"):
        die("angon_tooling has uncommitted changes: commit, stash or discard them first")
    tag = subprocess.run(["git", "-C", str(tooling), "describe", "--tags", "--exact-match"],
                         capture_output=True, text=True).stdout.strip()
    old_sha = git(tooling, "rev-parse", "--short", "HEAD")
    before = tag or old_sha
    branch = subprocess.run(["git", "-C", str(tooling), "symbolic-ref", "-q", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    old_version = instance_version(project_dir) or read(tooling / "VERSION")  # what the instance crossed (#0296)
    git(tooling, "fetch", "--tags", "--force", "--quiet")
    newest = newest_tag(git(tooling, "tag", "-l", "v*").split())
    if ref and subprocess.run(["git", "-C", str(tooling), "rev-parse", "-q", "--verify", f"refs/tags/{ref}"],
                              capture_output=True).returncode:
        die(f"--ref '{ref}' is not a release tag: branches are not upgrade targets (a fetch does not update them); "
            f"pass a tag (newest: {newest or 'none'})")
    target = ref or newest
    if not target:
        die("no vX.Y.Z tag in angon_tooling: pass --ref")
    git(tooling, "-c", "advice.detachedHead=false", "checkout", "-q", target)
    new_version = read(tooling / "VERSION")
    new_sha = git(tooling, "rev-parse", "--short", "HEAD")

    moved = target == before and not branch and new_sha != old_sha  # a tag moved upstream (task #0295)
    back = branch or (old_sha if moved else before)
    if target == before and not branch:
        print(f"angon_tooling: {target} (tag moved: {old_sha} → {new_sha})" if moved
              else f"angon_tooling: already at {target}")
    else:
        print(f"angon_tooling: {branch or before} → {target}")
    if branch:
        print(f"note: was on branch {branch}; now detached at {target} (back: git -C angon_tooling switch {branch})")
    old, new = semver(old_version), semver(new_version)
    if old and new and new < old:
        print(f"note: {new_version} is older than {old_version} (downgrade)")
    elif old and new:
        for version in crossed_migrations(read(tooling / "CHANGELOG.md"), old_version, new_version):
            print(f'read CHANGELOG.md [{version}] "Migration from ..." before going on')
    if (project_dir / DRAFT_REL).exists():
        print(f"note: a config draft is pending; it was not applied ({DRAFT_REL}: apply-config, then render)")

    code = angon(tooling, project_dir, "render")
    if code:
        print("render failed: fix the above, then python3 angon_tooling/scripts/angon.py render "
              f"(back: git -C angon_tooling checkout {back})")
        return code
    code = angon(tooling, project_dir, "doctor")
    print("restart the Claude Code session: it keeps the old skills and hooks until then")
    return code


def cmd_upgrade(args):
    return upgrade(TOOLING_ROOT, Path(args.project_dir).resolve(), args.ref)
