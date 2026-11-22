#!/usr/bin/env python3
"""Dev only: golden render snapshots (path -> sha256 of every rendered file) of two throwaway projects.

Usage: python3 scripts/golden.py record <shop|playground|tasks> [--out PATH]
Default path: tests/golden/render_<case>.json. The baseline is recorded once from the tree before a
refactoring; tests/test_golden_render.py compares a fresh render with it and lists the expected differences.
`tasks` is the behavior golden of the instance tasks.py: TASK_STEPS run on a copy of tests/golden/tasks_project
(stdout, stderr, exit code and the files each step changed) -> tests/golden/tasks_cli.json, compared by
tests/test_tasks_golden.py.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent
GOLDEN = ROOT / "tests" / "golden"
CASES = ("shop", "playground")
# files whose content holds timestamps, commits or the machine's paths: only their presence is compared
VOLATILE = {".claude/angon/manifest.json"}
VOLATILE_NAMES = {"ROADMAP.html"}  # holds a generated-at stamp, wherever the tasks dir lives
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _run(args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV})


def render_case(case, target):
    """Render `case` into the empty dir `target`; return the project dir."""
    target = Path(target).resolve()
    if case == "shop":
        sys.path.append(str(ROOT / "scripts"))  # last: `angon` is the library package, not scripts/angon.py (ADR 0010)
        from make_fixture import make_fixture
        return make_fixture(target, render=True)["project_dir"]
    src = GOLDEN / "playground"
    shutil.copytree(src / "angon_local", target / "angon_local")
    (target / ".claude").mkdir()
    shutil.copyfile(src / "angon.config.json", target / ".claude" / "angon.config.json")
    cfg = json.loads((src / "angon.config.json").read_text())
    for repo in cfg["repos"]:
        path = target / repo["path"]
        path.mkdir()
        (path / "README.md").write_text(f"# {repo['name']}\n")
        _run(["git", "init", "-q", "-b", "main"], path)
        _run(["git", "add", "-A"], path)
        _run(["git", "commit", "-qm", "initial"], path)
    (target / "angon_tooling").symlink_to(ROOT)
    _run([sys.executable, str(ROOT / "scripts" / "angon.py"), "--project-dir", str(target), "render"], target)
    return target


def snapshot(project_dir, today=None):
    """{relative path: sha256} of the rendered project: files outside .git (and .git/hooks); the project path and
    the render date (today, ISO, as render writes it) normalised."""
    project_dir = Path(project_dir)
    today = (today or datetime.date.today().isoformat()).encode()
    out = {}
    for dirpath, dirnames, filenames in os.walk(project_dir):
        rel_dir = Path(dirpath).relative_to(project_dir)
        if rel_dir.name == ".git":
            dirnames[:] = ["hooks"]
            filenames = []
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "angon_tooling")]
        for name in filenames:
            rel = (rel_dir / name).as_posix()
            data = (project_dir / rel).read_bytes()
            if rel in VOLATILE or name in VOLATILE_NAMES:
                data = b""
            data = data.replace(str(project_dir).encode(), b"<ROOT>").replace(today, b"<TODAY>")
            out[rel] = hashlib.sha256(data).hexdigest()
    return dict(sorted(out.items()))


def diff(baseline, now):
    """{path: "added" | "changed" | "removed"} between two snapshots."""
    result = {p: "added" for p in now.keys() - baseline.keys()}
    result.update({p: "removed" for p in baseline.keys() - now.keys()})
    result.update({p: "changed" for p in baseline.keys() & now.keys() if baseline[p] != now[p]})
    return dict(sorted(result.items()))


TASKS_FIXTURE = GOLDEN / "tasks_project"
# (name, tasks.py args): reads first, then writes, then reads again; ids refer to tests/golden/tasks_project
TASK_STEPS = [
    ("list", ["list"]),
    ("show non-ascii", ["show", "0074"]),
    ("show short id", ["show", "7"]),
    ("show missing", ["show", "9999"]),
    ("next", ["next"]),
    ("next parent", ["next", "--parent", "0004"]),
    ("build-map", ["build-map"]),
    ("stats", ["stats", "--as-of", "2025-12-31"]),
    ("stats json", ["stats", "--as-of", "2025-11-14", "--json"]),
    ("stats bad as-of", ["stats", "--as-of", "nonsense"]),
    ("cleanup", ["cleanup"]),
    ("new", ["new", "--slug", "Golden New", "--type", "feature", "--repos", "api", "--description", "d"]),
    ("new planned child", ["new", "--slug", "child", "--type", "feature", "--status", "planned", "--parent", "0062",
                           "--depends-on", "0061", "--repos", "web"]),
    ("new insert-before", ["new", "--slug", "inserted", "--type", "milestone", "--status", "planned",
                           "--parent", "0001", "--insert-before", "0010"]),
    ("new container with repos", ["new", "--slug", "bad", "--type", "milestone", "--repos", "api"]),
    ("new unknown type", ["new", "--slug", "bad", "--type", "nonsense"]),
    ("new-batch", ["new-batch", "notes/plans/ok.json"]),
    ("new-batch invalid", ["new-batch", "notes/plans/bad.json"]),
    ("new-batch missing file", ["new-batch", "notes/plans/none.json"]),
    ("update start child", ["update", "0077", "--status", "in_progress"]),
    ("update start under blocked", ["update", "0071", "--status", "in_progress"]),
    ("update touch", ["update", "0071", "--touch", "a.py,b.py", "--touch", "a.py"]),
    ("update done refused", ["update", "0071", "--status", "done"]),
    ("close last child", ["close", "0071"]),
    ("close container", ["close", "0069"]),
    ("close done again", ["close", "0071"]),
    ("update dependency cycle", ["update", "0061", "--depends-on", "0077"]),
    ("update parent cycle", ["update", "0001", "--parent", "0062"]),
    ("update repos", ["update", "0063", "--repos", "api,web", "--title", "Renamed"]),
    ("update repos cleared", ["update", "0063", "--repos", ""]),
    ("update abandon", ["update", "0065", "--status", "abandoned"]),
    ("update reopen", ["update", "0073", "--status", "planned", "--external-ref", "PROJ-1"]),
    ("update unknown repo", ["update", "0064", "--repos", "nope"]),
    ("update missing", ["update", "9999", "--status", "planned"]),
    ("close missing", ["close", "9999"]),
    ("cleanup delete", ["cleanup", "--delete", "notes/scratch/x.md", "stray.txt"]),
    ("cleanup delete refused", ["cleanup", "--delete", "tasks"]),
    ("cleanup delete top-level dir", ["cleanup", "--delete", "old_clone/"]),
    ("list after", ["list"]),
    ("next after", ["next"]),
    ("stats after", ["stats", "--as-of", "2030-01-01", "--json"]),
    ("build-map after", ["build-map"]),
]
TS_RE = re.compile(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


def tasks_case(target):
    """Copy the tasks fixture into the empty dir `target` and render it (core + tasks); return the project dir."""
    target = Path(target).resolve()
    shutil.copytree(TASKS_FIXTURE, target, symlinks=True)
    (target / ".claude").mkdir()
    (target / "angon.config.json").replace(target / ".claude" / "angon.config.json")
    (target / "angon_tooling").symlink_to(ROOT)
    _run([sys.executable, str(ROOT / "scripts" / "angon.py"), "--project-dir", str(target), "render"], target)
    return target


def normalise(data, project_dir):
    """Bytes without what changes per run: the project path, timestamps, today's date."""
    data = data.replace(str(project_dir).encode(), b"<ROOT>")
    data = TS_RE.sub(b"<TS>", data)
    return data.replace(datetime.date.today().isoformat().encode(), b"<DATE>")


