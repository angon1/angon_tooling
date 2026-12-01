import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLING = Path(__file__).resolve().parent.parent
ANGON = TOOLING / "scripts" / "angon.py"


def run(args, cwd=None, stdin=None, env=None, check=True):
    proc = subprocess.run(args, cwd=cwd, input=stdin, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and proc.returncode != 0:
        raise AssertionError(f"{args} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
    return proc


def git_repo(path, files=None, branch="main"):
    path.mkdir(parents=True, exist_ok=True)
    run(["git", "init", "-q", "-b", branch, str(path)])
    for rel, content in (files or {}).items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(content)
    if files:
        run(["git", "-C", str(path), "add", "-A"])
        run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"])
    return path


class Project:
    def __init__(self, root):
        self.root = root
        (root / "angon_tooling").symlink_to(TOOLING)

    def config(self, **overrides):
        cfg = {
            "schema_version": 3,
            "project_name": "demo",
            "project_description": "Test project.",
            "language": "English",
            "packages": [], "components": ["core"],
            "repos": [],
        }
        cfg.update(overrides)
        path = self.root / ".claude" / "angon.config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg, indent=2))
        return cfg

    def angon(self, *args, check=True):
        return run([sys.executable, str(self.root / "angon_tooling" / "scripts" / "angon.py"),
                    "--project-dir", str(self.root), *args], check=check)

    def read(self, rel):
        return (self.root / rel).read_text()

    def exists(self, rel):
        return (self.root / rel).exists()

    def hook(self, name, event, env=None):
        return run([sys.executable, str(self.root / ".claude/angon/hooks" / name)], stdin=json.dumps(event),
                   env={"CLAUDE_PROJECT_DIR": str(self.root), **(env or {})}, check=False)

    def tasks(self, *args, check=True):
        return run([sys.executable, str(self.root / ".claude/angon/bin/tasks.py"), *args], check=check)


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


ALL_COMPONENTS = ["core", "tasks", "tmp-guard", "handoff", "maps", "specialists",
               "git-guard", "permissions", "session-status", "feedback", "env"]

TWO_REPOS = [
    {"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API", "tech": ["python", "fastapi"],
     "stacks": ["python-uv", "fastapi"], "test_command": "uv run pytest", "rules": ["Routes under /api/v1."]},
    {"name": "svc-web", "alias": "web", "path": "svc-web", "description": "Web", "tech": ["react"],
     "stacks": ["react-vite-ts"], "test_command": "npm test"},
]

# the repo root first: `angon` is the library package; scripts/angon.py is only its CLI launcher (ADR 0010)
sys.path.insert(0, str(TOOLING))
sys.path.insert(1, str(TOOLING / "scripts"))


@pytest.fixture
def two_machines(tmp_path_factory):
    """Machines A and B joined to one bare team remote (tests/team_fixture.py, ADR 0031)."""
    from team_fixture import Team
    return Team(tmp_path_factory.mktemp("team"), components=("core", "tasks", "session-status"))
