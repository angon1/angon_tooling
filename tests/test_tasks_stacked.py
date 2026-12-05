"""W8 stacked start point (ADR 0029 decision 11, task #0200): a task whose `done` dependency's branch is not merged
into the base starts from that branch, recorded in task.json `start_point`; merged or absent: the base. Real git.
Opt-in since task #0287: fixture `project` sets conventions.stacked_tasks; `asking` (default) reports the dependency
as `unmerged_dependency` and records only with `stack`."""
import json
import subprocess

import pytest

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


def git(path, *args):
    return run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", *args]).stdout.strip()


def new(project, slug, repos=("api",), status="in_progress", depends_on=None, **kw):
    return ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=list(repos), status=status,
                        depends_on=depends_on, **kw)


def done_dep(project, slug, repo="api", start="main", status="done"):
    """A dependency task with its branch (one commit on top of `start`), set to `status` (close is not under test)."""
    m = new(project, slug, repos=(repo,), status="planned")
    git(project / repo, "branch", m["branch"], start)
    git(project / repo, "checkout", "-q", m["branch"])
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
