import subprocess

import pytest

from conftest import TWO_REPOS, Project, git_repo
from guard_variants import DEV_REPO, GIT_GUARD_ROWS, check_row

TRUNK_REPO = {"name": "svc-trunk", "alias": "trunk", "path": "svc-trunk", "description": "Trunk", "tech": ["python"],
              "stacks": ["python-uv"], "test_command": "uv run pytest", "workflow": "trunk"}


def guard_project(root):
    project = Project(root)
    for name in ("svc-api", "svc-web", "svc-trunk", "svc-dev"):
        git_repo(root / name, {"a.txt": "x\n"})
    project.config(components=["core", "git-guard"], repos=TWO_REPOS + [TRUNK_REPO, DEV_REPO])
    project.angon("render")
    subprocess.run(["git", "-C", str(root / "svc-api"), "checkout", "-qb", "feature/x"], check=True)
    subprocess.run(["git", "-C", str(root / "svc-dev"), "checkout", "-qb", "develop"], check=True)
    for name in ("svc-api", "svc-web", "svc-trunk", "svc-dev"):
        subprocess.run(["git", "-C", str(root / name), "remote", "add", "origin", "../remote.git"], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root / "svc-empty")], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root / "hub")], check=True)
    (root / "hub/tasks/0001_x").mkdir(parents=True)
    git_repo(root / "hub/tasks/0001_x/tmp/probe", {"a.txt": "x\n"})
    (root / "hub/tasks/0001_x/tmp/plain").mkdir()
    (root / "hub/tasks/0001_x/tmp/out").symlink_to("..")
    (root / "tasks").rmdir()  # render made it a plain dir: a hub layout links it into the hub repo instead
    (root / "tasks").symlink_to("hub/tasks")
    (root / "svc-web/tasks").mkdir()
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
    event = {"tool_name": "Bash", "cwd": str(guard_proj.root / row.cwd), "tool_input": {"command": row.command}}
    check_row(guard_proj, "git_guard.py", event, "block" if l1_blocks else "allow", "git-guard: blocked")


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


def test_git_guard_finds_the_repo_base_from_a_worktree_slot(tmp_path):
    """A task worktree (ADR 0029) has its own top level: its base is the main checkout's (repos[].base_branch)."""
    proj = guard_project(tmp_path)
    subprocess.run(["git", "-C", str(proj.root / "svc-dev"), "worktree", "add", "-qb", "feature/0001-x",
                    str(proj.root / "worktrees/svc-dev-1")], check=True)
    assert run_git_guard(proj, "worktrees/svc-dev-1", "git push origin HEAD:develop").returncode == 2
    assert run_git_guard(proj, "worktrees/svc-dev-1", "git push origin HEAD:main").returncode == 0


