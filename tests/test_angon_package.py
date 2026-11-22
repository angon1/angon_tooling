import ast
import json
import shutil
import subprocess
import sys

import angon

from conftest import TOOLING, run


def test_module_run_prints_version():
    out = run([sys.executable, "-m", "angon", "--version"], cwd=TOOLING)
    assert out.stdout.strip().endswith((TOOLING / "VERSION").read_text().strip())


def test_same_version_as_angon_py():
    old = run([sys.executable, str(TOOLING / "scripts" / "angon.py"), "--version"]).stdout.strip()
    new = run([sys.executable, "-m", "angon", "--version"], cwd=TOOLING).stdout.strip()
    assert old.split()[-1] == new.split()[-1]


def test_import_angon_is_the_package():
    assert hasattr(angon, "__path__")
    assert (TOOLING / "angon") in [__import__("pathlib").Path(p) for p in angon.__path__]


def test_init_is_empty_and_imports_are_stdlib():
    assert (TOOLING / "angon" / "__init__.py").read_text() == ""
    for path in (TOOLING / "angon").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            for name in names:
                top = name.split(".")[0]
                lazy_psycopg = (top, path.relative_to(TOOLING).as_posix()) == ("psycopg", "angon/db/dbmap.py")
                assert top in sys.stdlib_module_names or top == "angon" or lazy_psycopg, f"{path}: {name}"


def test_unknown_when_no_version_file(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    shutil.copytree(TOOLING / "angon", lib / "angon", ignore=shutil.ignore_patterns("__pycache__"))
    out = subprocess.run([sys.executable, "-m", "angon", "--version"], cwd=lib, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip().endswith("unknown")


def test_module_run_has_every_command_of_the_launcher(tmp_path):
    """Task #0135: `python3 -m angon` and `scripts/angon.py` are one CLI: same help, same render."""
    launcher = [sys.executable, str(TOOLING / "scripts" / "angon.py")]
    module = [sys.executable, "-m", "angon"]
    assert run(launcher + ["--help"]).stdout == run(module + ["--help"], cwd=TOOLING).stdout
    trees = []
    for name, cmd in (("a", launcher), ("b", module)):
        root = tmp_path / name
        (root / ".claude").mkdir(parents=True)
        (root / ".claude/angon.config.json").write_text(json.dumps({
            "schema_version": 3, "project_name": "demo", "project_description": "Test project.",
            "language": "English", "packages": [], "components": ["core", "tasks"], "repos": []}))
        out = run(cmd + ["--project-dir", str(root), "render"], cwd=TOOLING).stdout
        files = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
                 if p.is_file() and p.name != "manifest.json" and "__pycache__" not in p.parts}
        trees.append((out.replace(str(root), "<P>"), files))
    assert trees[0] == trees[1] and len(trees[0][1]) > 10
