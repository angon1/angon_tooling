"""W8 stacked start point (ADR 0029 decision 11, task #0200): a task whose `done` dependency's branch is not merged
into the base starts from that branch, recorded in task.json `start_point`; merged or absent: the base. Real git.
Opt-in since task #0287: fixture `project` sets conventions.stacked_tasks; `asking` (default) reports the dependency
as `unmerged_dependency` and records only with `stack`."""
import json
import subprocess

import pytest

from angon import prs
from angon.tasks import cli, ops, store, worktree
from angon.tasks.store import TaskError
from conftest import git_repo, run


def make_project(tmp_path, **conventions):
    """Repo `web` with `worktrees: 2`, sequential repo `api`; both on main with one commit."""
    (tmp_path / ".claude/angon").mkdir(parents=True)
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({
        "repos": [{"name": "web", "path": "web", "worktrees": 2}, {"name": "api", "path": "api"}],
        "conventions": {"base_branch": "main", **conventions}}))
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n"})
    git_repo(tmp_path / "api", {"src/b.py": "b\n"})
    return tmp_path


@pytest.fixture
def project(tmp_path):
    """conventions.stacked_tasks: true, the automatic stacking of task #0200."""
    return make_project(tmp_path, stacked_tasks=True)


@pytest.fixture
def asking(tmp_path):
    """No conventions.stacked_tasks (default false): stacking is the user's choice per task (task #0287)."""
    return make_project(tmp_path)


class GhStub:
    """Stands in for prs.pr_view (task #0327): records the branches asked, answers `result` (gh missing by default)."""
    def __init__(self):
        self.calls, self.result = [], (None, "gh not available")

    def __call__(self, repo_dir, branch):
        self.calls.append(branch)
        return self.result


@pytest.fixture(autouse=True)
def gh(monkeypatch):
    """No test here calls a real gh."""
    stub = GhStub()
    monkeypatch.setattr(prs, "pr_view", stub)
    return stub


def git(path, *args):
    return run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", *args]).stdout.strip()


def new(project, slug, repos=("api",), status="in_progress", depends_on=None, **kw):
    return ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=list(repos), status=status,
                        depends_on=depends_on, **kw)


def done_dep(project, slug, repo="api", start="main", status="done", edit=None):
    """A dependency task with its branch (one commit on top of `start`: `edit(repo path)`, else a new file
    `<slug>.txt`), set to `status` (close is not under test)."""
    m = new(project, slug, repos=(repo,), status="planned")
    git(project / repo, "branch", m["branch"], start)
    git(project / repo, "checkout", "-q", m["branch"])
    if edit:
        edit(project / repo)
    else:
        (project / repo / f"{slug}.txt").write_text(slug)
    git(project / repo, "add", "-A")
    git(project / repo, "commit", "-qm", slug)
    git(project / repo, "checkout", "-q", "main")
    store.write_meta(store.find_task(project / "tasks", m["id"]), {**m, "status": status})
    return m


def start(project, task, **kw):
    return ops.update_task(project / "tasks", project, task, status="in_progress", **kw)


def meta(project, task):
    return store.read_meta(store.find_task(project / "tasks", task))


def test_child_of_an_unmerged_done_dependency_records_its_branch(project):
    dep = done_dep(project, "a")
    child = new(project, "b", status="planned", depends_on=[dep["id"]])
    out = start(project, child["id"])
    assert out["start_point"] == {"api": dep["branch"]}
    assert meta(project, child["id"])["start_point"] == {"api": dep["branch"]}


def test_a_merged_dependency_means_the_base(project):
    dep = done_dep(project, "a")
    git(project / "api", "merge", "-q", "--no-ff", "-m", "merge", dep["branch"])
    child = new(project, "b", status="planned", depends_on=[dep["id"]])
    assert "start_point" not in start(project, child["id"])
    assert worktree.start_point({"repos": [{"name": "api"}]}, meta(project, child["id"]), "api") == "main"


def test_merged_into_origin_base_counts_as_merged(project):
    dep = done_dep(project, "a")
    git(project / "api", "update-ref", "refs/remotes/origin/main", dep["branch"])
    child = new(project, "b", status="planned", depends_on=[dep["id"]])
    assert "start_point" not in start(project, child["id"])


def test_new_in_progress_task_records_the_start_point(project):
    dep = done_dep(project, "a")
    assert new(project, "b", depends_on=[dep["id"]])["start_point"] == {"api": dep["branch"]}


