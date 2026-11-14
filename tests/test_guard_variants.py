import subprocess

import pytest

from conftest import TWO_REPOS, Project, git_repo
from guard_variants import GIT_GUARD_ROWS

TRUNK_REPO = {"name": "svc-trunk", "alias": "trunk", "path": "svc-trunk", "description": "Trunk", "stack": ["python"],
              "profiles": ["python-uv"], "test_command": "uv run pytest", "workflow": "trunk"}


def guard_project(root):
    project = Project(root)
    for name in ("svc-api", "svc-web", "svc-trunk"):
        git_repo(root / name, {"a.txt": "x\n"})
    project.config(modules=["core", "git-guard"], repos=TWO_REPOS + [TRUNK_REPO])
    project.angon("render")
    subprocess.run(["git", "-C", str(root / "svc-api"), "checkout", "-qb", "feature/x"], check=True)
    return project


@pytest.fixture(scope="module")
def guard_proj(tmp_path_factory):
    """Rendered once per module: the guard only reads repo state, so rows must not change it."""
    return guard_project(tmp_path_factory.mktemp("guard"))


def params(rows):
    return [pytest.param(row, id=row.id,
                         marks=[pytest.mark.xfail(strict=True, reason=f"L1 fix in task #{row.fixed_by}")]
                         if row.fixed_by else [])
            for row in rows]


def run_git_guard(proj, cwd, command):
    return proj.hook("git_guard.py", {"tool_name": "Bash", "cwd": str(proj.root / cwd),
                                      "tool_input": {"command": command}})


@pytest.mark.parametrize("row", params(GIT_GUARD_ROWS))
def test_git_guard_variant(guard_proj, row):
    l1_blocks = row.expect == "block" and "L1" in row.layers.split()
    proc = run_git_guard(guard_proj, row.cwd, row.command)
    assert proc.returncode == (2 if l1_blocks else 0), proc.stderr
    if l1_blocks:
        assert "git-guard: blocked" in proc.stderr


@pytest.mark.parametrize("config,blocked", [
    ({"push.default": "matching"}, True),
    ({"push.default": "upstream", "branch.feature/x.merge": "refs/heads/main"}, True),
    ({"push.default": "upstream", "branch.feature/x.merge": "refs/heads/feature/x"}, False),
    ({"remote.origin.push": "refs/heads/*:refs/heads/*"}, True),
    ({"push.default": "nothing"}, False),
])
def test_git_guard_push_follows_repo_push_config(tmp_path, config, blocked):
    proj = guard_project(tmp_path)
    for key, value in config.items():
        subprocess.run(["git", "-C", str(proj.root / "svc-api"), "config", key, value], check=True)
    proc = run_git_guard(proj, "svc-api", "git push origin")
    assert proc.returncode == (2 if blocked else 0), proc.stderr
