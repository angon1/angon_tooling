import json
import os
import subprocess

import pytest

from conftest import ALL_COMPONENTS, TWO_REPOS, git_repo
from guard_variants import TMP_GUARD_ROWS, TOOLING_GUARD_ROWS, check_row, guard_event


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    git_repo(project.root / "svc-web", {"a.js": "x\n"})
    project.config(components=ALL_COMPONENTS, repos=TWO_REPOS, handoff={"warn_at_tokens": [400000, 200000]})
    project.angon("render")
    subprocess.run(["git", "-C", str(project.root / "svc-api"), "checkout", "-qb", "feature/x"], check=True)
    return project


# ---------------------------------------------------------------- tmp-guard

@pytest.mark.parametrize("row", TMP_GUARD_ROWS, ids=lambda row: row.id)
def test_tmp_guard(proj, row):
    check_row(proj, "tmp_guard.py", guard_event(proj.root, row, with_cwd=False), row.expect, "tmp-guard: blocked")


def test_tmp_guard_allowlist(proj):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "tmp_guard": {"allow": [r"-v /tmp:/tmp"]}})
    proc = proj.hook("tmp_guard.py", {"tool_name": "Bash", "tool_input": {"command": "docker run -v /tmp:/tmp x"}})
    assert proc.returncode == 0


# ---------------------------------------------------------------- git-guard
# command variants: tests/guard_variants.py, run by tests/test_guard_variants.py

def test_git_guard_reads_message_file(proj):
    (proj.root / "notes").mkdir(exist_ok=True)
    (proj.root / "notes/msg").write_text("m\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
    proc = proj.hook("git_guard.py", {"tool_name": "Bash", "cwd": str(proj.root),
                                      "tool_input": {"command": "git -C svc-api commit -F notes/msg"}})
    assert proc.returncode == 2


@pytest.mark.parametrize("hide,blocked", [(None, True), (True, True), (False, False)])
def test_git_guard_attribution_follows_config(proj, hide, blocked):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    if hide is not None:
        cfg["git_guard"] = {"hide_attribution": hide}
    proj.config(**cfg)
    (proj.root / "notes").mkdir(exist_ok=True)
    (proj.root / "notes/msg").write_text("m\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
    for command in ("git commit -m \"x\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>\"",
                    "git -C svc-api commit -F notes/msg"):
        proc = proj.hook("git_guard.py", {"tool_name": "Bash", "cwd": str(proj.root),
                                          "tool_input": {"command": command}})
        assert proc.returncode == (2 if blocked else 0), (command, proc.stderr)


# ---------------------------------------------------------------- context monitor

def transcript(proj, tokens):
    path = proj.root / "notes" / "t.jsonl"
    path.parent.mkdir(exist_ok=True)
    rows = [{"type": "assistant", "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": tokens - 1}}},
            {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 10 ** 9}}},
            # "session limit" / API error entries: no usage, must not hide the real size
            {"type": "assistant", "message": {"model": "<synthetic>", "usage": {"input_tokens": 0}}}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return str(path)


def test_context_monitor_levels(proj):
    def fire(tokens):
        return proj.hook("context_monitor.py", {"session_id": "s", "transcript_path": transcript(proj, tokens)}).stdout
    state = proj.root / ".claude/angon/state/handoff_s.json"
    assert fire(150_000) == ""              # under the first level
    out = fire(210_000)
    assert "~210k tokens, past the 200k" in out and "Recommend finishing" in out
    assert fire(300_000) == ""              # same level: no nagging
    out = fire(420_000)
    assert "past the 400k" in out and "Strongly recommend" in out
    assert fire(500_000) == ""
    assert state.exists()
    assert fire(90_000) == "" and not state.exists()  # compaction: state resets
    assert "past the 200k" in fire(250_000)  # and the next climb warns again