def test_a_branch_only_on_origin_is_used_as_origin_ref(project):
    dep = done_dep(project, "a")
    git(project / "api", "update-ref", f"refs/remotes/origin/{dep['branch']}", dep["branch"])
    git(project / "api", "branch", "-qD", dep["branch"])
    child = new(project, "b", depends_on=[dep["id"]])
    assert child["start_point"] == {"api": f"origin/{dep['branch']}"}


def test_a_deleted_dependency_branch_means_the_base(project):
    dep = done_dep(project, "a")
    git(project / "api", "branch", "-qD", dep["branch"])
    assert "start_point" not in new(project, "b", depends_on=[dep["id"]])


@pytest.mark.parametrize("status", ["in_progress", "abandoned"])
def test_an_unfinished_or_abandoned_dependency_is_ignored(project, status):
    dep = done_dep(project, "a", status=status)
    assert "start_point" not in new(project, "b", depends_on=[dep["id"]])


def test_a_dependency_in_another_repo_is_ignored(project):
    dep = done_dep(project, "a", repo="web")
    assert "start_point" not in new(project, "b", depends_on=[dep["id"]])


def test_chained_unmerged_dependencies_stack_on_the_newest(project):
    a = done_dep(project, "a")
    b = done_dep(project, "b", start=a["branch"])
    assert new(project, "c", depends_on=[a["id"], b["id"]])["start_point"] == {"api": b["branch"]}


def test_diverging_unmerged_dependencies_are_refused(project):
    a = done_dep(project, "a")
    b = done_dep(project, "b")
    child = new(project, "c", status="planned", depends_on=[a["id"], b["id"]])
    with pytest.raises(TaskError, match="one parent only") as e:
        start(project, child["id"])
    assert a["branch"] in str(e.value) and b["branch"] in str(e.value)
    assert meta(project, child["id"])["status"] == "planned"


def test_sequential_checkout_from_the_recorded_start_point_holds_the_dependency(project):
    dep = done_dep(project, "a")
    child = new(project, "b", depends_on=[dep["id"]])
    git(project / "api", "checkout", "-qb", child["branch"], child["start_point"]["api"])
    assert (project / "api/a.txt").exists()


def test_worktree_add_starts_from_the_recorded_start_point(project):
    dep = done_dep(project, "a", repo="web")
    child = new(project, "b", repos=("web",), depends_on=[dep["id"]])
    out = worktree.add(project / "tasks", project, child["id"])
    assert out["added"][0]["start"] == dep["branch"]
    assert git(project / "worktrees/web-1", "rev-parse", "HEAD") == git(project / "web", "rev-parse", dep["branch"])


def test_worktree_add_from_an_origin_start_point_sets_no_upstream(project):
    """Task #0237: with default branch.autoSetupMerge the child would track origin/<parent> (push, @{upstream})."""
    dep = done_dep(project, "a", repo="web")
    git(project / "web", "remote", "add", "origin", str(project / "web"))
    git(project / "web", "update-ref", f"refs/remotes/origin/{dep['branch']}", dep["branch"])
    git(project / "web", "branch", "-qD", dep["branch"])
    child = new(project, "b", repos=("web",), depends_on=[dep["id"]])
    assert worktree.add(project / "tasks", project, child["id"])["added"][0]["start"] == f"origin/{dep['branch']}"
    assert subprocess.run(["git", "-C", str(project / "web"), "config", "--get", f"branch.{child['branch']}.merge"],
                          capture_output=True).returncode == 1


def test_resuming_a_task_whose_branch_exists_keeps_its_start_point(project):
    dep = done_dep(project, "a")
    child = new(project, "b", depends_on=[dep["id"]])
    git(project / "api", "branch", child["branch"], dep["branch"])
    git(project / "api", "merge", "-q", "--no-ff", "-m", "merge", dep["branch"])
    ops.update_task(project / "tasks", project, child["id"], status="blocked")
    assert start(project, child["id"])["start_point"] == {"api": dep["branch"]}


def test_branch_dirs_give_the_start_point_of_each_dir(project):
    """`branch_dirs` {dir: start}: the stacked dependency branch, else the repo's own base (task #0236)."""
    cfg = json.loads((project / ".claude/angon.config.json").read_text())
    cfg["repos"][0]["base_branch"] = "develop"
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    dep = done_dep(project, "a")
    child = new(project, "b", repos=("api", "web"), status="planned", depends_on=[dep["id"]])
    assert child["branch_dirs"] == {"api": "main", "web": "develop"}
    started = start(project, child["id"])
    assert started["branch_dirs"] == {"api": dep["branch"], "web": "develop"}
    assert ops.show_task(project / "tasks", project, child["id"])["branch_dirs"] == started["branch_dirs"]


