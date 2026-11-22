import ast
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
    (lib / "angon").mkdir(parents=True)
    for name in ("__init__.py", "__main__.py", "cli.py"):
        (lib / "angon" / name).write_bytes((TOOLING / "angon" / name).read_bytes())
    out = subprocess.run([sys.executable, "-m", "angon", "--version"], cwd=lib, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip().endswith("unknown")