def test_context_monitor_says_once_when_blind(proj):
    path = proj.root / "notes" / "big.jsonl"
    path.parent.mkdir(exist_ok=True)
    row = json.dumps({"type": "assistant", "message": {"content": "x" * 1000}}) + "\n"

    def fire():
        return proj.hook("context_monitor.py", {"session_id": "b", "transcript_path": str(path)}).stdout
    path.write_text(row * 100)  # small transcript without usage: nothing to say
    assert fire() == ""
    path.write_text(row * 1100)  # >= 1 MB, still no usage
    assert "Context monitor is blind" in fire()
    assert fire() == ""


# ---------------------------------------------------------------- session status

def test_session_status(proj):
    proj.tasks("new", "--type", "feature", "--slug", "y", "--repos", "svc-web")
    out = proj.hook("session_status.py", {"source": "startup"}).stdout
    assert out.startswith("[angon status]")
    assert "first reply" in out.splitlines()[0] and "never widen" in out.splitlines()[0]  # task #0139
    assert "0001_y [in_progress]" in out
    assert "svc-api: feature/x, clean" in out
    assert "svc-web: main" in out and "expects branch feature/0001-y" in out
    assert "Stale maps" not in out and "never mapped" not in out  # repo maps are gone (ADR 0014)
    assert "Queue" not in out and "envs/" not in out
    assert "Contracts" not in out and not (proj.root / ".claude/angon/state/contracts.json").exists()
    proj.tasks("new", "--slug", "p1", "--status", "planned", "--repos", "api")
    proj.tasks("new", "--slug", "p2", "--status", "planned", "--depends-on", "2")
    proj.tasks("new", "--slug", "p3", "--status", "planned")
    (proj.root / "tasks/0001_y/handoff_2026-10-01_0900.md").write_text("old")
    (proj.root / "tasks/0001_y/handoff_2026-10-05_1548.md").write_text("new")
    out = proj.hook("session_status.py", {}).stdout
    assert "Queue: 2 ready, 1 waiting on dependencies; can start now (in parallel): 0002 p1 (api); " \
           "0004 p3 (no repo)" in out
    assert "use /angon-next" in out and "0002_p1 [" not in out
    assert "newest handoff tasks/0001_y/handoff_2026-10-05_1548.md" in out
    (proj.root / "envs").mkdir()
    assert "envs/ is left over from the old env model" in proj.hook("session_status.py", {}).stdout
    proj.tasks("new", "--slug", "p5", "--status", "planned", "--repos", "web")  # web is busy: 0001 in progress
    assert "Queue: 3 ready, 1 waiting on dependencies, 1 held (reasons: /angon-next); can start now" \
           in proj.hook("session_status.py", {}).stdout


def test_session_status_runs_the_binding_check_and_names_drift(proj):
    import hashlib
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "contracts": {"items": {"type": "file", "provider": "api", "source": "app.py",
                                                  "consumers": [{"repo": "web", "copy": "a.js"}]}}})
    state_file = proj.root / ".claude/angon/state/contracts.json"
    out = proj.hook("session_status.py", {}).stdout
    assert "Contracts" not in out  # in sync (both files are "x\n")
    assert json.loads(state_file.read_text())["contracts"] == {"items": {"consumers": {"svc-web": "ok"}}}
    web = proj.root / "svc-web"
    (web / "a.js").write_text("y\n")
    subprocess.run(["git", "-C", str(web), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "[1] y"],
                   check=True)
    out = proj.hook("session_status.py", {}).stdout
    assert ("Contracts (binding check on the base branches; details: contracts.py check):\n"
            "  - items → web: drift (the consumer's copy differs from the provider's source)") in out
    assert json.loads(state_file.read_text())["contracts"] == {"items": {"consumers": {"svc-web": "drift"}}}
    proj.tasks("new", "--slug", "c", "--status", "planned")
    meta_path = proj.root / "tasks/0001_c/task.json"
    meta = json.loads(meta_path.read_text())
    meta_path.write_text(json.dumps({**meta, "contract": {"items": hashlib.sha256(b"y\n").hexdigest()}}))
    out = proj.hook("session_status.py", {}).stdout
    assert "items → web: drift" in out  # no open task builds on 0001: nothing planned fixes it
    proj.tasks("new", "--slug", "d", "--status", "planned")
    dep_path = proj.root / "tasks/0002_d/task.json"
    dep_path.write_text(json.dumps({**json.loads(dep_path.read_text()), "contract_ref": {"items": "0001"}}))
    out = proj.hook("session_status.py", {}).stdout
    assert "  - items → web: pending 0001 (a planned contract change, half merged; informative)" in out


