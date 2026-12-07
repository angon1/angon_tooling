#!/usr/bin/env python3
"""Smoke-test release archives as a user installs them (no model): install, render, doctor, first task, export,
update, uninstall, reinstall, each in a fresh project_dir with one git repo.

    python3 scripts/smoke_release.py [ARCHIVE ...] [--release vX.Y.Z [--repo R]] [--docker [--python 3.12,3.13]]
                                     [--work DIR]

No ARCHIVE and no --release: build HEAD with scripts/build_release.py (into dist/) and smoke both archives.
--release: download the release assets with `gh release download` first. --docker: run the same script in a clean
`python:<v>-slim` image (+ git, curl) per Python version as the calling user; the container sees only this file and the
archives. When `angon_install.sh` sits next to the archives (a build, a release), one more step, `installer`, runs it
into a fresh dir with `--yes -- --preset recommended`: from the dev archive next to it over file://, or with --release
from the published release itself. Prints `PASS|FAIL <archive> <step> <seconds>` per step; full output in
<work>/<archive>/smoke.log. Exit 1 when a step failed (the first failed step ends that archive; the next archive still
runs). Default work dir: dist/smoke/ (gitignored).
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent
HOOKS = ("pre-commit", "pre-push", "commit-msg")
# what uninstall leaves (README "Uninstall"), besides the user's repo and angon_tooling/ itself
KEPT = {"tasks", "notes", "docs", "angon_local", ".claude/angon.config.json", "Makefile", "CLAUDE.local.md",
        ".claude/settings.local.json"}


class Fail(Exception):
    pass


def check(ok, message):
    if not ok:
        raise Fail(message)


class Smoke:
    """One archive in <work>/<stem>/: project in proj/, log in smoke.log."""

    def __init__(self, archive, work):
        self.archive = archive.resolve()
        self.stem = archive.name.removesuffix(".tar.gz")
        self.tester = self.stem.endswith("-tester")
        self.dir = work.resolve() / self.stem
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.proj = self.dir / "proj"
        self.log = self.dir / "smoke.log"

    def sh(self, *args, cwd=None):
        """Run a command in proj/ with empty stdin (no tty), log it; Fail on a non-zero exit."""
        proc = subprocess.run([str(a) for a in args], cwd=cwd or self.proj, input="", capture_output=True, text=True)
        with self.log.open("a") as f:
            f.write(f"$ {' '.join(map(str, args))}\n{proc.stdout}{proc.stderr}(exit {proc.returncode})\n")
        check(proc.returncode == 0, f"{args[0]} {args[1] if len(args) > 1 else ''} exited {proc.returncode}")
        return proc.stdout

    def angon(self, *args):
        return self.sh(sys.executable, "angon_tooling/scripts/angon.py", "--project-dir", self.proj, *args)

    def files(self):
        """Every path under proj/ but angon_tooling/ and the repo's .git (its hooks dir kept)."""
        return sorted(str(p.relative_to(self.proj)) for p in self.proj.rglob("*")
                      if p.parts[len(self.proj.parts)] not in ("angon_tooling", "angon_tooling.old")
                      and (".git" not in p.parts or "hooks" in p.parts))

    def hooks(self):
        hooks = self.proj / "app/.git/hooks"
        return sorted(n for n in HOOKS if (hooks / n).exists() and f"# angon-{n}:" in (hooks / n).read_text())

    # the steps, in order

    def sha256(self):
        sums = self.archive.with_name(self.archive.name + ".sha256")
        check(sums.is_file(), f"no {sums.name}")
        want, name = sums.read_text().split()
        got = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.note(f"sha256 {got} (file {want} {name})")
        check(name == self.archive.name and got == want, "sha256 mismatch")

    def project(self):
        app = self.proj / "app"
        app.mkdir(parents=True)
        (app / "README.md").write_text("# app\n")
        (app / "main.py").write_text("def add(a, b):\n    return a + b\n")
        self.sh("git", "init", "-q", "-b", "main", app)
        self.sh("git", "-C", app, "add", "-A")
        self.sh("git", "-C", app, "-c", "user.email=smoke@example.com", "-c", "user.name=smoke", "commit", "-qm", "init")

    def unpack(self):
        self.sh("tar", "xzf", self.archive)
        check((self.proj / "angon_tooling/install.sh").is_file(), "no angon_tooling/install.sh")

    def install(self):
        self.sh("bash", "angon_tooling/install.sh", "--preset", "recommended")
        check((self.proj / "notes/angon.config.draft.json").is_file(), "no notes/angon.config.draft.json")

    def render(self):
        """Answer the facts /angon-init asks (install.sh leaves them empty), then apply and render."""
        draft = self.proj / "notes/angon.config.draft.json"
        raw = json.loads(draft.read_text())
        raw["project_description"] = "Smoke test project."
        for repo in raw["repos"]:
            repo.update(description="The app.", test_command="python3 -m pytest")
        draft.write_text(json.dumps(raw, indent=2))
        self.angon("apply-config", "notes/angon.config.draft.json")
        self.angon("render")

    def doctor(self):
        check("no problems found" in self.angon("doctor"), "doctor found problems")

    def files_step(self):
        want = ["CLAUDE.md", ".claude/settings.json"] + [f".claude/skills/angon-{s}/SKILL.md"
                                                         for s in ("init", "start", "adopt")]
        check(not [w for w in want if not (self.proj / w).is_file()], f"missing: {want}")

    def git_hooks(self):
        check(self.hooks() == sorted(HOOKS), f"angon hooks in app: {self.hooks()}")

    def first_task(self):
        self.sh(sys.executable, ".claude/angon/bin/tasks.py", "new", "--slug", "first-task", "--title", "First task")
        check((self.proj / "tasks/0001_first_task/memo.md").is_file(), "no tasks/0001_first_task/memo.md")

    def feedback_export(self):
        self.angon("feedback", "export")
        check((self.proj / "notes/angon_feedback_export.md").is_file(), "no notes/angon_feedback_export.md")

    def package(self):
        components = json.loads((self.proj / ".claude/angon/manifest.json").read_text())["components"]
        check(("feedback" in components) == self.tester, f"component feedback on: {'feedback' in components}")

    def update(self):
        (self.proj / "angon_tooling").rename(self.proj / "angon_tooling.old")
        self.unpack()
        self.angon("render")
        self.doctor()
        shutil.rmtree(self.proj / "angon_tooling.old")

    def uninstall_plan(self):
        before = self.files()
        self.sh("bash", "angon_tooling/uninstall.sh")
        check(self.files() == before, "the uninstall plan changed files")

    def uninstall(self):
        self.sh("bash", "angon_tooling/uninstall.sh", "--yes")
        left = [f for f in self.files() if not f.startswith("app") and not any(
            f == k or f.startswith(k + "/") or k.startswith(f + "/") for k in KEPT)]
        check(not left, f"left after uninstall: {left}")
        check(self.sh("git", "-C", "app", "status", "--porcelain") == "", "app is not clean")
        check(self.hooks() == [], f"angon hooks left: {self.hooks()}")

    def reinstall(self):
        config = (self.proj / ".claude/angon.config.json").read_bytes()
        check("no questions" in self.sh("bash", "angon_tooling/install.sh"), "install.sh asked questions")
        check((self.proj / ".claude/angon.config.json").read_bytes() == config, "the config changed")
        self.angon("render")
        self.doctor()

    STEPS = (("sha256", sha256), ("project", project), ("unpack", unpack), ("install", install), ("render", render),
             ("doctor", doctor), ("files", files_step), ("git-hooks", git_hooks), ("first-task", first_task),
             ("feedback-export", feedback_export), ("package", package), ("update", update),
             ("uninstall-plan", uninstall_plan), ("uninstall", uninstall), ("reinstall", reinstall))

    def note(self, text):
        with self.log.open("a") as f:
            f.write(text + "\n")

    def run(self):
        """Run the steps until one fails; True when all passed."""
        self.proj.mkdir()
        for n, (name, fn) in enumerate(self.STEPS, 1):
            self.note(f"== {name}")
            start = time.monotonic()
            try:
                fn(self)
            except (Fail, OSError, ValueError, KeyError) as err:
                self.note(f"FAIL: {err}")
                print(f"FAIL {self.stem} {name} {time.monotonic() - start:.1f}s: {err} (see {self.log})", flush=True)
                print(f"{self.stem}: {n - 1}/{len(self.STEPS)} steps passed", flush=True)
                return False
            print(f"PASS {self.stem} {name} {time.monotonic() - start:.1f}s", flush=True)
        print(f"{self.stem}: {len(self.STEPS)}/{len(self.STEPS)} steps passed", flush=True)
        return True