def _data_files(project_dir):
    """{relative path: sha256} of the project data the tasks CLI reads or writes (everything but tooling)."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(project_dir):
        rel_dir = Path(dirpath).relative_to(project_dir)
        dirnames[:] = [d for d in dirnames if d not in (".claude", "angon_tooling", "__pycache__")]
        for name in filenames:
            rel = (rel_dir / name).as_posix()
            data = b"" if name in VOLATILE_NAMES else normalise((project_dir / rel).read_bytes(), project_dir)
            out[rel] = hashlib.sha256(data).hexdigest()
    return out


def run_task_steps(project_dir):
    """Run TASK_STEPS with the instance tasks.py; per step: args, exit, stdout, stderr, files changed."""
    project_dir = Path(project_dir)
    tasks_py = project_dir / ".claude" / "angon" / "bin" / "tasks.py"
    before = _data_files(project_dir)
    steps = []
    for name, args in TASK_STEPS:
        proc = subprocess.run([sys.executable, str(tasks_py), "--project-dir", str(project_dir), *args],
                              cwd=project_dir, capture_output=True)
        now = _data_files(project_dir)
        changed = {p: now.get(p, "removed") for p in sorted(before.keys() | now.keys()) if before.get(p) != now.get(p)}
        before = now
        steps.append({"name": name, "args": args, "exit": proc.returncode,
                      "stdout": normalise(proc.stdout, project_dir).decode(),
                      "stderr": normalise(proc.stderr, project_dir).decode(), "changed": changed})
    return steps


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=["record"])
    ap.add_argument("case", choices=CASES + ("tasks",))
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if args.case == "tasks":
        out = Path(args.out) if args.out else GOLDEN / "tasks_cli.json"
        with tempfile.TemporaryDirectory(dir=os.environ.get("GOLDEN_TMP")) as tmp:
            snap = run_task_steps(tasks_case(Path(tmp) / "p"))
        what = "steps"
    else:
        out = Path(args.out) if args.out else GOLDEN / f"render_{args.case}.json"
        with tempfile.TemporaryDirectory(dir=os.environ.get("GOLDEN_TMP")) as tmp:
            snap = snapshot(render_case(args.case, Path(tmp) / "p"))
        what = "files"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
    print(f"{out}: {len(snap)} {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
