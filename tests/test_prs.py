"""The PR cache (angon.prs): fake gh on PATH with a call log; detached refreshers are waited for."""
import json
import os
import stat
import time

import pytest

from angon import prs

GH_JSON = [
    {"number": 1, "title": "a draft", "url": "https://x/1", "isDraft": True, "mergeable": "MERGEABLE", "headRefName": "b1"},
    {"number": 2, "title": "clash", "url": "https://x/2", "isDraft": False, "mergeable": "CONFLICTING", "headRefName": "b2"},
    {"number": 3, "title": "fine", "url": "https://x/3", "isDraft": False, "mergeable": "MERGEABLE", "headRefName": "b3"},
    {"number": 4, "title": "unknown", "url": "https://x/4", "isDraft": False, "mergeable": "UNKNOWN", "headRefName": "b4"},
]


def fake_gh(tmp_path, monkeypatch, body, name="gh"):
    """A gh script on PATH; every call is appended to calls.log as `<cwd> <args>`."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "calls.log"
    script = bin_dir / name
    script.write_text(f'#!/bin/sh\necho "$PWD $*" >> "{log}"\n{body}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return log


def gh_prints(data):
    return f"cat <<'EOF'\n{json.dumps(data)}\nEOF"


def project(tmp_path, repos=("r1",)):
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": r} for r in repos]}))
    for r in repos:
        (root / r).mkdir()
    return root


def wait_for(path, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


def test_pr_status_mapping():
    assert [prs.pr_status(p) for p in GH_JSON] == ["draft", "conflicts", "mergeable", "open"]
    assert prs.pr_status({}) == "open"


def test_fetch_repo_maps_fields_and_calls_gh_in_repo(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON))
    root = project(tmp_path)
    got = prs.fetch_repo(root / "r1")
    assert got[0] == {"number": 1, "title": "a draft", "url": "https://x/1", "status": "draft", "branch": "b1",
                      "base": ""}
    assert [p["status"] for p in got] == ["draft", "conflicts", "mergeable", "open"]
    call = log.read_text()
    assert str(root / "r1") in call and "pr list --state open" in call and "baseRefName" in call


def test_fetch_repo_gh_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert prs.fetch_repo(tmp_path) == []


@pytest.mark.parametrize("body", ["exit 1", "echo not json", "echo '{\"a\": 1}'", "echo '[{\"number\": 1}]'", "echo 'null'"])
def test_fetch_repo_failing_or_bad_json(tmp_path, monkeypatch, body):
    fake_gh(tmp_path, monkeypatch, body)
    assert prs.fetch_repo(tmp_path) == []


def test_refresh_writes_atomically_and_skips_missing_dirs(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path, ["r1", "r2"])
    (root / "r2").rmdir()
    prs.refresh(root, now=1000.0)
    data = json.loads(prs.state_path(root).read_text())
    assert data["written_at"] == 1000.0 and list(data["repos"]) == ["r1"] and data["repos"]["r1"][0]["number"] == 3
    assert [p.name for p in prs.state_path(root).parent.iterdir()] == ["prs.json"]  # no temp file left


def test_read_fresh_stale_and_too_old(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    assert prs.read(root, now=1000) == {}  # missing
    prs.refresh(root, now=1000)
    assert prs.read(root, now=1010)["r1"][0]["number"] == 3
    assert prs.read(root, now=1000 + prs.SHOW_MAX_AGE)["r1"]  # stale (> TTL) but still shown
    assert prs.read(root, now=1000 + prs.SHOW_MAX_AGE + 1) == {}
    assert prs.read(root, now=900) == {}  # written in the future


def test_read_broken_files(tmp_path):
    root = project(tmp_path)
    path = prs.state_path(root)
    path.parent.mkdir(parents=True)
    for text in ["", "nope", "[1]", '{"written_at": "x", "repos": {}}', '{"written_at": 1}', '{"written_at": true, "repos": {}}']:
        path.write_text(text)
        assert prs.read(root, now=2) == {}


def test_ensure_fresh_spawns_once_per_guard_and_never_waits(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, "sleep 1\n" + gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    t0 = time.time()
    assert prs.ensure_fresh(root) is True
    assert time.time() - t0 < 0.9  # the 1 s gh is not awaited
    assert prs.marker_path(root).exists()
    assert prs.ensure_fresh(root) is False  # inside GUARD
    assert prs.ensure_fresh(root, now=time.time() + 5) is False
    assert wait_for(prs.state_path(root))
    assert log.read_text().count("pr list") == 1
    assert prs.ensure_fresh(root) is False  # fresh now, no marker needed


def test_ensure_fresh_respawns_when_stale_and_guard_over(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    root = project(tmp_path)
    prs.refresh(root, now=1000)
    assert prs.ensure_fresh(root, now=1000 + prs.TTL - 1) is False  # fresh
    later = time.time() + prs.TTL + 1
    assert prs.ensure_fresh(root, now=later) is True  # no marker yet, written_at is old
    assert wait_for(tmp_path / "proj/.claude/angon/state/prs.json") and wait_for_written(root, 1000)
    assert prs.ensure_fresh(root) is False  # fresh again


def test_ensure_fresh_marker_older_than_guard_allows_spawn(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints([]))
    root = project(tmp_path)
    marker = prs.marker_path(root)
    marker.parent.mkdir(parents=True)
    marker.touch()
    os.utime(marker, (time.time() - prs.GUARD - 5,) * 2)
    assert prs.ensure_fresh(root) is True
    assert wait_for(prs.state_path(root))


def wait_for_written(root, old, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if prs.load(root).get("written_at", old) != old:
            return True
        time.sleep(0.05)
    return False


def test_module_entry_refreshes(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[:1]))
    root = project(tmp_path)
    assert prs.main([str(root)]) == 0
    assert prs.read(root)["r1"][0]["status"] == "draft"
    assert prs.main([]) == 2


# ---------------------------------------------------------------- stacked PRs (task #0108)

@pytest.mark.parametrize("base, heads, expected", [
    ("main", set(), False), ("", set(), False), ("feature/a", {"feature/a"}, False), ("feature/a", set(), True),
    ("develop", {"feature/a"}, True),
])
def test_needs_retarget(base, heads, expected):
    assert prs.needs_retarget(base, "main", heads) is expected


STACK = [
    {"number": 1, "title": "parent", "url": "u1", "mergeable": "CONFLICTING", "headRefName": "f1", "baseRefName": "dev"},
    {"number": 2, "title": "child", "url": "u2", "mergeable": "MERGEABLE", "headRefName": "f2", "baseRefName": "f1"},
    {"number": 3, "title": "orphan", "url": "u3", "isDraft": True, "headRefName": "f3", "baseRefName": "f0"},
    {"number": 4, "title": "main", "url": "u4", "mergeable": "MERGEABLE", "headRefName": "f4", "baseRefName": "main"},
]


def test_fetch_repo_flags_retarget(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(STACK))
    got = prs.fetch_repo(tmp_path, "dev")
    assert [(p["status"], p["base"]) for p in got] == [("conflicts", "dev"), ("mergeable", "f1"), ("retarget", "f0"),
                                                      ("retarget", "main")]


def test_refresh_uses_configured_base_branch(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_prints(STACK))
    root = project(tmp_path, ["r1", "r2"])
    cfg = {"conventions": {"base_branch": "dev"}, "repos": [{"name": "r1"}, {"name": "r2", "base_branch": "main"}]}
    (root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    prs.refresh(root, now=1)
    repos = prs.load(root)["repos"]
    assert [p["status"] for p in repos["r1"]] == ["conflicts", "mergeable", "retarget", "retarget"]
    assert [p["status"] for p in repos["r2"]] == ["retarget", "mergeable", "retarget", "mergeable"]


# ---------------------------------------------------------------- pr-state (task #0108)

def check(name, status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


@pytest.mark.parametrize("rollup, expected", [
    ([], "CI none"),
    (None, "CI none"),
    ([check("a"), check("b", conclusion="SKIPPED")], "CI pass 2/2"),
    ([check("a"), check("lint", conclusion="FAILURE"), check("c", status="IN_PROGRESS", conclusion="")],
     "CI fail 1/3 (lint)"),
    ([check("a"), check("c", status="QUEUED", conclusion="")], "CI pending 1/2"),
    ([{"__typename": "StatusContext", "context": "ci/x", "state": "PENDING"}], "CI pending 0/1"),
    ([{"__typename": "StatusContext", "context": "ci/x", "state": "ERROR"}], "CI fail 0/1 (ci/x)"),
])
def test_ci_summary(rollup, expected):
    assert prs.ci_summary(rollup) == expected


def gh_router(view=None, view_err=None, listing=()):
    """A gh body: `pr view` prints `view` (or fails with view_err), `pr list` prints `listing`."""
    if view is not None:
        view_part = gh_prints(view)
    else:
        view_part = f"echo '{view_err}' >&2; exit 1"
    return f'case "$2" in\nview)\n{view_part}\n;;\nlist)\n{gh_prints(list(listing))}\n;;\nesac'


def task_project(tmp_path, repos=None, trunk=False):
    """project_dir with repo r1 (git, main + feature/0001-x checked out, upstream main) and task 0001 on it."""
    from conftest import git_repo, run
    root = tmp_path / "proj"
    cfg = {"repos": [{"name": "r1", "alias": "a1", **({"workflow": "trunk"} if trunk else {})}]}
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    repo = git_repo(root / "r1", {"a.txt": "a\n"})
    if not trunk:
        run(["git", "-C", str(repo), "checkout", "-qb", "feature/0001-x"])
        run(["git", "-C", str(repo), "branch", "-q", "--set-upstream-to=main"])
        (repo / "b.txt").write_text("b\n")
        run(["git", "-C", str(repo), "add", "-A"])
        run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b"])
    d = root / "tasks/0001_x"
    d.mkdir(parents=True)
    meta = {"id": "0001", "repos": repos if repos is not None else ["r1"], "branch": None if trunk else "feature/0001-x"}
    (d / "task.json").write_text(json.dumps(meta))
    return root


VIEW = {"number": 83, "url": "https://x/83", "state": "OPEN", "baseRefName": "main",
        "statusCheckRollup": [check("test"), check("lint")]}


def test_pr_state_open_pr(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_router(VIEW))
    root = task_project(tmp_path)
    lines = prs.pr_state(root / "tasks", root, "1")
    assert lines[0].startswith("pr-state 0001 at ")
    assert lines[1:] == ["r1: feature/0001-x (task branch), clean, upstream main ahead 1 behind 0",
                         "  PR #83 OPEN base main https://x/83 — CI pass 2/2"]
    assert "pr view feature/0001-x" in log.read_text() and "pr list" not in log.read_text()


def test_pr_state_wrong_branch_dirty_merged(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_router({**VIEW, "state": "MERGED", "statusCheckRollup": []}))
    root = task_project(tmp_path)
    from conftest import run
    run(["git", "-C", str(root / "r1"), "checkout", "-q", "main"])
    (root / "r1/a.txt").write_text("changed\n")
    (root / "r1/new.txt").write_text("n\n")
    assert prs.pr_state(root / "tasks", root, "0001")[1:] == [
        "r1: main ≠ task branch feature/0001-x, 2 uncommitted change(s), no upstream",
        "  PR #83 MERGED base main https://x/83 — CI none"]


def test_pr_state_retarget(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_router({**VIEW, "baseRefName": "feature/0099-y"}, listing=[STACK[3]]))
    root = task_project(tmp_path)
    assert prs.pr_state(root / "tasks", root, "1")[2] == (
        "  PR #83 OPEN base feature/0099-y https://x/83 — CI pass 2/2 — retarget to main: gh pr edit 83 --base main")


@pytest.mark.parametrize("parent_state, hint", [("MERGED", True), ("OPEN", False)])
def test_pr_state_stacked_child_without_pr_whose_parent_merged(tmp_path, monkeypatch, parent_state, hint):
    """Task #0237: the child's PR must be opened against the base once its start point's PR is merged."""
    parent = {**VIEW, "number": 99, "state": parent_state, "baseRefName": "main"}
    fake_gh(tmp_path, monkeypatch, 'case "$3" in\nfeature/0099-y)\n' + gh_prints(parent) + '\n;;\n*)\n'
            'echo \'no pull requests found for branch "feature/0001-x"\' >&2; exit 1\n;;\nesac')
    root = task_project(tmp_path)
    meta_path = root / "tasks/0001_x/task.json"
    meta_path.write_text(json.dumps({**json.loads(meta_path.read_text()), "start_point": {"r1": "origin/feature/0099-y"}}))
    assert prs.pr_state(root / "tasks", root, "1")[2] == (
        "  PR: none for feature/0001-x" + ("; parent feature/0099-y (PR #99) is merged: open the PR with "
                                           "--base main" if hint else ""))