def version_of(archive):
    return archive.name.removeprefix("angon_tooling-").removesuffix(".tar.gz").removesuffix("-tester")


def installer(script, version, work, published=False):
    """Run the one-command installer into <work>/installer/proj: the dev archive of the version next to it over
    file://, or (published) the published release itself. True when it passed."""
    start = time.monotonic()
    dest = work.resolve() / "installer"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    log = dest / "smoke.log"
    env = dict(os.environ)
    try:
        if not published:
            dev = script.parent / f"angon_tooling-{version}.tar.gz"
            check(dev.is_file(), f"no {dev.name} next to {script}")
            rel = dest / "release" / f"v{version}"
            rel.mkdir(parents=True)
            for f in (dev, dev.with_name(dev.name + ".sha256")):
                shutil.copy(f, rel / f.name)
            env["ANGON_RELEASE_URL"] = f"file://{dest / 'release'}"
        proc = subprocess.run(["bash", str(script), "proj", "--yes", "--version", version, "--", "--preset",
                               "recommended"], cwd=dest, input="", capture_output=True, text=True, env=env)
        log.write_text(f"{proc.stdout}{proc.stderr}(exit {proc.returncode})\n")
        proj = dest / "proj"
        check(proc.returncode == 0, f"angon_install.sh exited {proc.returncode}")
        check((proj / "angon_tooling/VERSION").read_text().strip() == version, "wrong angon_tooling/VERSION")
        check((proj / "notes/angon.config.draft.json").is_file(), "no notes/angon.config.draft.json")
        check((proj / ".claude/skills/angon-init/SKILL.md").is_file(), "no angon-init skill")
        check(f"cd {proj} && claude" in proc.stdout, "no `cd <dir> && claude` line")
    except (Fail, OSError) as err:
        print(f"FAIL angon_install.sh installer {time.monotonic() - start:.1f}s: {err} (see {log})", flush=True)
        return False
    print(f"PASS angon_install.sh installer {time.monotonic() - start:.1f}s", flush=True)
    return True


