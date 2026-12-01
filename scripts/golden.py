#!/usr/bin/env python3
"""Dev only: golden render snapshots (the normalised text of every rendered file) of two throwaway projects.

Usage: python3 scripts/golden.py record [shop|playground|tasks ...]   (default: shop playground)
A render case goes to tests/golden/render_<case>/ (one text file per rendered file, path-mirrored, see stored_path);
rendered files equal to a tooling source (the angon library, bin/hooks entry scripts, fixture repo files) are only
listed in tests/golden/render_<case>_copies.txt and compared with their source. tests/test_golden_render.py compares
a fresh render with the snapshot; after an intended change, re-record and review the git diff.
`tasks` is the behavior golden of the instance tasks.py: TASK_STEPS run on a copy of tests/golden/tasks_project
(stdout, stderr, exit code and the files each step changed) -> tests/golden/tasks_cli.json, compared by
tests/test_tasks_golden.py.
"""
import argparse
import datetime
import difflib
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
DIFF_LINES = 40  # of each changed file in a failure message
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
    """{relative path: normalised bytes} of the rendered project: files outside .git (and .git/hooks but git's own
    samples); the project path and the render date (today, ISO, as render writes it) normalised."""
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
            if name.endswith(".sample"):
                continue
            data = (project_dir / rel).read_bytes()
            if rel in VOLATILE or name in VOLATILE_NAMES:
                data = b""
            out[rel] = data.replace(str(project_dir).encode(), b"<ROOT>").replace(today, b"<TODAY>")
    return dict(sorted(out.items()))


def snapshot_dir(case):
    return GOLDEN / f"render_{case}"


def copies_file(case):
    return GOLDEN / f"render_{case}_copies.txt"


def stored_path(rel):
    """Path of a rendered file inside the snapshot dir: a leading dot and CLAUDE* get a `_` prefix, so git and Claude
    Code do not take the snapshot for a nested repo, ignore list, .claude dir or project instructions."""
    return "/".join("_" + part if part.startswith((".", "CLAUDE")) else part for part in rel.split("/"))


def rendered_path(stored):
    """The inverse of stored_path."""
    return "/".join(part[1:] if part.startswith(("_.", "_CLAUDE")) else part for part in stored.split("/"))


def _sources():
    """{bytes: [paths]} of the tooling tree (the sources a render copies verbatim), recorded snapshots excluded."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = Path(dirpath).relative_to(ROOT)
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__", "dist", ".pytest_cache")
                             and not (rel_dir == Path("tests/golden") and d.startswith("render_")))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_file():
                out.setdefault(path.read_bytes(), []).append((rel_dir / name).as_posix())
    return out


def _common_tail(a, b):
    """How many trailing path parts `a` and `b` share (picks the source of a copy among equal files)."""
    n = 0
    for x, y in zip(reversed(a.split("/")), reversed(b.split("/"))):
        if x != y:
            break
        n += 1
    return n


def record_render(project_dir, out_dir, copies_path):
    """Write the snapshot of `project_dir`: a rendered file equal to a tooling source goes to `copies_path` as
    `<path> = <source>`, every other one as text into `out_dir` (cleared first) at its stored_path."""
    sources = _sources()
    copies, texts = {}, {}
    for rel, data in snapshot(project_dir).items():
        found = None if rel in VOLATILE or Path(rel).name in VOLATILE_NAMES else sources.get(data)
        if found:
            copies[rel] = max(found, key=lambda src: _common_tail(src, rel))
        else:
            texts[stored_path(rel)] = data
    if len(texts) != len({k.lower() for k in texts}):
        raise SystemExit("two rendered paths map to one snapshot path")
    shutil.rmtree(out_dir, ignore_errors=True)
    for rel, data in texts.items():
        (Path(out_dir) / rel).parent.mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / rel).write_bytes(data)
    Path(copies_path).write_text("".join(f"{rel} = {src}\n" for rel, src in copies.items()))
    return len(texts), len(copies)


def _diff(rel, old, new, label=""):
    lines = list(difflib.unified_diff(old.decode(errors="replace").splitlines(),
                                      new.decode(errors="replace").splitlines(), "snapshot", "render", lineterm=""))
    more = [f"... {len(lines) - DIFF_LINES} more lines"] if len(lines) > DIFF_LINES else []
    return "\n".join([f"changed: {rel}{label}", *lines[:DIFF_LINES], *more])


def compare_render(project_dir, out_dir, copies_path):
    """Problems of `project_dir` against its snapshot: missing, extra and changed files (with a unified diff)."""
    now = snapshot(project_dir)
    problems = []
    for line in Path(copies_path).read_text().splitlines():
        rel, src = line.split(" = ")
        data = now.pop(rel, None)
        if data is None:
            problems.append(f"missing: {rel}")
        elif data != (ROOT / src).read_bytes():
            problems.append(_diff(rel, (ROOT / src).read_bytes(), data, f" (copy of {src})"))
    out_dir = Path(out_dir)
    stored = {p.relative_to(out_dir).as_posix(): p for p in out_dir.rglob("*") if p.is_file()}
    rendered = {stored_path(rel): (rel, data) for rel, data in now.items()}
    for key in sorted(stored.keys() | rendered.keys()):
        if key not in rendered:
            problems.append(f"missing: {rendered_path(key)}")
        elif key not in stored:
            problems.append(f"extra: {rendered[key][0]}")
        elif stored[key].read_bytes() != rendered[key][1]:
            problems.append(_diff(rendered[key][0], stored[key].read_bytes(), rendered[key][1]))
    return problems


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
    ("new idea", ["new", "--slug", "golden idea", "--status", "idea"]),
    ("new idea reuses backlog", ["new", "--slug", "second idea", "--status", "idea"]),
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
    ap.add_argument("cases", nargs="*", metavar="case", help=f"{', '.join(CASES)} or tasks (default: {', '.join(CASES)})")
    args = ap.parse_args(argv)
    for case in args.cases or CASES:
        if case not in CASES + ("tasks",):
            ap.error(f"unknown case: {case}")
        with tempfile.TemporaryDirectory(dir=os.environ.get("GOLDEN_TMP")) as tmp:
            if case == "tasks":
                steps = run_task_steps(tasks_case(Path(tmp) / "p"))
                (GOLDEN / "tasks_cli.json").write_text(json.dumps(steps, indent=1, ensure_ascii=False) + "\n")
                print(f"{GOLDEN / 'tasks_cli.json'}: {len(steps)} steps")
            else:
                texts, copies = record_render(render_case(case, Path(tmp) / "p"), snapshot_dir(case), copies_file(case))
                print(f"{snapshot_dir(case)}: {texts} files, {copies_file(case)}: {copies} verbatim copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
