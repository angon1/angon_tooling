#!/usr/bin/env python3
"""Dev only: golden render snapshots (path -> sha256 of every rendered file) of two throwaway projects.

Usage: python3 scripts/golden.py record <shop|playground> [--out PATH]
Default path: tests/golden/render_<case>.json. The baseline is recorded once from the tree before a
refactoring; tests/test_golden_render.py compares a fresh render with it and lists the expected differences.
"""
import argparse
import hashlib
import json
import os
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
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _run(args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV})


def render_case(case, target):
    """Render `case` into the empty dir `target`; return the project dir."""
    target = Path(target).resolve()
    if case == "shop":
        sys.path.insert(0, str(ROOT / "scripts"))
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


def snapshot(project_dir):
    """{relative path: sha256} of the rendered project: files outside .git (and .git/hooks), project path normalised."""
    project_dir = Path(project_dir)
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
            if rel in VOLATILE:
                data = b""
            data = data.replace(str(project_dir).encode(), b"<ROOT>")
            out[rel] = hashlib.sha256(data).hexdigest()
    return dict(sorted(out.items()))


def diff(baseline, now):
    """{path: "added" | "changed" | "removed"} between two snapshots."""
    result = {p: "added" for p in now.keys() - baseline.keys()}
    result.update({p: "removed" for p in baseline.keys() - now.keys()})
    result.update({p: "changed" for p in baseline.keys() & now.keys() if baseline[p] != now[p]})
    return dict(sorted(result.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=["record"])
    ap.add_argument("case", choices=CASES)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else GOLDEN / f"render_{args.case}.json"
    with tempfile.TemporaryDirectory(dir=os.environ.get("GOLDEN_TMP")) as tmp:
        snap = snapshot(render_case(args.case, Path(tmp) / "p"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=1) + "\n")
    print(f"{out}: {len(snap)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