def test_session_status_lists_prs_to_retarget_from_the_cache(proj):
    import time
    state = proj.root / ".claude/angon/state/prs.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    row = {"number": 5, "title": "t", "url": "https://h/5", "branch": "feature/b", "base": "feature/a"}
    state.write_text(json.dumps({"written_at": time.time(), "repos": {
        "svc-api": [{**row, "status": "retarget"}, {**row, "number": 6, "url": "https://h/6", "status": "open"}]}}))
    out = proj.hook("session_status.py", {}).stdout
    assert "PRs to retarget (base branch merged or closed; `gh pr edit <n> --base <base branch>`):" in out
    assert "  - svc-api #5 https://h/5 (base feature/a)" in out and "#6" not in out
    state.write_text(json.dumps({"written_at": time.time() - 3600, "repos": {"svc-api": [{**row, "status": "retarget"}]}}))
    assert "retarget" not in proj.hook("session_status.py", {}).stdout  # too old: not shown


def test_session_status_warns_about_another_active_coordinator_session(proj):
    import time
    sessions = proj.root / ".claude/angon/state/sessions"
    out = proj.hook("session_status.py", {"session_id": "me-1"}).stdout
    assert "Another coordinator session" not in out
    assert (sessions / "me-1").exists()  # session status touches its own id too
    (sessions / "other-session-42").touch()
    os.utime(sessions / "other-session-42", (time.time() - 65,) * 2)
    out = proj.hook("session_status.py", {"session_id": "me-1"}).stdout
    assert ("⚠ Another coordinator session is active in this project_dir (other-se, 1 min ago): two writers in one "
            "repo collide. Tell the user before writing to a repo.") in out
    assert "Another coordinator session" not in proj.hook("session_status.py", {"session_id": "me-1",
                                                                                "source": "clear"}).stdout
    os.utime(sessions / "other-session-42", (time.time() - 121,) * 2)
    assert "Another coordinator session" not in proj.hook("session_status.py", {"session_id": "me-1"}).stdout


def test_session_status_without_session_id_skips_the_concurrent_check(proj):
    """Task #0196: a run with no id (by hand, no hook input) must not warn about the caller's own session."""
    sessions = proj.root / ".claude/angon/state/sessions"
    proj.hook("session_status.py", {"session_id": "me-1"})
    assert (sessions / "me-1").exists()
    assert "Another coordinator session" not in proj.hook("session_status.py", {}).stdout


def test_session_end_clears_its_own_heartbeat(proj):
    """Task #0187: the next session must not warn about the one that just ended."""
    sessions = proj.root / ".claude/angon/state/sessions"
    proj.hook("session_status.py", {"session_id": "old-1"})
    (sessions / "other-2").touch()
    out = proj.hook("session_status.py", {"session_id": "old-1", "hook_event_name": "SessionEnd"}).stdout
    assert out == "" and not (sessions / "old-1").exists() and (sessions / "other-2").exists()
    (sessions / "other-2").unlink()
    assert "Another coordinator session" not in proj.hook("session_status.py", {"session_id": "new-3"}).stdout
    proj.hook("session_status.py", {"hook_event_name": "SessionEnd"})  # no id: nothing happens, no error


STANDING = "## Standing orders\n- push + PR after every task without asking\n\n- after a merge start the next task\n"


