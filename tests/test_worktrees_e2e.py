"""M10 end to end (ADR 0029, task #0214): a rendered instance, real git and the installed git hooks, driven through
the tasks.py CLI. Two tasks of one repo and two parts of one monorepo run in parallel, each in its own worktree slot (a second task on a busy part waits);
a repo without `repos[].worktrees` in the same project behaves as before; a dependent task starts on its unmerged
dependency's branch (W8)."""
import json

import pytest

from conftest import Project, git_repo, run
from test_pre_push import GIT_ENV
from test_reports import REPORT, handback_transcript, sample

COMPONENTS = ["core", "tasks", "git-guard", "permissions", "specialists"]


def repo(name, alias, path, **extra):
    return {"name": name, "alias": alias, "path": path, "description": name, "tech": ["python"], "stacks": [],
            "test_command": "true", "git": "push", **extra}


def git(cwd, *args, check=True):
    return run(["git", *args], cwd=cwd, env=GIT_ENV, check=check)


def out(cwd, *args):
    return git(cwd, *args).stdout.strip()


def tasks_json(project, *args):
    return json.loads(project.tasks(*args).stdout)


def start(project, slug, repos, *flags, **kw):
    """A task created planned, then started (with `flags`, e.g. --stack) and given its slot(s) as the new-task skill
    does; its task.json."""
    extra = [a for k, v in kw.items() for a in (f"--{k.replace('_', '-')}", v)]
    task = tasks_json(project, "new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", repos,
                      *extra)["id"]
    project.tasks("update", task, "--status", "in_progress", *flags)
    project.tasks("worktree", "add", task)
    return tasks_json(project, "show", task)


def edit_event(project, rel):
    return {"tool_name": "Edit", "cwd": str(project.root),
            "tool_input": {"file_path": str(project.root / rel), "old_string": "x", "new_string": "y"}}


def change(slot, *rels):
    for rel in rels:
        (slot / rel).write_text(f"changed in {slot.name}\n")
    git(slot, "add", "-A")


def report(project, task, alias):
    """The specialist's handback, captured by the installed SubagentStop hook into the task its brief names."""
    tdir = next((project.root / "tasks").glob(f"{task}_*"))
    transcript = handback_transcript(project.root / f"t{task}.jsonl", REPORT, brief=f"Task dir: tasks/{tdir.name}/")
    ev = sample("subagentstop_last_message_event.json", project.root, transcript)
    ev.update(agent_type=f"angon-{alias}-specialist")
    proc = project.hook("report_capture.py", ev)
    assert proc.returncode == 0 and list((tdir / "reports").glob(f"{alias}_*.md")), proc.stderr


def commit(slot, task):
    return git(slot, "commit", "-q", "-m", f"[{task}] change", check=False)


@pytest.fixture
def two(tmp_path):
    """Repo `svc` (`worktrees: 2`) and repo `api` without the key, rendered; nothing started."""
    project = Project(tmp_path)
    git_repo(tmp_path / "svc", {"src/app.py": "x = 1\n", "tests/test_app.py": ""})
    git_repo(tmp_path / "api", {"src/b.py": "b\n", "tests/test_b.py": ""})
    project.config(components=COMPONENTS, conventions={"base_branch": "main"},
                   repos=[repo("svc", "svc", "svc", worktrees=2), repo("api", "api", "api")])
    project.angon("render")
    return project


def test_two_tasks_on_one_repo_run_in_parallel_worktrees(two):
    root = two.root
    allow = json.loads(two.read(".claude/settings.json"))["permissions"]["allow"]
    for k in (1, 2):
        assert {f"Bash(git -C worktrees/svc-{k} status *)", f"Bash(git -C worktrees/svc-{k} commit *)",
                f"Bash(git -C worktrees/svc-{k} push *)"} <= set(allow)
    assert "worktrees/api" not in json.dumps(allow)

    for slug in "abc":
        two.tasks("new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", "svc")
    q = tasks_json(two, "next")
    assert q["parallel"] == ["0001", "0002"]
    assert q["held"] == {"0003": "git root svc full (2 worktrees: 0001 picked, 0002 picked)"}

    metas = {}
    for task in ("0001", "0002"):
        two.tasks("update", task, "--status", "in_progress")
        two.tasks("worktree", "add", task)
        metas[task] = tasks_json(two, "show", task)
    slots = {task: root / f"worktrees/svc-{k}" for k, task in ((1, "0001"), (2, "0002"))}
    for task, slot in slots.items():
        assert out(slot, "branch", "--show-current") == metas[task]["branch"]
    assert out(root / "svc", "branch", "--show-current") == "main"
    listed = out(root / "svc", "worktree", "list", "--porcelain")
    assert listed.count("branch refs/heads/main") == 1
    assert git(root / "svc", "worktree", "add", str(root / "worktrees/x"), "main", check=False).returncode != 0

    assert two.hook("worktree_guard.py", edit_event(two, "svc/src/app.py")).returncode == 2
    assert two.hook("worktree_guard.py", edit_event(two, "worktrees/svc-1/src/app.py")).returncode == 0
    assert two.hook("worktree_guard.py", edit_event(two, "api/src/b.py")).returncode == 0

    for task, slot in slots.items():
        change(slot, "src/app.py", "tests/test_app.py")
        blocked = commit(slot, task)
        assert blocked.returncode != 0 and "angon pre-commit: blocked" in blocked.stderr
        two.tasks("test", task)
        assert commit(slot, task).returncode == 0
        report(two, task, "svc")
    assert out(root / "svc", "log", "-1", "--format=%s") == "init"

    (slots["0002"] / "src/app.py").write_text("dirty\n")
    refused = two.tasks("close", "0002", check=False)
    assert refused.returncode != 0 and "uncommitted" in refused.stdout + refused.stderr
    assert slots["0002"].is_dir()

    closed = tasks_json(two, "close", "0001")
    assert closed["status"] == "done" and closed["worktree_removed"] == [{"root": "svc", "slot": "worktrees/svc-1"}]
    assert not slots["0001"].exists() and slots["0002"].is_dir()
    assert out(root / "svc", "rev-parse", "--verify", "-q", f"refs/heads/{metas['0001']['branch']}")

    git(slots["0002"], "checkout", "--", "src/app.py")
    assert tasks_json(two, "close", "0002")["status"] == "done"
    assert not (root / "worktrees/svc-2").exists()
    assert tasks_json(two, "next")["parallel"] == ["0003"]