def test_pr_state_stacked_on_open_pr_is_fine(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_router({**VIEW, "baseRefName": "f4"}, listing=[STACK[3]]))
    root = task_project(tmp_path)
    assert "retarget" not in prs.pr_state(root / "tasks", root, "1")[2]


@pytest.mark.parametrize("err, expected", [
    ("no pull requests found for branch \"feature/0001-x\"", "  PR: none for feature/0001-x"),
    ("error connecting to api.github.com", "  PR: gh failed: error connecting to api.github.com"),
])
def test_pr_state_no_pr_or_offline(tmp_path, monkeypatch, err, expected):
    fake_gh(tmp_path, monkeypatch, gh_router(view_err=err))
    root = task_project(tmp_path)
    assert prs.pr_state(root / "tasks", root, "1")[2] == expected


def test_pr_state_gh_missing_trunk_and_no_repos(tmp_path, monkeypatch):
    import shutil
    root = task_project(tmp_path)
    only_git = tmp_path / "only_git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    monkeypatch.setenv("PATH", str(only_git))
    assert prs.pr_state(root / "tasks", root, "1")[2] == "  PR: gh not available"
    monkeypatch.undo()
    trunk = task_project(tmp_path / "t", trunk=True)
    assert prs.pr_state(trunk / "tasks", trunk, "1")[1:] == ["r1: main (task branch), clean, no upstream",
                                                             "  PR: trunk repo (no task branch)"]
    none = task_project(tmp_path / "n", repos=[])
    assert prs.pr_state(none / "tasks", none, "1")[1:] == ["no repos in task 0001"]