def test_session_status_prints_standing_orders_of_in_progress_milestones(proj):
    proj.tasks("new", "--type", "milestone", "--slug", "m4", "--title", "M4", "--status", "in_progress")
    proj.tasks("new", "--type", "milestone", "--slug", "m5", "--status", "planned")
    for name in ("0001_m4", "0002_m5"):
        memo = proj.root / "tasks" / name / "memo.md"
        memo.write_text(memo.read_text().replace("## Plan", STANDING + "\n## Plan", 1))
    out = proj.hook("session_status.py", {}).stdout
    assert ("Standing orders (milestone 0001 M4, tasks/0001_m4/memo.md):\n"
            "  - push + PR after every task without asking\n"
            "  - after a merge start the next task\n") in out
    assert "0002" not in out.split("Standing orders", 1)[1]  # planned milestone: not shown
    memo = proj.root / "tasks/0001_m4/memo.md"
    memo.write_text(memo.read_text().replace("## Plan", "\n".join(f"- order {i}" for i in range(12)) + "\n## Plan", 1))
    out = proj.hook("session_status.py", {}).stdout
    assert "  - order 7\n  … (4 more lines in tasks/0001_m4/memo.md)" in out and "order 8" not in out


def unlisted(out):
    return [line for line in out.splitlines() if line.startswith("Unlisted repo")]


def test_session_status_names_an_unlisted_repo(proj):
    git_repo(proj.root / "svc-new")
    (proj.root / "angon_tooling/.git").mkdir(parents=True, exist_ok=True)
    (proj.root / "worktrees/svc-web-1").mkdir(parents=True)
    (proj.root / "worktrees/svc-web-1/.git").write_text("gitdir: x\n")
    (proj.root / "data").mkdir()
    (proj.root / ".hidden/.git").mkdir(parents=True)
    lines = unlisted(proj.hook("session_status.py", {}).stdout)
    assert len(lines) == 1, lines
    assert lines[0].startswith("Unlisted repo svc-new/:")
    assert "ask the user whether to add it to the config" in lines[0]
    assert "add svc-new to layout.keep_in_project_dir" in lines[0]
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "layout": {"keep_in_project_dir": ["svc-new"]}})
    assert unlisted(proj.hook("session_status.py", {}).stdout) == []


def test_session_status_monorepo_part_is_not_unlisted(project):
    git_repo(project.root / "mono", {"api/app.py": "x\n"})
    project.config(components=["core", "tasks", "session-status"],
                   repos=[{**TWO_REPOS[0], "name": "mono-api", "alias": "api", "path": "mono/api"}])
    project.angon("render")
    assert unlisted(project.hook("session_status.py", {}).stdout) == []


def test_session_status_newest_handoff_by_mtime(proj):
    proj.tasks("new", "--type", "feature", "--slug", "y", "--repos", "svc-web")
    d = proj.root / "tasks/0001_y"
    (d / "handoff_2026-10-09.md").write_text("a")
    (d / "handoff_2026-10-01.md").write_text("b")
    os.utime(d / "handoff_2026-10-09.md", (1000, 1000))
    os.utime(d / "handoff_2026-10-01.md", (2000, 2000))
    assert "newest handoff tasks/0001_y/handoff_2026-10-01.md" in proj.hook("session_status.py", {}).stdout


def test_session_status_trunk_repo(project):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    hub = git_repo(project.root / "svc-docs", {"README.md": "docs\n"})
    project.config(components=["core", "tasks", "session-status"], repos=[
        TWO_REPOS[0], {"name": "svc-docs", "alias": "docs", "path": "svc-docs", "workflow": "trunk",
                       "test_command": None}])
    project.angon("render")
    project.tasks("new", "--slug", "t", "--repos", "docs")
    (hub / "README.md").write_text("changed\n")
    out = project.hook("session_status.py", {}).stdout
    assert "svc-docs: main, 1 uncommitted change(s) (trunk repo" in out and "expects branch" not in out


def test_session_status_detects_stale_config(proj):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "language": "Polish"})
    out = proj.hook("session_status.py", {}).stdout
    assert "angon.config.json changed since the last render" in out


def test_tmp_guard_project_under_tmp_bash(proj):
    # pytest's tmp_path lives under /tmp: commands on project paths must still pass
    proc = proj.hook("tmp_guard.py", {"tool_name": "Bash",
                                      "tool_input": {"command": f"ls {proj.root}/tasks && echo x > /tmp/y"}})
    assert proc.returncode == 2
    proc = proj.hook("tmp_guard.py", {"tool_name": "Bash", "tool_input": {"command": f"ls {proj.root}/tasks"}})
    assert proc.returncode == 0


