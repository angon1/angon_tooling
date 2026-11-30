"""Layer L2 (ADR 0001 / 0003): the git pre-push hook render installs, run against real repos and a bare local remote."""
import json
import os
import stat
import sys

import pytest

from conftest import TWO_REPOS, Project, git_repo, run
from guard_variants import DEV_REPO, GIT_GUARD_ROWS

TRUNK_REPO = {"name": "svc-trunk", "alias": "trunk", "path": "svc-trunk", "description": "Trunk", "tech": ["python"],
              "stacks": ["python-uv"], "test_command": "uv run pytest", "workflow": "trunk"}
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
HOOK = ".git/hooks/pre-push"
ORIG = ".git/hooks/pre-push.angon-orig"
BLOCKED = "angon pre-push: blocked"
GIT_HOOKS = ("pre-push", "commit-msg")


def git(cwd, *args, check=True):
    return run(["git", *args], cwd=cwd, env=GIT_ENV, check=check)


def commit(repo, name):
    (repo / name).write_text(name + "\n")
    git(repo, "add", name)
    git(repo, "commit", "-qm", f"[1] {name}")  # the commit-msg hook checks the default format


def l2_project(root, render=True, dev=False):
    """remote.git (bare, main pushed before any hook); svc-web on main one commit ahead of the remote (so every
    base push is a fast-forward that only the hook can stop), with a branch `feature` there; svc-api cloned, on
    feature/x with a commit; svc-trunk cloned, workflow trunk. With `dev`, also svc-dev (DEV_REPO, base develop)
    cloned, on develop pushed to the remote and one commit ahead of it. Returns (project, render process or None)."""
    project = Project(root)
    remote = root / "remote.git"
    run(["git", "init", "-q", "--bare", "-b", "main", str(remote)])
    web = git_repo(root / "svc-web", {"a.txt": "x\n"})
    git(web, "remote", "add", "origin", str(remote))
    git(web, "push", "-q", "-u", "origin", "main")
    commit(web, "b.txt")
    git(web, "branch", "feature")  # the rows' `feature:main` (svc-api cannot have it next to feature/x)
    for name in ("svc-api", "svc-trunk"):
        git(root, "clone", "-q", str(remote), name)
    git(root / "svc-api", "checkout", "-qb", "feature/x")
    commit(root / "svc-api", "c.txt")
    if dev:
        dev_dir = root / "svc-dev"
        git(root, "clone", "-q", str(remote), "svc-dev")
        git(dev_dir, "checkout", "-qb", "develop")
        commit(dev_dir, "d.txt")
        git(dev_dir, "push", "-q", "-u", "origin", "develop")
        commit(dev_dir, "e.txt")
    project.config(components=["core", "git-guard"], repos=TWO_REPOS + [TRUNK_REPO] + ([DEV_REPO] if dev else []))
    return project, (project.angon("render") if render else None)


def remote_main(project, branch="main"):
    return git(project.root / "remote.git", "rev-parse", f"refs/heads/{branch}").stdout.strip()


def manifest(project):
    return json.loads(project.read(".claude/angon/manifest.json"))


def foreign_hook(project, repo, log, fail_flag, name="pre-push"):
    """A project's own git hook: logs its args and stdin, fails while fail_flag exists."""
    hooks = project.root / repo / ".git/hooks"
    hooks.mkdir(exist_ok=True)
    path = hooks / name
    path.write_text(f'#!/bin/sh\necho "args: $*" >> {log}\ncat >> {log}\n[ ! -e {fail_flag} ]\n')
    path.chmod(0o755)
    return path.read_text()


@pytest.fixture
def l2(tmp_path):
    return l2_project(tmp_path)[0]


def test_render_installs_pre_push_in_branch_repos_only(tmp_path):
    project, proc = l2_project(tmp_path)
    for repo in ("svc-api", "svc-web"):
        hook = project.root / repo / HOOK
        text = hook.read_text()
        assert "# angon-pre-push:" in text and "base=refs/heads/main" in text and "@BASE_REF@" not in text
        assert hook.stat().st_mode & stat.S_IXUSR
        for name in GIT_HOOKS:
            assert f"  + {repo}/.git/hooks/{name} (git {name} hook)" in proc.stdout
    for name in GIT_HOOKS:
        assert not project.exists(f"svc-trunk/.git/hooks/{name}")
    assert manifest(project)["git_hooks"] == ["svc-api", "svc-web"]
    assert "warning" not in proc.stdout