# task #0287: stacking is opt-in (conventions.stacked_tasks, else --stack once)

def test_by_default_an_unmerged_dependency_is_reported_not_recorded(asking):
    dep = done_dep(asking, "a")
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    out = start(asking, child["id"])
    assert out["unmerged_dependency"] == {"api": {"task": dep["id"], "ref": dep["branch"]}}
    assert "start_point" not in out and "start_point" not in meta(asking, child["id"])
    assert out["branch_dirs"] == {"api": "main"}


def test_an_origin_only_dependency_branch_is_reported_with_its_task(asking):
    dep = done_dep(asking, "a")
    git(asking / "api", "update-ref", f"refs/remotes/origin/{dep['branch']}", dep["branch"])
    git(asking / "api", "branch", "-qD", dep["branch"])
    out = new(asking, "b", depends_on=[dep["id"]])
    assert out["unmerged_dependency"] == {"api": {"task": dep["id"], "ref": f"origin/{dep['branch']}"}}


def test_stack_records_the_start_point_once(asking):
    dep = done_dep(asking, "a")
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    start(asking, child["id"])
    out = start(asking, child["id"], stack=True)
    assert out["start_point"] == {"api": dep["branch"]} and "unmerged_dependency" not in out
    assert meta(asking, child["id"])["start_point"] == {"api": dep["branch"]}
    assert out["branch_dirs"] == {"api": dep["branch"]}


def test_new_in_progress_reports_by_default_and_stacks_with_stack(asking):
    dep = done_dep(asking, "a")
    plain = new(asking, "b", depends_on=[dep["id"]])
    assert "start_point" not in plain and plain["unmerged_dependency"]["api"]["task"] == dep["id"]
    stacked = new(asking, "c", depends_on=[dep["id"]], stack=True)
    assert stacked["start_point"] == {"api": dep["branch"]} and "unmerged_dependency" not in stacked


def test_a_resumed_stacked_task_keeps_its_start_point_without_stack(asking):
    dep = done_dep(asking, "a")
    child = new(asking, "b", depends_on=[dep["id"]], stack=True)
    git(asking / "api", "branch", child["branch"], dep["branch"])
    ops.update_task(asking / "tasks", asking, child["id"], status="blocked")
    out = start(asking, child["id"])
    assert out["start_point"] == {"api": dep["branch"]} and "unmerged_dependency" not in out


def test_a_merged_dependency_reports_nothing(asking):
    dep = done_dep(asking, "a")
    git(asking / "api", "merge", "-q", "--no-ff", "-m", "merge", dep["branch"])
    out = new(asking, "b", depends_on=[dep["id"]])
    assert "start_point" not in out and "unmerged_dependency" not in out


def test_diverging_unmerged_dependencies_are_refused_by_default_too(asking):
    a = done_dep(asking, "a")
    b = done_dep(asking, "b")
    child = new(asking, "c", status="planned", depends_on=[a["id"], b["id"]])
    with pytest.raises(TaskError, match="one parent only"):
        start(asking, child["id"])
    assert ops.next_report(asking / "tasks", asking)["ready"][0]["why"].endswith(
        "; done dependencies not merged and diverging (one parent only)")  # task #0299


def test_stack_without_in_progress_is_refused(asking):
    dep = done_dep(asking, "a")
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    with pytest.raises(TaskError, match="--stack needs --status in_progress"):
        ops.update_task(asking / "tasks", asking, child["id"], title="t", stack=True)
    with pytest.raises(TaskError, match="--stack needs --status in_progress"):
        new(asking, "c", status="planned", depends_on=[dep["id"]], stack=True)


def test_stack_is_a_no_op_when_stacking_is_on(project):
    dep = done_dep(project, "a")
    assert new(project, "b", depends_on=[dep["id"]], stack=True)["start_point"] == {"api": dep["branch"]}
    assert "unmerged_dependency" not in new(project, "c", depends_on=[dep["id"]])


def test_cli_stack_flag(asking, capsys):
    dep = done_dep(asking, "a")
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    capsys.readouterr()
    cli.tasks_main(["--project-dir", str(asking), "update", child["id"], "--status", "in_progress", "--stack"])
    assert json.loads(capsys.readouterr().out)["start_point"] == {"api": dep["branch"]}
    cli.tasks_main(["--project-dir", str(asking), "new", "--slug", "c", "--type", "feature", "--repos", "api",
                    "--depends-on", dep["id"], "--stack"])
    assert json.loads(capsys.readouterr().out)["start_point"] == {"api": dep["branch"]}