# ---------------------------------------------------------------- tooling guard + local overlay

@pytest.mark.parametrize("row", TOOLING_GUARD_ROWS, ids=lambda row: row.id)
def test_tooling_guard(proj, row):
    proc = check_row(proj, "tooling_guard.py", guard_event(proj.root, row), row.expect, "angon_local/")
    if row.expect == "block":
        assert '"editable": true' in proc.stderr
        assert "angon.py upgrade" in proc.stderr  # updating angon_tooling itself (#0244 follow-up)


def test_tooling_guard_symlink_in_a_scratch_copy(proj):
    # removing the link itself is fine; writing through it reaches the instance
    copy = proj.root / "tasks/0100_x/tmp/p"
    copy.mkdir(parents=True)
    (copy / "angon_tooling").symlink_to(proj.root / "angon_tooling")
    rm = {"tool_name": "Bash", "cwd": str(proj.root), "tool_input": {"command": "rm tasks/0100_x/tmp/p/angon_tooling"}}
    assert proj.hook("tooling_guard.py", rm).returncode == 0
    edit = {"tool_name": "Edit", "cwd": str(proj.root),
            "tool_input": {"file_path": str(copy / "angon_tooling/README.md")}}
    assert proj.hook("tooling_guard.py", edit).returncode == 2


def test_tooling_guard_editable_fork(proj):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "tooling": {"editable": True}})
    proc = proj.hook("tooling_guard.py", {"tool_name": "Edit", "cwd": str(proj.root),
                                          "tool_input": {"file_path": str(proj.root / "angon_tooling/README.md")}})
    assert proc.returncode == 0


def test_local_overlay_overrides_and_extends(project):
    from conftest import TWO_REPOS, git_repo
    git_repo(project.root / "svc-api")
    git_repo(project.root / "svc-web")
    local = project.root / "angon_local"
    (local / "stacks").mkdir(parents=True)
    (local / "stacks/fastapi.md").write_text("---\ndescription: local fastapi\ntech_tokens: fastapi\n---\n"
                                               "## Rules\n- LOCAL FASTAPI RULE\n## Knowledge\n- local\n")
    (local / "stacks/team.md").write_text("---\ndescription: team conventions\n---\n## Rules\n- TEAM RULE\n")
    skill = local / "components/tasks/skills/angon-new-task/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: angon-new-task\ndescription: local version\n---\n# local new-task {{base_branch}}\n")
    mod = local / "components/team"
    (mod / "skills/angon-team-release").mkdir(parents=True)
    (mod / "component.json").write_text(json.dumps({"description": "team release flow", "requires": ["tasks"],
                                                 "skills": {"angon-team-release": "cut a release"}}))
    (mod / "skills/angon-team-release/SKILL.md").write_text("---\nname: angon-team-release\ndescription: x\n---\nrelease\n")
    (mod / "claude.md").write_text("## Team\nTeam fragment.\n")
    repos = [dict(r) for r in TWO_REPOS]
    repos[0]["stacks"] = ["python-uv", "fastapi", "team"]
    project.config(components=["core", "tasks", "specialists", "team"], repos=repos)
    out = project.angon("render").stdout
    assert ".claude/skills/angon-team-release/SKILL.md" in out
    assert "# local new-task main" in project.read(".claude/skills/angon-new-task/SKILL.md")
    assert project.exists(".claude/skills/angon-plan-tasks/SKILL.md")  # untouched upstream files stay
    rule = project.read(".claude/rules/angon-repo-api.md")
    assert "LOCAL FASTAPI RULE" in rule and "TEAM RULE" in rule and "### python-uv" in rule
    claude = project.read("CLAUDE.md")
    assert "Team fragment." in claude and "| `/angon-team-release` | cut a release |" in claude
    m1 = json.loads(project.read(".claude/angon/manifest.json"))["local_overlay_sha256"]
    (local / "stacks/team.md").write_text("---\ndescription: t\n---\n## Rules\n- TEAM RULE 2\n")
    project.angon("render")
    assert json.loads(project.read(".claude/angon/manifest.json"))["local_overlay_sha256"] != m1
    d = json.loads(project.angon("discover").stdout)
    assert d["local_overlay"] == "angon_local" and "team" in d["available_components"]


