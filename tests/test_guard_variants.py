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
    for name in ("svc-api", "svc-web", "svc-trunk"):
        subprocess.run(["git", "-C", str(root / name), "remote", "add", "origin", "../remote.git"], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root / "svc-empty")], check=True)
    (root / "q.graphql").write_text('mutation { mergePullRequest(input:{pullRequestId:"x"}) { clientMutationId } }\n')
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


@pytest.mark.parametrize("cwd,command,expected", [
    ("svc-web", "git reset --soft HEAD~1",
     ["Do not run it", "`! git reset --soft HEAD~1`", "`! git reset --hard origin/main`", "`! git switch -c <branch>`"]),
    ("svc-web", "git commit -m x", ["task branch", "`git switch -c <branch>`"]),
    ("svc-api", 'git switch "$B" && git merge feature', ["cannot tell which branch or repo", "Spell it out"]),
    ("svc-web", "git switch -c feature/new; git commit -m x", ["may have failed", "`&&`"]),
    ("svc-web", "git ${X:-merge} feature", ["cannot tell which git command"]),
    (".", "gh api -X PUT repos/o/r/pulls/12/merge", ["merging PRs is a human action"]),
    ("svc-api", "git push --no-verify origin feature/x", ["--no-verify", "pre-push"]),
    ("svc-api", "git send-pack ../remote.git feature/x", ["`git push`"]),
    ("svc-web", 'bash -c "$CMD"', ["cannot tell which command"]),
    (".", "eval " * 7 + "gh pr view 1", ["nested"]),
    (".", "gh api repos/o/r/contents/a.txt -X PUT -f content=eA==", ["base branch `main` on the server"]),
    (".", "gh api repos/o/r/branches/main/protection -X DELETE", ["protection", "`main`"]),
    ("svc-api", "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"", ["pre-push"]),
])
def test_git_guard_block_message_tells_what_to_do(guard_proj, cwd, command, expected):
    proc = run_git_guard(guard_proj, cwd, command)
    assert proc.returncode == 2
    for text in expected:
        assert text in proc.stderr


@pytest.mark.parametrize("config,command,blocked", [
    ("aliases:\n    mm: pr merge\n    co: pr checkout\n", "gh mm 12", True),
    ("aliases:\n    mm: pr merge\n    co: pr checkout\n", "gh co 12", False),
    ("aliases:\n    mm: '!gh pr merge \"$1\"'\n", "gh mm 12", True),
    (None, "gh mm 12", False),
])
def test_git_guard_reads_gh_aliases(guard_proj, tmp_path, monkeypatch, config, command, blocked):
    if config is not None:
        (tmp_path / "config.yml").write_text(config)
    monkeypatch.setenv("GH_CONFIG_DIR", str(tmp_path))
    proc = run_git_guard(guard_proj, ".", command)
    assert proc.returncode == (2 if blocked else 0), proc.stderr