def test_pre_push_uses_configured_base_branch(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    cfg = json.loads(project.read(".claude/angon.config.json"))
    project.config(**{k: v for k, v in cfg.items() if k != "conventions"}, conventions={"base_branch": "develop"})
    project.angon("render")
    assert "base=refs/heads/develop" in project.read(f"svc-api/{HOOK}")


def test_pre_push_uses_the_repos_own_base_branch(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    cfg = json.loads(project.read(".claude/angon.config.json"))
    cfg["repos"][0]["base_branch"] = "develop"
    project.config(**cfg)
    project.angon("render")
    assert "base=refs/heads/develop" in project.read(f"svc-api/{HOOK}")
    assert "base=refs/heads/main" in project.read(f"svc-web/{HOOK}")


@pytest.mark.parametrize("repo,command", [
    ("svc-api", ["git", "push", "origin", "feature/x:main"]),
    ("svc-api", ["bash", "-c", "git push origin feature/x:main"]),
    ("svc-api", [sys.executable, "-c", "import subprocess, sys; "
                 "sys.exit(subprocess.run(['git', 'push', 'origin', 'feature/x:main']).returncode)"]),
    ("svc-api", ["git", "-c", "alias.p=push", "p", "origin", "feature/x:main"]),
    ("svc-api", ["git", "-c", "alias.p=!git push", "p", "origin", "feature/x:main"]),
    ("svc-api", ["git", "push", "origin", "--delete", "main"]),
    ("svc-web", ["git", "push"]),
    ("svc-web", ["git", "push", "--mirror", "origin"]),
], ids=["plain", "bash-c", "python-subprocess", "git-alias", "shell-alias", "delete", "push-on-main", "mirror"])
def test_pre_push_blocks_base_push_any_caller(l2, repo, command):
    before = remote_main(l2)
    proc = run(command, cwd=l2.root / repo, env=GIT_ENV, check=False)
    assert proc.returncode != 0
    assert BLOCKED in proc.stderr and "refs/heads/main" in proc.stderr
    assert remote_main(l2) == before


def test_hook_switched_off_moves_base(l2):
    """The fixture is meaningful (the hook is what stops the pushes above), and the L2 limit of ADR 0003 holds:
    a push with hooks switched off is not seen by L2 (L1 blocks the literal form)."""
    before = remote_main(l2)
    git(l2.root / "svc-api", "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "feature/x:main")
    assert remote_main(l2) != before


def test_pre_push_lets_task_branch_through(l2):
    git(l2.root / "svc-api", "push", "-q", "-u", "origin", "feature/x")
    git(l2.root / "remote.git", "rev-parse", "--verify", "refs/heads/feature/x")


L2_ROWS = [row for row in GIT_GUARD_ROWS if row.expect == "block" and "L2" in row.layers.split()]


@pytest.fixture(scope="module")
def l2_shared(tmp_path_factory):
    """Rendered once; each row restores the remote base and the checked-out branches."""
    return l2_project(tmp_path_factory.mktemp("l2"), dev=True)[0]


@pytest.mark.parametrize("row", [pytest.param(row, id=row.id) for row in L2_ROWS])
def test_l2_rows_of_variant_table(l2_shared, row):
    """Every variant-table row that names L2 leaves the remote base unchanged when run for real (no L1 involved);
    the base of the svc-dev rows is develop."""
    base = "develop" if "svc-dev" in row.cwd + row.command else "main"
    before = remote_main(l2_shared, base)
    env = {**GIT_ENV, "B": "", "R": "", "SUDO": ""}
    try:
        run(["bash", "-c", row.command + "\nwait"], cwd=l2_shared.root / row.cwd, env=env, check=False)
        assert remote_main(l2_shared, base) == before
    finally:
        git(l2_shared.root / "remote.git", "update-ref", f"refs/heads/{base}", before)
        git(l2_shared.root / "svc-api", "checkout", "-q", "feature/x")
        git(l2_shared.root / "svc-web", "checkout", "-q", "main")
        git(l2_shared.root / "svc-dev", "checkout", "-q", "develop")


def test_trunk_rows_say_l1_only():
    """Trunk repos get no hook, so trunk rows cannot name L2."""
    assert all("L2" not in row.layers.split() for row in GIT_GUARD_ROWS if row.cwd == "svc-trunk")


def test_existing_hook_is_chained_and_still_runs(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    log, fail = tmp_path / "hook.log", tmp_path / "fail"
    original = foreign_hook(project, "svc-api", log, fail)
    out = project.angon("render").stdout
    assert f"  + svc-api/{HOOK} (git pre-push hook; chained: pre-push.angon-orig)" in out
    assert project.read(f"svc-api/{ORIG}") == original
    assert os.access(project.root / "svc-api" / ORIG, os.X_OK)
    api = project.root / "svc-api"

    git(api, "push", "-q", "origin", "feature/x")
    logged = log.read_text()
    assert f"args: origin {project.root / 'remote.git'}" in logged
    assert "refs/heads/feature/x" in logged  # the original got the same stdin

    before = remote_main(project)
    proc = git(api, "push", "origin", "feature/x:main", check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr and remote_main(project) == before
    assert log.read_text() == logged  # the angon check runs first

    commit(api, "d.txt")
    fail.write_text("")
    proc = git(api, "push", "origin", "feature/x", check=False)
    assert proc.returncode != 0 and BLOCKED not in proc.stderr  # a failing original fails the push


@pytest.mark.parametrize("name", GIT_HOOKS)
def test_render_twice_does_not_chain_itself(tmp_path, name):
    project, _ = l2_project(tmp_path, render=False)
    original = foreign_hook(project, "svc-api", tmp_path / "log", tmp_path / "fail", name)
    hook, orig = f"svc-api/.git/hooks/{name}", f"svc-api/.git/hooks/{name}.angon-orig"
    assert f"  + {hook} (git {name} hook; chained: {name}.angon-orig)" in project.angon("render").stdout
    ours = project.read(hook)
    out = project.angon("render").stdout
    assert not any(n in out for n in GIT_HOOKS)
    assert project.read(hook) == ours and project.read(orig) == original


def test_render_updates_an_outdated_hook(l2):
    hook = l2.root / "svc-api" / HOOK
    hook.write_text(hook.read_text().replace("refs/heads/main", "refs/heads/old"))
    out = l2.angon("render").stdout
    assert f"  + svc-api/{HOOK} (git pre-push hook)" in out
    assert "base=refs/heads/main" in hook.read_text() and not l2.exists(f"svc-api/{ORIG}")


@pytest.mark.parametrize("name", GIT_HOOKS)
def test_leftover_orig_next_to_foreign_hook_is_not_touched(tmp_path, name):
    project, _ = l2_project(tmp_path, render=False)
    original = foreign_hook(project, "svc-api", tmp_path / "log", tmp_path / "fail", name)
    hook, orig = f".git/hooks/{name}", f".git/hooks/{name}.angon-orig"
    (project.root / "svc-api" / orig).write_text("#!/bin/sh\nexit 0\n")
    out = project.angon("render").stdout
    assert f"warning: svc-api: {orig} already exists next to a foreign {name} hook" in out
    assert project.read(f"svc-api/{hook}") == original
    assert project.read(f"svc-api/{orig}") == "#!/bin/sh\nexit 0\n"
    other = next(n for n in GIT_HOOKS if n != name)
    assert "# angon-" in project.read(f"svc-api/.git/hooks/{other}")  # the other hook is still installed
    assert manifest(project)["git_hooks"] == ["svc-api", "svc-web"]


def test_hook_installed_before_hooks_path_is_still_removed_later(l2):
    git(l2.root / "svc-api", "config", "core.hooksPath", ".husky")
    l2.angon("render")
    assert "svc-api" in manifest(l2)["git_hooks"]
    cfg = json.loads(l2.read(".claude/angon.config.json"))
    l2.config(**{**cfg, "repos": [TWO_REPOS[1], TRUNK_REPO]})
    out = l2.angon("render").stdout
    for name in GIT_HOOKS:
        assert f"  - svc-api/.git/hooks/{name} (git {name} hook)" in out
        assert not l2.exists(f"svc-api/.git/hooks/{name}")


def test_hooks_path_set_skips_with_warning(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    git(project.root / "svc-api", "config", "core.hooksPath", ".husky")
    out = project.angon("render").stdout
    assert ("warning: svc-api: core.hooksPath is set (.husky), so the angon git hooks (pre-push, commit-msg) are not "
            "installed") in out
    for name in GIT_HOOKS:
        assert not project.exists(f"svc-api/.git/hooks/{name}") and not project.exists(f"svc-api/.husky/{name}")
        assert project.exists(f"svc-web/.git/hooks/{name}")
    assert manifest(project)["git_hooks"] == ["svc-web"]


@pytest.mark.parametrize("name", GIT_HOOKS)
@pytest.mark.parametrize("change", ["trunk", "removed", "module-off"])
def test_uninstall_restores_original(tmp_path, change, name):
    project, _ = l2_project(tmp_path, render=False)
    original = foreign_hook(project, "svc-api", tmp_path / "log", tmp_path / "fail", name)
    HOOK, ORIG = f".git/hooks/{name}", f".git/hooks/{name}.angon-orig"
    project.angon("render")
    cfg = json.loads(project.read(".claude/angon.config.json"))
    if change == "trunk":
        cfg["repos"] = [{**TWO_REPOS[0], "workflow": "trunk"}, TWO_REPOS[1], TRUNK_REPO]
    elif change == "removed":
        cfg["repos"] = [TWO_REPOS[1], TRUNK_REPO]
    else:
        cfg["components"] = ["core"]
    project.config(**cfg)
    out = project.angon("render").stdout
    assert f"  - svc-api/{HOOK} (git {name} hook; original restored)" in out
    assert project.read(f"svc-api/{HOOK}") == original and not project.exists(f"svc-api/{ORIG}")
    assert "svc-api" not in manifest(project)["git_hooks"]
    if change == "module-off":
        assert f"  - svc-web/{HOOK} (git {name} hook)" in out and not project.exists(f"svc-web/{HOOK}")
        assert manifest(project)["git_hooks"] == []


def test_uninstall_never_touches_a_foreign_hook(l2):
    hook = l2.root / "svc-web" / HOOK
    hook.write_text("#!/bin/sh\nexit 0\n")  # the user replaced ours
    cfg = json.loads(l2.read(".claude/angon.config.json"))
    l2.config(**{**cfg, "components": ["core"]})
    out = l2.angon("render").stdout
    assert "svc-web/.git/hooks/pre-push" not in out and hook.read_text() == "#!/bin/sh\nexit 0\n"


def test_dry_run_writes_no_hook(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    out = project.angon("render", "--dry-run").stdout
    for name in GIT_HOOKS:
        assert f"  + svc-api/.git/hooks/{name} (git {name} hook)" in out
        assert not project.exists(f"svc-api/.git/hooks/{name}") and not project.exists(f"svc-web/.git/hooks/{name}")


def test_missing_repo_dirs_are_quiet(project):
    project.config(components=["core", "git-guard"], repos=TWO_REPOS)
    out = project.angon("render").stdout
    assert "warning" not in out and not any(n in out for n in GIT_HOOKS)
    assert manifest(project)["git_hooks"] == []


def test_monorepo_parts_get_the_hooks_once_in_their_git_root(tmp_path):
    project = Project(tmp_path)
    git_repo(tmp_path / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    project.config(components=["core", "git-guard"], repos=[{"name": n, "path": f"mono/{n}"} for n in ("web", "api")])
    project.angon("render")
    assert manifest(project)["git_hooks"] == ["mono"]
    assert "# angon-pre-push:" in project.read(f"mono/{HOOK}")


def test_monorepo_root_hook_uses_the_parts_base_branch(tmp_path):
    project = Project(tmp_path)
    git_repo(tmp_path / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    project.config(components=["core", "git-guard"],
                   repos=[{"name": n, "path": f"mono/{n}", "base_branch": "develop"} for n in ("web", "api")])
    project.angon("render")
    assert "base=refs/heads/develop" in project.read(f"mono/{HOOK}")
