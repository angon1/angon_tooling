"""conventions.git (ADR 0023): the project's default git level, filled into repos without `git` at load; the
writers of the config (apply-config, export-setup) keep the file as written."""
import json
import sys

import pytest

from angon.config.load import git_level, load_config
from conftest import TOOLING, TWO_REPOS, git_repo, run


def test_conventions_git_is_the_default_of_repos_without_git(project):
    repos = [dict(r) for r in TWO_REPOS]
    repos[0]["git"] = "ask"
    project.config(conventions={"git": "push"}, repos=repos)
    cfg = load_config(project.root)
    assert [git_level(r) for r in cfg["repos"]] == ["ask", "push"]


def test_render_shows_the_project_default_level(project):
    project.config(components=["core", "tasks", "specialists", "permissions"], conventions={"git": "push"},
                   repos=[dict(r) for r in TWO_REPOS])
    project.angon("render")
    assert "| `npm test` | — | task branches from `main` | push |" in project.read("CLAUDE.md")


def test_an_unknown_conventions_git_stops(project):
    project.config(conventions={"git": "merge"}, repos=[dict(r) for r in TWO_REPOS])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "conventions.git must be one of ask, commit, push" in out.stderr


def test_apply_config_installs_the_draft_as_written(project):
    (project.root / "notes").mkdir()
    draft = project.root / "notes/angon.config.draft.json"
    cfg = {"schema_version": 3, "project_name": "demo", "packages": [], "components": ["core"],
           "conventions": {"git": "push"}, "repos": [dict(r) for r in TWO_REPOS]}
    draft.write_text(json.dumps(cfg))
    project.angon("apply-config", str(draft))
    installed = json.loads(project.read(".claude/angon.config.json"))
    assert installed == cfg and not any("git" in r for r in installed["repos"])


def test_export_setup_embeds_the_config_as_written(project, tmp_path):
    remote = git_repo(tmp_path / "remote_api", {"README.md": "x"})
    run(["git", "clone", "-q", str(remote), str(project.root / "svc-api")])
    project.config(components=["core"], conventions={"git": "push"}, repos=[{"name": "svc-api", "path": "svc-api"}])
    project.angon("render")
    project.angon("export-setup", "--tooling-url", "https://example.invalid/t.git")
    script = project.read("setup_demo.sh")
    assert '"git": "push"' in script and script.count('"git"') == 1


def test_a_partial_draft_loads_only_when_partial(project):
    (project.root / "notes").mkdir()
    draft = project.root / "notes/angon.config.draft.json"
    draft.write_text(json.dumps({"schema_version": 3, "project_name": "demo", "language": "English",
                                 "components": [], "repos": []}))
    assert load_config(project.root, draft, partial=True)["packages"] == []
    out = run([sys.executable, "-c", f"from angon.config.load import load_config; from pathlib import Path; "
                                     f"load_config(Path({str(project.root)!r}), Path({str(draft)!r}))"],
              cwd=TOOLING, check=False)
    assert out.returncode == 1 and "config is missing 'packages'" in out.stderr


def mono_repos(*paths):
    return [{"name": p.replace("/", "-"), "path": p} for p in paths]


def test_parts_of_one_git_repo_share_a_derived_git_root(project):
    git_repo(project.root / "mono")
    (project.root / "mono/web").mkdir()
    (project.root / "mono/api/src").mkdir(parents=True)
    git_repo(project.root / "solo")
    project.config(repos=mono_repos("mono/web", "mono/api/src", "solo", "not-cloned"))
    roots = {r["path"]: r["git_root"] for r in load_config(project.root)["repos"]}
    assert roots == {"mono/web": "mono", "mono/api/src": "mono", "solo": "solo", "not-cloned": "not-cloned"}
    assert "git_root" not in project.read(".claude/angon.config.json")  # in memory only


def test_sibling_parts_with_a_common_name_prefix_do_not_overlap(project):
    project.config(repos=mono_repos("mono/web", "mono/webapp"))
    assert len(load_config(project.root)["repos"]) == 2


def test_overlapping_repo_paths_stop(project):
    for paths in (("mono", "mono/web"), ("mono/web/", "mono/web")):
        project.config(repos=mono_repos(*paths))
        out = project.angon("render", check=False)
        assert out.returncode == 1 and "overlap" in out.stderr and paths[1] in out.stderr


def test_parts_of_one_git_root_with_different_base_branches_stop(project):
    git_repo(project.root / "mono")
    (project.root / "mono/web").mkdir()
    (project.root / "mono/api").mkdir()
    repos = mono_repos("mono/web", "mono/api")
    repos[1]["base_branch"] = "develop"
    project.config(repos=repos)
    out = project.angon("render", check=False)
    assert out.returncode == 1
    assert "mono-web (main), mono-api (develop)" in out.stderr and "git root 'mono'" in out.stderr
    repos[0]["base_branch"] = "develop"
    project.config(conventions={"base_branch": "main"}, repos=repos)
    assert [r["git_root"] for r in load_config(project.root)["repos"]] == ["mono", "mono"]