def built():
    """Build HEAD; the two archives build_release.py wrote."""
    out = subprocess.run([sys.executable, str(ROOT / "scripts/build_release.py")], capture_output=True, text=True,
                         check=True).stdout
    print(out, end="")
    return [ROOT / line.split()[1] for line in out.splitlines() if line.startswith("wrote ") and ".tar.gz" in line]


def downloaded(tag, repo, work):
    dest = work / "release"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    subprocess.run(["gh", "release", "download", tag, "-R", repo, "-p", "angon_tooling-*", "-p", "angon_install.sh",
                    "-D", str(dest)], check=True)
    return sorted(dest.glob("*.tar.gz"))


def docker(archives, pythons, work):
    """Copy the archives into <work>/archives and run this script on them in one container per Python version."""
    dest = work / "archives"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for a in archives:
        shutil.copy(a, dest)
        if a.with_name(a.name + ".sha256").exists():
            shutil.copy(a.with_name(a.name + ".sha256"), dest)
    script = archives[0].parent / "angon_install.sh"
    if script.is_file():  # the installer step: the script and the dev archive of the same version
        dev = script.parent / f"angon_tooling-{version_of(archives[0])}.tar.gz"
        for f in (script, dev, dev.with_name(dev.name + ".sha256")):
            if f.exists() and not (dest / f.name).exists():
                shutil.copy(f, dest)
    ok = True
    for v in pythons:
        tag = f"angon-smoke2:py{v}"  # 2: with curl (angon_install.sh)
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode != 0:
            dockerfile = (f"FROM python:{v}-slim\nRUN apt-get update && apt-get install -y --no-install-recommends "
                          "git curl ca-certificates && rm -rf /var/lib/apt/lists/*\n")
            subprocess.run(["docker", "build", "-q", "-t", tag, "-"], input=dockerfile, text=True, check=True)
        print(f"== python {v} ({tag})", flush=True)
        (work / "home").mkdir(exist_ok=True)
        proc = subprocess.run([
            "docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/work/home",
            "-v", f"{Path(__file__).resolve()}:/smoke/smoke_release.py:ro", "-v", f"{work.resolve()}:/work", tag,
            "python3", "/smoke/smoke_release.py", *[f"/work/archives/{a.name}" for a in archives],
            "--work", f"/work/py{v}"])
        ok &= proc.returncode == 0
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("archives", nargs="*", type=Path)
    ap.add_argument("--release", help="a release tag (vX.Y.Z): download its assets with gh")
    ap.add_argument("--repo", default="angon1/angon_tooling")
    ap.add_argument("--docker", action="store_true", help="run in a clean python:<v>-slim container per version")
    ap.add_argument("--python", default="3.12,3.13,3.14", help="the versions for --docker")
    ap.add_argument("--work", type=Path, default=ROOT / "dist/smoke")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    archives = args.archives or (downloaded(args.release, args.repo, args.work) if args.release else built())
    if args.docker:
        ok = docker(archives, args.python.split(","), args.work)
    else:
        print(f"python {sys.version.split()[0]}, work dir {args.work}", flush=True)
        ok = all([Smoke(a, args.work).run() for a in archives])
        script = archives[0].parent / "angon_install.sh" if archives else None
        if script and script.is_file():
            published = bool(args.release and not args.archives)
            ok &= installer(script, version_of(archives[0]), args.work, published)
    print("smoke: all passed" if ok else "smoke: FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