def test_a_repo_without_the_key_behaves_as_before(two):
    created = tasks_json(two, "new", "--slug", "a", "--type", "feature", "--repos", "api")
    assert not created.get("worktree_dirs")
    refused = two.tasks("worktree", "add", "0001", check=False)
    assert refused.returncode != 0 and "no repo with repos[].worktrees" in refused.stderr
    a = tasks_json(two, "show", "0001")
    assert "worktree" not in a and not (two.root / "worktrees").exists()
    two.tasks("new", "--slug", "b", "--type", "feature", "--status", "planned", "--repos", "api")
    assert tasks_json(two, "next")["held"] == {"0002": "repo api busy (0001 in progress)"}
    api = two.root / "api"
    git(api, "checkout", "-qb", a["branch"])
    change(api, "src/b.py", "tests/test_b.py")
    assert commit(api, "0001").returncode != 0
    two.tasks("test", "0001")
    assert commit(api, "0001").returncode == 0
    report(two, "0001", "api")
    assert tasks_json(two, "close", "0001")["status"] == "done"


def test_a_dependent_task_starts_on_its_unmerged_dependency_branch(two):
    dep = start(two, "a", "svc")
    slot = two.root / "worktrees/svc-1"
    change(slot, "src/app.py", "tests/test_app.py")
    two.tasks("test", dep["id"])
    assert commit(slot, dep["id"]).returncode == 0
    dep_head = out(slot, "rev-parse", "HEAD")
    report(two, dep["id"], "svc")
    two.tasks("close", dep["id"])
    child = start(two, "b", "svc", "--stack", depends_on=dep["id"])
    assert child["start_point"] == {"svc": dep["branch"]}
    assert out(two.root / "worktrees/svc-1", "merge-base", "--is-ancestor", dep_head, "HEAD") == ""


@pytest.fixture
def mono(tmp_path):
    """Git root `mono` with parts `mono-api` and `mono-web` (`worktrees: 2`), rendered; nothing started."""
    project = Project(tmp_path)
    git_repo(tmp_path / "mono", {"apps/api/src/a.py": "a\n", "apps/api/tests/test_a.py": "",
                                 "apps/web/src/w.py": "w\n", "apps/web/tests/test_w.py": ""})
    project.config(components=COMPONENTS, conventions={"base_branch": "main"},
                   repos=[repo("mono-api", "api", "mono/apps/api", worktrees=2),
                          repo("mono-web", "web", "mono/apps/web", worktrees=2)])
    project.angon("render")
    return project


def test_two_disjoint_monorepo_parts_run_in_parallel(mono):
    root = mono.root
    for slug, part in (("a", "api"), ("b", "api"), ("c", "web")):
        mono.tasks("new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", part)
    q = tasks_json(mono, "next")
    assert q["parallel"] == ["0001", "0003"] and q["held"] == {"0002": "shares part api with 0001"}  # task #0246
    for task in ("0001", "0003"):
        mono.tasks("update", task, "--status", "in_progress")
        mono.tasks("worktree", "add", task)
        if task == "0001":
            assert tasks_json(mono, "next")["held"] == {"0002": "part api busy (0001 in progress)"}
    slots = {"0001": (root / "worktrees/mono-1", "apps/api"), "0003": (root / "worktrees/mono-2", "apps/web")}
    assert mono.hook("worktree_guard.py", edit_event(mono, "mono/apps/web/src/w.py")).returncode == 2
    assert mono.hook("worktree_guard.py", edit_event(mono, "worktrees/mono-2/apps/web/src/w.py")).returncode == 0
    for task, (slot, part) in slots.items():
        change(slot, f"{part}/src/{'a' if part.endswith('api') else 'w'}.py",
               f"{part}/tests/test_{'a' if part.endswith('api') else 'w'}.py")
        assert commit(slot, task).returncode != 0
        mono.tasks("test", task)
        assert commit(slot, task).returncode == 0
        report(mono, task, part.split("/")[1])
    assert out(root / "mono", "branch", "--show-current") == "main"
    for task, (slot, _) in slots.items():
        assert tasks_json(mono, "close", task)["status"] == "done"
        assert not slot.exists()