@pytest.mark.parametrize("value", ["yes", "false", 1])
def test_a_non_bool_stacked_tasks_is_refused(tmp_path, capsys, value):
    """Task #0298: a hand-edited non-bool conventions.stacked_tasks exits 1 with render's message, never stacks."""
    proj = make_project(tmp_path, stacked_tasks=value)
    dep = done_dep(proj, "a")
    child = new(proj, "b", status="planned", depends_on=[dep["id"]])
    for argv in (["update", child["id"], "--status", "in_progress"],
                 ["new", "--slug", "c", "--type", "feature", "--repos", "api", "--depends-on", dep["id"]]):
        with pytest.raises(SystemExit) as exc:
            cli.tasks_main(["--project-dir", str(proj), *argv])
        assert exc.value.code == 1
        assert f"tasks: error: {store.STACKED_TASKS_ERROR}" in capsys.readouterr().err
    assert meta(proj, child["id"])["status"] == "planned" and len(store.task_dirs(proj / "tasks")) == 2


def test_next_why_names_an_unmerged_dependency(asking):
    """Task #0299: a ready task's done dependency with an unmerged branch is named in `next`'s why; merged: unchanged."""
    dep = done_dep(asking, "a")
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    why = lambda: ops.next_report(asking / "tasks", asking)["ready"][0]["why"]
    assert why() == f"dependencies done ({dep['id']}); repos api; dependency {dep['id']} not merged ({dep['branch']})"
    git(asking / "api", "merge", "-q", "--no-ff", "-m", "merge", dep["branch"])
    assert why() == f"dependencies done ({dep['id']}); repos api"
    assert child["id"] == ops.next_report(asking / "tasks", asking)["ready"][0]["id"]


# task #0327: a dependency merged by GitHub squash or rebase counts as merged

def squash_merge(project, branch, repo="api"):
    """GitHub "Squash and merge": one new commit on main with the branch's changes."""
    git(project / repo, "merge", "-q", "--squash", branch)
    git(project / repo, "commit", "-qm", f"squash {branch}")


def rebase_merge(project, branch, repo="api"):
    """GitHub "Rebase and merge" after main moved on: the branch's commits replayed on main with new SHAs."""
    commit_on_main(project, "other.txt", "other\n", repo)
    git(project / repo, "cherry-pick", f"main..{branch}")