def test_pr_state_lists_a_git_root_once(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, gh_router(VIEW))
    from conftest import git_repo, run
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps(
        {"repos": [{"name": n, "path": f"mono/{n}"} for n in ("web", "api")]}))
    repo = git_repo(root / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    run(["git", "-C", str(repo), "checkout", "-qb", "feature/0001-x"])
    d = root / "tasks/0001_x"
    d.mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"id": "0001", "repos": ["web", "api"], "branch": "feature/0001-x"}))
    assert prs.pr_state(root / "tasks", root, "1")[1:] == [
        "mono (web, api): feature/0001-x (task branch), clean, no upstream",
        "  PR #83 OPEN base main https://x/83 — CI pass 2/2"]


def test_refresh_fetches_each_git_root_once_at_its_path(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, gh_prints(GH_JSON[2:3]))
    from conftest import git_repo
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps({"repos": [
        {"name": "web", "path": "mono/web"}, {"name": "api", "path": "mono/api"}, {"name": "r1", "path": "sub/r1"}]}))
    git_repo(root / "mono", {"web/a.txt": "a\n", "api/b.txt": "b\n"})
    (root / "sub/r1").mkdir(parents=True)
    prs.refresh(root, now=1000.0)
    assert list(json.loads(prs.state_path(root).read_text())["repos"]) == ["mono (web, api)", "r1"]
    cwds = [line.split()[0] for line in log.read_text().splitlines()]
    assert cwds == [str(root / "mono"), str(root / "sub/r1")]