def test_session_status_reports_spec_drift_and_active_changes(project):
    git_repo(project.root / "svc-api", {"openspec/changes/add-login/proposal.md": "p\n"})
    git_repo(project.root / "svc-web", {"app.js": "x\n"})
    project.config(components=["core", "session-status"], repos=TWO_REPOS)
    project.angon("render")
    out = project.hook("session_status.py", {}).stdout
    assert "api: has openspec files but the config says spec none" in out and "web:" not in out.split("Specs:")[1]
    project.config(components=["core", "session-status"], repos=[{**TWO_REPOS[0], "spec": "openspec"},
                                                              {**TWO_REPOS[1], "spec": "speckit"}])
    out = project.hook("session_status.py", {}).stdout
    assert "api: OpenSpec, active change(s): add-login" in out
    assert "web: the config says spec speckit, but the repo has no speckit files" in out


def fake_claude(proj, version):
    """PATH holding only a `claude` that reports `version` (None: no claude at all), plus the system dirs."""
    bin_dir = proj.root / "notes" / f"bin_{version}"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if version:
        script = bin_dir / "claude"
        script.write_text(f'#!/bin/sh\necho "{version} (Claude Code)"\n')
        script.chmod(0o755)
    return {"PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"}


@pytest.mark.parametrize("version,warned", [("2.1.400", False), ("2.2.0", True), ("2.0.9", True), (None, False)])
def test_session_status_claude_code_version(proj, version, warned):
    out = proj.hook("session_status.py", {}, env=fake_claude(proj, version)).stdout
    lines = [ln for ln in out.splitlines() if "Claude Code" in ln]
    if warned:
        assert lines == [f"Claude Code {version} is outside the tested range 2.1–2.1: hooks may misbehave; "
                         "mention it to the user."]
    else:
        assert lines == []


# ---------------------------------------------------------------- report capture (tasks component, ADR 0018)

def test_report_capture_is_registered_and_runs_in_the_instance(proj):
    hooks = json.loads(proj.read(".claude/settings.json"))["hooks"]["SubagentStop"]
    assert any("report_capture.py" in h["command"] for e in hooks for h in e["hooks"])
    proj.tasks("new", "--slug", "x", "--type", "feature", "--repos", "api")
    proc = proj.hook("report_capture.py", {"agent_type": "angon-api-specialist", "agent_id": "a1",
                                           "last_assistant_message": "## Tests\n- ok\n"})
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    report = next((proj.root / "tasks").glob("0001_*/reports/api_1.md")).read_text()
    assert "- branch: feature/x\n" in report and report.endswith("---\n## Tests\n- ok\n")


# ---------------------------------------------------------------- guards fail closed (task #0110)

@pytest.mark.parametrize("hook,name", [("tooling_guard.py", "tooling-guard"), ("env_guard.py", "env-guard"),
                                       ("git_guard.py", "git-guard"), ("tmp_guard.py", "tmp-guard"),
                                       ("worktree_guard.py", "worktree-guard"), ("owner_guard.py", "owner-guard")])
def test_guard_crash_blocks(proj, hook, name):
    proc = proj.hook(hook, [])  # valid JSON that is not an event: the guard crashes on event.get
    assert proc.returncode == 2, proc.stderr
    assert f"{name}: crashed (AttributeError: " in proc.stderr
    assert "blocked to be safe" in proc.stderr and "`! <command>`" in proc.stderr


def test_git_guard_blocks_when_git_times_out(proj, monkeypatch):
    from angon.guards import git as guard

    def hang(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
    monkeypatch.setattr(guard.subprocess, "run", hang)
    with pytest.raises(guard.Blocked, match="did not answer"):
        guard.check("git -C svc-api commit -m x", str(proj.root), {}, str(proj.root))