@pytest.mark.parametrize("value", ["", 3, ["develop"], True])
def test_base_branch_must_be_a_branch_name(project, value):
    project.config(repos=[{"name": "api", "path": "api", "base_branch": value}])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "repo 'api': base_branch must be a non-empty branch name" in out.stderr


def test_base_branch_loads(project):
    git_repo(project.root / "api")
    project.config(repos=[{"name": "api", "path": "api", "base_branch": "develop"}, {"name": "web", "path": "web"}])
    assert [r.get("base_branch") for r in load_config(project.root)["repos"]] == ["develop", None]


@pytest.mark.parametrize("value", [1, 0, -2, "2", 2.0, True])
def test_worktrees_must_be_an_int_of_at_least_2(project, value):
    project.config(repos=[{"name": "api", "path": "api", "worktrees": value}])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "repo 'api': worktrees must be an integer >= 2" in out.stderr


def test_worktrees_of_2_or_more_load(project):
    git_repo(project.root / "api")
    project.config(repos=[{"name": "api", "path": "api", "worktrees": 2}, {"name": "web", "path": "web", "worktrees": 3}])
    assert [r["worktrees"] for r in load_config(project.root)["repos"]] == [2, 3]


def test_worktrees_on_a_trunk_repo_stop(project):
    project.config(repos=[{"name": "docs", "path": "docs", "workflow": "trunk", "worktrees": 2}])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "repo 'docs': a trunk repo" in out.stderr and "cannot have worktrees" in out.stderr


def test_parts_of_one_git_root_with_different_worktrees_stop(project):
    git_repo(project.root / "mono")
    (project.root / "mono/web").mkdir()
    (project.root / "mono/api").mkdir()
    repos = mono_repos("mono/web", "mono/api")
    for api, shown in ((3, "mono-web (2), mono-api (3)"), (None, "mono-web (2), mono-api (none)")):
        repos[0]["worktrees"] = 2
        repos[1].pop("worktrees", None)
        if api:
            repos[1]["worktrees"] = api
        project.config(repos=repos)
        out = project.angon("render", check=False)
        assert out.returncode == 1 and "git root 'mono'" in out.stderr and shown in out.stderr
    repos[1]["worktrees"] = 2
    project.config(repos=repos)
    assert [r["worktrees"] for r in load_config(project.root)["repos"]] == [2, 2]


def test_worktree_roots_with_the_same_dir_name_stop(project):
    """Slots are worktrees/<root dir name>-<k> (ADR 0029): two roots named `mono` would share slot names."""
    repos = [{"name": "a", "path": "a/mono", "worktrees": 2}, {"name": "b", "path": "b/mono", "worktrees": 2}]
    project.config(repos=repos)
    out = project.angon("render", check=False)
    assert out.returncode == 1
    assert "git roots 'a/mono' and 'b/mono' both have worktrees and the dir name 'mono'" in out.stderr
    repos[1].pop("worktrees")
    project.config(repos=repos)
    assert len(load_config(project.root)["repos"]) == 2


@pytest.mark.parametrize("value", ["", 3, ["main"], True])
def test_conventions_base_branch_must_be_a_branch_name(project, value):
    project.config(conventions={"base_branch": value}, repos=[dict(r) for r in TWO_REPOS])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "conventions.base_branch must be a non-empty branch name" in out.stderr


@pytest.mark.parametrize("conventions", [{"base_branch": "develop"}, {}])
def test_conventions_base_branch_loads(project, conventions):
    project.config(conventions=conventions, repos=[dict(r) for r in TWO_REPOS])
    assert load_config(project.root)["repos"][0]["name"] == TWO_REPOS[0]["name"]


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_conventions_stacked_tasks_must_be_a_bool(project, value):
    project.config(conventions={"stacked_tasks": value}, repos=[dict(r) for r in TWO_REPOS])
    out = project.angon("render", check=False)
    assert out.returncode == 1 and "conventions.stacked_tasks must be true or false" in out.stderr


@pytest.mark.parametrize("value", [True, False])
def test_conventions_stacked_tasks_loads(project, value):
    project.config(conventions={"stacked_tasks": value}, repos=[dict(r) for r in TWO_REPOS])
    assert load_config(project.root)["conventions"]["stacked_tasks"] is value


def test_repos_table_shows_each_repo_base_branch(project):
    repos = [dict(r) for r in TWO_REPOS]
    repos[0]["base_branch"] = "develop"
    repos[1]["workflow"] = "trunk"
    project.config(components=["core"], conventions={"base_branch": "trunk-main"}, repos=repos)
    project.angon("render")
    text = project.read("CLAUDE.md")
    assert "| task branches from `develop` |" in text and "| trunk on `trunk-main` (no task branch) |" in text
    assert "Base branch: each repo's own (Repos table, column `branches`; default `trunk-main`)" in text