def test_git_guard_uses_the_base_of_monorepo_parts(tmp_path):
    project = Project(tmp_path)
    git_repo(tmp_path / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    subprocess.run(["git", "-C", str(tmp_path / "mono"), "checkout", "-qb", "develop"], check=True)
    project.config(components=["core", "git-guard"],
                   repos=[{"name": n, "path": f"mono/{n}", "base_branch": "develop"} for n in ("web", "api")])
    project.angon("render")
    assert run_git_guard(project, "mono/web", "git commit -m x").returncode == 2
    assert run_git_guard(project, "mono/web", "git switch main && git commit -m x").returncode == 0


@pytest.mark.parametrize("workflows,trunk", [(("trunk", "trunk"), True), (("trunk", "branches"), False)])
def test_git_guard_finds_trunk_monorepo_parts(tmp_path, workflows, trunk):
    """is_trunk_repo uses the lookup of repo_base: a part is inside the git root; a root with a non-trunk part is guarded."""
    project = Project(tmp_path)
    git_repo(tmp_path / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    project.config(components=["core", "git-guard"],
                   repos=[{"name": n, "path": f"mono/{n}", "workflow": w} for n, w in zip(("web", "api"), workflows)])
    project.angon("render")
    assert run_git_guard(project, "mono/web", "git commit -m x").returncode == (0 if trunk else 2)
    assert run_git_guard(project, "mono/web", "git push --force origin main").returncode == 2


def test_git_guard_outer_repo_does_not_inherit_a_nested_trunk_repo(tmp_path):
    """Opus review R6 (task #0253): an unconfigured git repo holding a configured trunk repo is not trunk itself."""
    project = Project(tmp_path)
    git_repo(tmp_path / "outer", {"a.txt": "a\n"})
    git_repo(tmp_path / "outer/svc", {"b.txt": "b\n"})
    project.config(components=["core", "git-guard"], repos=[{"name": "svc", "path": "outer/svc", "workflow": "trunk"}])
    project.angon("render")
    assert run_git_guard(project, "outer", "git commit -m x").returncode == 2
    assert run_git_guard(project, "outer", "git push --force origin main").returncode == 2
    assert run_git_guard(project, "outer/svc", "git commit -m x").returncode == 0


@pytest.mark.parametrize("cwd,command,expected", [
    ("svc-web", "git reset --soft HEAD~1",
     ["Do not run it", "`! git reset --soft HEAD~1`", "`! git reset --hard origin/main`", "`! git switch -c <branch>`"]),
    ("svc-web", "git commit -m x", ["task branch", "`git switch -c <branch>`"]),
    ("svc-dev", "git push origin develop", ["base branch `develop`"]),
    (".", "gh api -X PUT repos/o/r/pulls/12/merge", ["merging PRs is a human action"]),
    ("svc-api", 'git push --no-verify origin "$B"', ["--no-verify", "pre-push"]),
    ("svc-api", "git send-pack ../remote.git feature/x", ["`git push`"]),
    ("tasks/0001_x", "git add -A", ["tasks/ or notes/", "`git -C <repo> ...`"]),
])
def test_git_guard_block_message_tells_what_to_do(guard_proj, cwd, command, expected):
    proc = run_git_guard(guard_proj, cwd, command)
    assert proc.returncode == 2
    for text in expected:
        assert text in proc.stderr


@pytest.mark.parametrize("cfg,repo", [
    ({}, None), ({"conventions": {"base_branch": "trunk"}}, None),
    ({"conventions": {"base_branch": "trunk"}, "repos": [{"name": "a", "base_branch": "develop"}]}, "a"),
    ({"conventions": {"base_branch": "trunk"}, "repos": [{"name": "a"}]}, "a"),
    ({"repos": [{"name": "a", "base_branch": None}]}, "a"),
])
def test_git_guard_base_branch_copy_matches_the_helper(cfg, repo):
    """The guard keeps its own copy of tasks.store.base_branch (a guard imports only its own module)."""
    from angon.tasks.store import base_branch
    from angon.guards import git
    assert git.base_branch(cfg, repo) == base_branch(cfg, repo)


def test_git_guard_blocks_git_in_the_team_repo(tmp_path):
    """ADR 0031 (task #0258): only tasks.py runs git in the team repo; a sandbox under a task's tmp/ still passes."""
    project = Project(tmp_path)
    remote = tmp_path / "remotes/team.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    project.config(components=["core", "tasks", "git-guard"], team={"backend": "git", "remote": str(remote)})
    project.angon("render")
    (tmp_path / "tasks/0001_x").mkdir()
    git_repo(tmp_path / "tasks/0001_x/tmp/probe", {"a.txt": "x\n"})
    for cwd, command in ((".", "git -C team status"), (".", "cd team && git log"), ("team", "git add -A"),
                         (".", "git -C team/tasks/0001_x add -A"), ("tasks/0001_x", "git commit -m x")):
        proc = run_git_guard(project, cwd, command)
        assert proc.returncode == 2 and "the team repo team/" in proc.stderr, (cwd, command, proc.stderr)
    assert run_git_guard(project, ".", "git -C team/tasks/0001_x/tmp/probe commit -m x").returncode == 0


def test_git_guard_allows_a_dir_named_team_without_a_team_key(tmp_path):
    project = Project(tmp_path)
    git_repo(tmp_path / "team", {"a.txt": "x\n"})
    project.config(components=["core", "git-guard"])
    project.angon("render")
    assert run_git_guard(project, ".", "git -C team status").returncode == 0