# ---- invalidation after a PR change (task #0232)

@pytest.mark.parametrize("command,expected", [
    ("gh pr create --base main --title x --body y", True),
    ("cd repo && gh pr create -f", True),
    ("git -C r push -u origin b && gh  pr ready 12", True),
    ("gh pr edit 12 --base main", True),
    ("gh pr view 12", False),
    ("gh pr list", False),
    ("git commit -m 'gh pr create later'", True),  # a cheap substring-level match: a false hit only refreshes early
    ("ls -la", False),
    ("", False),
])
def test_changes_prs(command, expected):
    assert prs.changes_prs(command) is expected


def test_invalidate_keeps_data_shown_but_due_for_refresh(tmp_path):
    root = project(tmp_path)
    prs.state_path(root).parent.mkdir(parents=True)
    prs.state_path(root).write_text(json.dumps({"written_at": 1000.0, "repos": {"r1": [{"number": 1}]}}))
    prs.marker_path(root).touch()
    assert prs.invalidate(root, now=1010.0) is True
    data = prs.load(root)
    assert data["repos"] == {"r1": [{"number": 1}]}
    assert 1010.0 - data["written_at"] >= prs.TTL
    assert prs.read(root, now=1010.0) == {"r1": [{"number": 1}]}  # still shown until the refresher replaces it
    assert not prs.marker_path(root).exists()  # the storm guard does not hold the refresh back


def test_invalidate_without_cache_is_a_noop(tmp_path):
    root = project(tmp_path)
    assert prs.invalidate(root, now=1010.0) is False
    assert not prs.state_path(root).exists()


@pytest.fixture
def rendered(project):
    from conftest import ALL_COMPONENTS
    project.config(components=ALL_COMPONENTS + ["hud"], repos=[])
    project.angon("render")
    return project


def test_pr_cache_hook_registered_for_bash(rendered):
    groups = json.loads(rendered.read(".claude/settings.json"))["hooks"]["PostToolUse"]
    assert any(g.get("matcher") == "Bash" and any("pr_cache.py" in h["command"] for h in g["hooks"]) for g in groups)
    assert rendered.exists(".claude/angon/hooks/pr_cache.py")


@pytest.mark.parametrize("command,invalidated", [("gh pr create --fill", True), ("ls", False)])
def test_pr_cache_hook(rendered, tmp_path, monkeypatch, command, invalidated):
    log = fake_gh(tmp_path, monkeypatch, gh_prints([]))
    path = prs.state_path(rendered.root)
    path.parent.mkdir(parents=True, exist_ok=True)
    written = time.time()
    path.write_text(json.dumps({"written_at": written, "repos": {}}))
    proc = rendered.hook("pr_cache.py", {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                         "tool_input": {"command": command}})
    assert proc.returncode == 0 and proc.stdout == ""
    assert (prs.load(rendered.root)["written_at"] < written) is invalidated
    assert not log.exists()  # invalidation only: no gh call from the hook
