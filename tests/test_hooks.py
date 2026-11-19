import json
import os
import subprocess

import pytest

from conftest import ALL_MODULES, TWO_REPOS, git_repo
from guard_variants import TMP_GUARD_ROWS, TOOLING_GUARD_ROWS, check_row, guard_event


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    git_repo(project.root / "svc-web", {"a.js": "x\n"})
    project.config(modules=ALL_MODULES, repos=TWO_REPOS, handoff={"warn_at_tokens": [400000, 200000]})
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
    assert "0001_y [in_progress]" in out
    assert "svc-api: feature/x, clean" in out
    assert "svc-web: main" in out and "expects branch feature/0001-y" in out
    assert "api: never mapped from code" in out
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


def test_session_status_newest_handoff_by_mtime(proj):
    proj.tasks("new", "--type", "feature", "--slug", "y", "--repos", "svc-web")
    d = proj.root / "tasks/0001_y"
    (d / "handoff_2026-10-09.md").write_text("a")
    (d / "handoff_2026-10-01.md").write_text("b")
    os.utime(d / "handoff_2026-10-09.md", (1000, 1000))
    os.utime(d / "handoff_2026-10-01.md", (2000, 2000))
    assert "newest handoff tasks/0001_y/handoff_2026-10-01.md" in proj.hook("session_status.py", {}).stdout