def commit_on_main(project, rel, content, repo="api"):
    (project / repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (project / repo / rel).write_text(content)
    git(project / repo, "add", "-A")
    git(project / repo, "commit", "-qm", f"main {rel}")


def merged(out):
    return "unmerged_dependency" not in out and "start_point" not in out and out["branch_dirs"] == {"api": "main"}


def test_a_squash_merged_dependency_reports_nothing(asking):
    dep = done_dep(asking, "a")
    squash_merge(asking, dep["branch"])
    child = new(asking, "b", status="planned", depends_on=[dep["id"]])
    assert merged(start(asking, child["id"]))


def test_a_rebase_merged_dependency_reports_nothing(asking):
    dep = done_dep(asking, "a")
    rebase_merge(asking, dep["branch"])
    assert subprocess.run(["git", "-C", str(asking / "api"), "merge-base", "--is-ancestor", dep["branch"], "main"],
                          capture_output=True).returncode == 1
    assert merged(new(asking, "b", depends_on=[dep["id"]]))


def test_squash_merged_into_origin_base_counts_as_merged(asking):
    dep = done_dep(asking, "a")
    git(asking / "api", "checkout", "-qb", "side")
    squash_merge(asking, dep["branch"])
    git(asking / "api", "checkout", "-q", "main")
    git(asking / "api", "update-ref", "refs/remotes/origin/main", "side")
    git(asking / "api", "branch", "-qD", "side")
    assert merged(new(asking, "b", depends_on=[dep["id"]]))


def test_squash_merge_with_rename_and_delete_counts_as_merged(asking):
    commit_on_main(asking, "src/d.py", "d\n")

    def edit(repo):
        git(repo, "mv", "src/b.py", "src/c.py")
        git(repo, "rm", "-q", "src/d.py")
        (repo / "new.txt").write_text("new\n")
    dep = done_dep(asking, "a", edit=edit)
    squash_merge(asking, dep["branch"])
    assert merged(new(asking, "b", depends_on=[dep["id"]]))


def test_a_renamed_file_still_on_the_base_is_unmerged(asking):
    """The base got the new path by hand but kept the old one: the rename is not merged (diff --no-renames)."""
    dep = done_dep(asking, "a", edit=lambda repo: git(repo, "mv", "src/b.py", "src/c.py"))
    commit_on_main(asking, "src/c.py", "b\n")
    assert new(asking, "b", depends_on=[dep["id"]])["unmerged_dependency"]["api"]["task"] == dep["id"]


def test_a_branch_with_no_net_change_counts_as_merged(asking):
    dep = done_dep(asking, "a")
    git(asking / "api", "checkout", "-q", dep["branch"])
    git(asking / "api", "revert", "--no-edit", "HEAD")
    git(asking / "api", "checkout", "-q", "main")
    assert merged(new(asking, "b", depends_on=[dep["id"]]))


def test_base_changed_the_files_after_the_squash_is_unmerged_without_gh(asking, gh):
    """The offline limit: only gh can tell; the dependency is reported (the skill asks "already merged?")."""
    dep = done_dep(asking, "a")
    squash_merge(asking, dep["branch"])
    commit_on_main(asking, "a.txt", "changed\n")
    out = new(asking, "b", depends_on=[dep["id"]])
    assert out["unmerged_dependency"] == {"api": {"task": dep["id"], "ref": dep["branch"]}}
    assert gh.calls == [dep["branch"]]


def squashed_then_changed(project):
    dep = done_dep(project, "a")
    squash_merge(project, dep["branch"])
    commit_on_main(project, "a.txt", "changed\n")
    return dep


def test_gh_merged_pr_counts_as_merged(asking, gh):
    dep = squashed_then_changed(asking)
    gh.result = ({"state": "MERGED", "baseRefName": "main"}, None)
    assert merged(new(asking, "b", depends_on=[dep["id"]]))
    assert gh.calls == [dep["branch"]]


def test_gh_merged_into_another_base_is_unmerged(asking, gh):
    """A stacked dependency's PR merged into its parent branch is MERGED, but not in the base."""
    dep = squashed_then_changed(asking)
    gh.result = ({"state": "MERGED", "baseRefName": "feature/x"}, None)
    assert "api" in new(asking, "b", depends_on=[dep["id"]])["unmerged_dependency"]


@pytest.mark.parametrize("result", [({"state": "OPEN", "baseRefName": "main"}, None), (None, "gh failed: timeout"),
                                    (None, "none for feature/x")])
def test_gh_open_failing_or_absent_is_unmerged(asking, gh, result):
    dep = squashed_then_changed(asking)
    gh.result = result
    assert "api" in new(asking, "b", depends_on=[dep["id"]])["unmerged_dependency"]


def test_gh_is_not_asked_when_git_already_tells(asking, gh):
    a = done_dep(asking, "a")
    git(asking / "api", "merge", "-q", "--no-ff", "-m", "merge", a["branch"])
    b = done_dep(asking, "b")
    squash_merge(asking, b["branch"])
    assert merged(new(asking, "c", depends_on=[a["id"], b["id"]]))
    assert gh.calls == []


def test_gh_missing_falls_back_to_content(asking, monkeypatch, tmp_path):
    """The real prs.pr_view with no gh on PATH: squash still merged by content, a changed base reported."""
    import shutil
    monkeypatch.undo()
    only_git = tmp_path / "only_git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    dep = done_dep(asking, "a")
    squash_merge(asking, dep["branch"])
    monkeypatch.setenv("PATH", str(only_git))
    assert merged(new(asking, "b", depends_on=[dep["id"]]))
    monkeypatch.undo()
    commit_on_main(asking, "a.txt", "changed\n")
    monkeypatch.setenv("PATH", str(only_git))
    assert "api" in new(asking, "c", depends_on=[dep["id"]])["unmerged_dependency"]


def test_next_why_is_clean_for_a_squash_merged_dependency(asking):
    dep = done_dep(asking, "a")
    new(asking, "b", status="planned", depends_on=[dep["id"]])
    squash_merge(asking, dep["branch"])
    assert ops.next_report(asking / "tasks", asking)["ready"][0]["why"] == f"dependencies done ({dep['id']}); repos api"


def test_stacking_skips_a_squash_merged_dependency(project):
    dep = done_dep(project, "a")
    squash_merge(project, dep["branch"])
    assert "start_point" not in new(project, "b", depends_on=[dep["id"]])
