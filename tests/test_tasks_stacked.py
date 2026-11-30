"""W8 stacked start point (ADR 0029 decision 11, task #0200): a task whose `done` dependency's branch is not merged
into the base starts from that branch, recorded in task.json `start_point`; merged or absent: the base. Real git."""
import json
import subprocess

import pytest

from angon.tasks import ops, store, worktree
from angon.tasks.store import TaskError
from conftest import git_repo, run


@pytest.fixture
def project(tmp_path):
    """Repo `web` with `worktrees: 2`, sequential repo `api`; both on main with one commit."""
    (tmp_path / ".claude/angon").mkdir(parents=True)
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({
        "repos": [{"name": "web", "path": "web", "worktrees": 2}, {"name": "api", "path": "api"}],
        "conventions": {"base_branch": "main"}}))
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n"})
    git_repo(tmp_path / "api", {"src/b.py": "b\n"})
    return tmp_path


def git(path, *args):
    return run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", *args]).stdout.strip()


def new(project, slug, repos=("api",), status="in_progress", depends_on=None):
    return ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=list(repos), status=status,
                        depends_on=depends_on)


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


def start(project, task):
    return ops.update_task(project / "tasks", project, task, status="in_progress")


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
