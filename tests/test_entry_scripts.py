"""ADR 0010 step 1 (task #0129): every entry script in components/*/bin and components/*/hooks is the path bootstrap
plus one call into the angon/ library, and a guard imports only its own library module (hook latency). Step 2
(task #0135): scripts/angon.py is the same shape over angon.cli, with the repo root as its bootstrap."""
import ast
import importlib
import json
import os
import subprocess
import sys

import pytest

from conftest import TOOLING

HEADER = "import os\nimport sys\nfrom pathlib import Path\n"
BOOTSTRAP = 'sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))'
ROOT_BOOTSTRAP = "sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1]))"  # scripts/angon.py: the repo root
CALLS = ("sys.exit({name}())",  # F1: argv, stdin and CLAUDE_PROJECT_DIR are read by the library
         "sys.exit({name}(project_dir=Path(os.path.abspath(__file__)).parents[3]))")  # F2: project_dir from the path
GUARDS = ("tooling", "tmp", "env", "git")
SHELL_USERS = {"tooling", "tmp", "env"}  # they also load the shared splitter (task #0239)


def entry_scripts(root):
    return sorted(p for d in ("bin", "hooks") for p in root.glob(f"components/*/{d}/*")
                  if p.is_file() and "__pycache__" not in p.parts)


def dump(source):
    return [ast.dump(node) for node in ast.parse(source).body]


def violations(path, bootstrap=BOOTSTRAP):
    """[`<file>:<line>: <what>`] for one entry script; [] when it has the thin shape."""
    rel = path.name
    text = path.read_text()
    if not text.startswith("#!/usr/bin/env python3\n"):
        return [f"{rel}:1: the first line must be #!/usr/bin/env python3"]
    body = ast.parse(text).body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    want = dump(HEADER) + dump(bootstrap)
    got = [ast.dump(n) for n in body[:len(want)]]
    for i, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return [f"{rel}:{body[i].lineno}: expected `{ast.unparse(ast.parse(HEADER + bootstrap).body[i])}`"]
    if len(got) < len(want):
        return [f"{rel}: missing the imports or the bootstrap"]
    rest = body[len(want):]
    imp = rest[0] if rest else None
    if not (isinstance(imp, ast.ImportFrom) and (imp.module or "").startswith("angon.") and imp.level == 0
            and len(imp.names) == 1 and imp.names[0].asname is None):
        return [f"{rel}:{getattr(imp, 'lineno', '?')}: expected one `from angon.<x> import <name>`"]
    name = imp.names[0].name
    main = rest[1] if len(rest) > 1 else None
    calls = [dump(f'if __name__ == "__main__":\n    {c.format(name=name)}\n') for c in CALLS]
    if len(rest) != 2 or [ast.dump(main)] not in calls:
        line = getattr(main, "lineno", imp.lineno)
        return [f"{rel}:{line}: expected only `if __name__ == \"__main__\":` with `sys.exit({name}())` or "
                f"`sys.exit({name}(project_dir=...parents[3]))` after the import"]
    return []


def target(path):
    """(module, name) the thin entry script calls."""
    imp = [n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ImportFrom)][-1]
    return imp.module, imp.names[0].name


def test_entry_scripts_are_bootstrap_plus_one_call():
    scripts = entry_scripts(TOOLING)
    assert len(scripts) >= 18
    found = [v for p in scripts for v in violations(p)]
    assert found == []


def test_angon_py_is_a_launcher_over_angon_cli():
    """ADR 0010 step 2 (task #0135): the public command keeps its path; the logic lives in the library."""
    launcher = TOOLING / "scripts" / "angon.py"
    assert violations(launcher, ROOT_BOOTSTRAP) == []
    assert target(launcher) == ("angon.cli", "main")
    assert dump(launcher.read_text())[-1] == dump('if __name__ == "__main__":\n    sys.exit(main())\n')[0]  # F1
    assert os.access(launcher, os.X_OK)


def test_entry_targets_exist_and_bin_keeps_the_exec_bit():
    for p in entry_scripts(TOOLING):
        module, name = target(p)
        assert callable(getattr(importlib.import_module(module), name)), p
        if p.parent.name == "bin":
            assert os.access(p, os.X_OK), f"{p} lost its exec bit"


@pytest.mark.parametrize("text, expected", [
    ("#!/bin/sh\necho hi\n", "first line"),
    (f'#!/usr/bin/env python3\n"""Doc."""\n{HEADER}{BOOTSTRAP}\nfrom angon.x import main\nimport json\n'
     'if __name__ == "__main__":\n    sys.exit(main())\n', "expected only"),
    (f'#!/usr/bin/env python3\n{HEADER}{BOOTSTRAP}\nfrom angon.x import main\n'
     'if __name__ == "__main__":\n    main()\n', "expected only"),
    (f'#!/usr/bin/env python3\n{HEADER}{BOOTSTRAP}\nfrom angon.x import main\n'
     'if __name__ == "__main__":\n    sys.exit(main(project_dir="/x"))\n', "expected only"),
    (f'#!/usr/bin/env python3\nimport os\nimport sys\n{BOOTSTRAP}\nfrom angon.x import main\n', "expected `"),
    (f'#!/usr/bin/env python3\n{HEADER}{BOOTSTRAP}\nfrom os import path\n', "from angon"),
    (f'#!/usr/bin/env python3\n{HEADER}{BOOTSTRAP}\nfrom angon.x import main\n\n\ndef f():\n    pass\n', "expected only"),
])
def test_violations_are_flagged(tmp_path, text, expected):
    path = tmp_path / "x.py"
    path.write_text(text)
    found = violations(path)
    assert len(found) == 1 and expected in found[0]


@pytest.mark.parametrize("text", [
    f'#!/usr/bin/env python3\n"""Doc."""\n{HEADER}{BOOTSTRAP}\nfrom angon.x import main  # noqa: E402\n\n'
    'if __name__ == "__main__":\n    sys.exit(main())\n',
    f'#!/usr/bin/env python3\n{HEADER}\n{BOOTSTRAP}\nfrom angon.x.y import run\n\nif __name__ == "__main__":\n'
    '    sys.exit(run(project_dir=Path(os.path.abspath(__file__)).parents[3]))\n',
])
def test_thin_shapes_pass(tmp_path, text):
    path = tmp_path / "x.py"
    path.write_text(text)
    assert violations(path) == []


def loaded_angon_modules(module):
    code = (f"import sys, json, importlib; sys.path.insert(0, {str(TOOLING)!r}); importlib.import_module({module!r}); "
            "print(json.dumps(sorted(m for m in sys.modules if m == 'angon' or m.startswith('angon.'))))")
    return json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout)


@pytest.mark.parametrize("guard", GUARDS)
def test_a_guard_imports_only_its_own_module(guard):
    own = ["angon", "angon.guards", f"angon.guards.{guard}"] + (["angon.guards.shell"] if guard in SHELL_USERS else [])
    assert loaded_angon_modules(f"angon.guards.{guard}") == sorted(own)


def test_the_pattern_counter_imports_only_its_own_module():
    assert loaded_angon_modules("angon.patterns") == ["angon", "angon.patterns"]


def test_no_hook_imports_render_or_config():
    for p in entry_scripts(TOOLING):
        if p.parent.name != "hooks":
            continue
        loaded = loaded_angon_modules(target(p)[0])
        assert not [m for m in loaded if m.startswith(("angon.render", "angon.config"))], p