def test_session_status_trunk_repo_and_hub_map(project):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    hub = git_repo(project.root / "svc-docs", {"README.md": "docs\n", ".gitignore": "tasks/\nnotes/\n"})
    project.config(modules=["core", "tasks", "maps", "session-status"], repos=[
        TWO_REPOS[0], {"name": "svc-docs", "alias": "docs", "path": "svc-docs", "workflow": "trunk",
                       "test_command": None}],
        layout={"home": "docs", "tracked": ["docs"], "status_page": "docs/project/status.md"})
    project.angon("render")
    commit = lambda msg: subprocess.run(["git", "-C", str(hub), "-c", "user.email=t@t", "-c", "user.name=t",
                                         "commit", "-qam" if msg == "readme" else "-qm", msg], check=True)
    subprocess.run(["git", "-C", str(hub), "add", "docs"], check=True)
    commit("maps seeded")
    head = subprocess.run(["git", "-C", str(hub), "rev-parse", "--short", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    m = hub / "docs/repos/docs.md"
    m.write_text(m.read_text().replace("Mapped at commit: -", f"Mapped at commit: {head}"))
    project.tasks("new", "--slug", "t", "--repos", "docs")  # rewrites the tracked status page
    subprocess.run(["git", "-C", str(hub), "add", "docs"], check=True)
    commit("map + status")  # only map/status commits since the mapped one -> not stale
    (hub / "README.md").write_text("changed\n")
    out = project.hook("session_status.py", {}).stdout
    assert "  - docs: map at" not in out and "  - docs: never mapped" not in out
    assert "svc-docs: main, 1 uncommitted change(s) (trunk repo" in out and "expects branch" not in out
    commit("readme")  # content edit of an existing page in the hub: not structure
    assert "  - docs: map at" not in project.hook("session_status.py", {}).stdout
    (hub / "guide.md").write_text("new page\n")
    subprocess.run(["git", "-C", str(hub), "add", "guide.md"], check=True)
    commit("new page")
    out = project.hook("session_status.py", {}).stdout
    assert f"  - docs: map at {head}" in out and "(1 file(s) changed since: guide.md)" in out


def test_session_status_map_lag_ignores_merges_releases_and_flags_unmerged(project):
    repo = git_repo(project.root / "svc-api", {"app.py": "x\n", "pyproject.toml": 'name = "a"\nversion = "0.1.0"\n'})
    project.config(modules=["core", "maps", "session-status"], repos=[TWO_REPOS[0]])
    project.angon("render")
    g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                                  check=True, capture_output=True, text=True).stdout.strip()
    g("checkout", "-qb", "feature/x")
    (repo / "app.py").write_text("y\n")
    g("commit", "-qam", "feature")
    mapped = g("rev-parse", "--short", "HEAD")
    map_file = project.root / "docs/repos/api.md"
    map_file.write_text(map_file.read_text().replace("Mapped at commit: -", f"Mapped at commit: `{mapped}`"))
    g("checkout", "-q", "main")
    status = lambda: project.hook("session_status.py", {}).stdout
    assert "unmerged branch?" in status()  # the map describes code main does not have
    g("merge", "-q", "--no-ff", "-m", "merge PR", "feature/x")
    assert "  - api: map at" not in status() and "never mapped" not in status()  # backticks parsed; merge only
    (repo / "pyproject.toml").write_text('name = "a"\nversion = "0.2.0"\n')
    (repo / "uv.lock").write_text("lock\n")
    g("add", "-A")
    g("commit", "-qm", "release 0.2.0")
    assert "  - api: map at" not in status()  # release-only
    (repo / "app.py").write_text("z\n")
    g("commit", "-qam", "code")
    assert f"  - api: map at {mapped}" in status() and "(1 file(s) changed since: app.py)" in status()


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
    (local / "profiles").mkdir(parents=True)
    (local / "profiles/fastapi.md").write_text("---\ndescription: local fastapi\nstack_tokens: fastapi\n---\n"
                                               "## Rules\n- LOCAL FASTAPI RULE\n## Knowledge\n- local\n")
    (local / "profiles/team.md").write_text("---\ndescription: team conventions\n---\n## Rules\n- TEAM RULE\n")
    skill = local / "modules/tasks/skills/angon-new-task/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: angon-new-task\ndescription: local version\n---\n# local new-task {{base_branch}}\n")
    mod = local / "modules/team"
    (mod / "skills/angon-team-release").mkdir(parents=True)
    (mod / "module.json").write_text(json.dumps({"description": "team release flow", "requires": ["tasks"],
                                                 "skills": {"angon-team-release": "cut a release"}}))
    (mod / "skills/angon-team-release/SKILL.md").write_text("---\nname: angon-team-release\ndescription: x\n---\nrelease\n")
    (mod / "claude.md").write_text("## Team\nTeam fragment.\n")
    repos = [dict(r) for r in TWO_REPOS]
    repos[0]["profiles"] = ["python-uv", "fastapi", "team"]
    project.config(modules=["core", "tasks", "specialists", "team"], repos=repos)
    out = project.angon("render").stdout
    assert ".claude/skills/angon-team-release/SKILL.md" in out
    assert "# local new-task main" in project.read(".claude/skills/angon-new-task/SKILL.md")
    assert project.exists(".claude/skills/angon-plan-tasks/SKILL.md")  # untouched upstream files stay
    rule = project.read(".claude/rules/angon-repo-api.md")
    assert "LOCAL FASTAPI RULE" in rule and "TEAM RULE" in rule and "### python-uv" in rule
    claude = project.read("CLAUDE.md")
    assert "Team fragment." in claude and "| `/angon-team-release` | cut a release |" in claude
    m1 = json.loads(project.read(".claude/angon/manifest.json"))["local_overlay_sha256"]
    (local / "profiles/team.md").write_text("---\ndescription: t\n---\n## Rules\n- TEAM RULE 2\n")
    project.angon("render")
    assert json.loads(project.read(".claude/angon/manifest.json"))["local_overlay_sha256"] != m1
    d = json.loads(project.angon("discover").stdout)
    assert d["local_overlay"] == "angon_local" and "team" in d["available_modules"]


def test_session_status_reports_spec_drift_and_active_changes(project):
    git_repo(project.root / "svc-api", {"openspec/changes/add-login/proposal.md": "p\n"})
    git_repo(project.root / "svc-web", {"app.js": "x\n"})
    project.config(modules=["core", "session-status"], repos=TWO_REPOS)
    project.angon("render")
    out = project.hook("session_status.py", {}).stdout
    assert "api: has openspec files but the config says spec none" in out and "web:" not in out.split("Specs:")[1]
    project.config(modules=["core", "session-status"], repos=[{**TWO_REPOS[0], "spec": "openspec"},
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
