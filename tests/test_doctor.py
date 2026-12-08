"""`angon.py doctor` (task #0151): read-only diagnosis of an instance, one fix line per problem."""
import hashlib
import json
import os
import sys

import pytest

from conftest import Project, git_repo, run

REPO = {"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API", "tech": ["python"],
        "stacks": ["python-uv"], "test_command": "uv run pytest"}


def fake_claude(project, version):
    """PATH holding a `claude` that reports `version`, plus the system dirs."""
    bin_dir = project.root / "notes" / f"bin_{version}"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "claude"
    script.write_text(f'#!/bin/sh\necho "{version} (Claude Code)"\n')
    script.chmod(0o755)
    return {"PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"}


def doctor(project, version="2.1.400"):
    return run([sys.executable, str(project.root / "angon_tooling" / "scripts" / "angon.py"),
                "--project-dir", str(project.root), "doctor"], env=fake_claude(project, version), check=False)


@pytest.fixture
def healthy(tmp_path):
    project = Project(tmp_path)
    git_repo(tmp_path / "svc-api", {"a.txt": "x\n"})
    project.config(components=["core", "git-guard", "tasks"], repos=[REPO], conventions={"git": "commit"})
    project.angon("render")
    return project


def assert_one_finding(proc, text):
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert proc.stdout.startswith("angon doctor: 1 problem(s)"), proc.stdout
    assert text in proc.stdout
    assert proc.stdout.count("\n  fix: ") == 1


def test_healthy_instance_has_no_findings(healthy):
    proc = doctor(healthy)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "angon doctor: no problems found\n", "")


def test_doctor_writes_nothing(healthy):
    before = {p: p.stat().st_mtime_ns for p in healthy.root.rglob("*") if p.is_file() and "notes" not in p.parts}
    doctor(healthy, "2.2.0")
    after = {p: p.stat().st_mtime_ns for p in healthy.root.rglob("*") if p.is_file() and "notes" not in p.parts}
    assert before == after


def test_unsupported_claude_code_version(healthy):
    assert_one_finding(doctor(healthy, "2.2.0"), "Claude Code 2.2.0 is outside the tested range 2.1–2.1")


@pytest.mark.parametrize("change,text", [
    ({"schema_version": 2}, "the config is schema_version 2"),
    ({"no_such_key": 1}, "unknown config keys: no_such_key"),
])
def test_invalid_config_or_old_schema(healthy, change, text):
    path = healthy.root / ".claude/angon.config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **change}))
    proc = doctor(healthy)
    assert proc.returncode == 1 and text in proc.stdout
    assert "apply-config" in proc.stdout


@pytest.mark.parametrize("name", ["pre-push", "commit-msg", "pre-commit"])
def test_missing_git_hook(healthy, name):
    (healthy.root / "svc-api/.git/hooks" / name).unlink()
    assert_one_finding(doctor(healthy), f"svc-api: the git {name} hook is not installed")


def test_outdated_override(tmp_path):
    project = Project(tmp_path)
    rel = "components/core/rules/angon-tooling.md"
    local = tmp_path / "angon_local" / rel
    local.parent.mkdir(parents=True)
    local.write_text("# local copy\n")
    git_repo(tmp_path / "svc-api", {"a.txt": "x\n"})
    project.config(repos=[REPO], conventions={"git": "commit"})
    project.angon("render")
    manifest_path = tmp_path / ".claude/angon/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    assert rel in manifest["local_overrides"]
    manifest["local_overrides"][rel] = hashlib.sha256(b"the upstream file before").hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    assert_one_finding(doctor(project), f"angon_local/{rel} overrides an upstream file that changed")


def test_stale_instance(healthy):
    path = healthy.root / ".claude/angon.config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "project_description": "Changed."}))
    assert_one_finding(doctor(healthy), "angon.config.json changed since the last render")


def test_config_lacks_keys_this_version_asks_for(healthy):
    """After an update (W2): a key the new version asks for is missing; the stale fix points at init, not render."""
    path = healthy.root / ".claude/angon.config.json"
    cfg = json.loads(path.read_text())
    del cfg["language"]
    path.write_text(json.dumps(cfg))
    proc = doctor(healthy)
    assert proc.returncode == 1 and proc.stdout.startswith("angon doctor: 2 problem(s)"), proc.stdout
    assert "- the config lacks keys this angon version asks for: language, conventions.work_mode\n" in proc.stdout
    assert "`/angon-init` (or `python3 angon_tooling/scripts/angon.py init-step`)" in proc.stdout
    stale_fix = proc.stdout.split("the instance is stale")[1]
    assert "answer the missing config keys first" in stale_fix and "restart the Claude Code session" in stale_fix
    assert not (healthy.root / "notes/angon.config.draft.json").exists()


def test_stale_tooling_is_its_commit_in_a_checkout_and_its_version_in_an_archive(tmp_path):
    from angon.status import stale_reasons
    tooling = git_repo(tmp_path / "angon_tooling", {"VERSION": "0.11.0\n"})
    first = run(["git", "-C", str(tooling), "rev-parse", "--short", "HEAD"]).stdout.strip()
    checkout = {"tooling_root": str(tooling), "tooling_version": "0.11.0", "tooling_commit": first}
    assert stale_reasons(str(tmp_path), checkout) == []
    (tooling / "VERSION").write_text("0.11.1\n")
    run(["git", "-C", str(tooling), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "bump"])
    now = run(["git", "-C", str(tooling), "rev-parse", "--short", "HEAD"]).stdout.strip()
    assert stale_reasons(str(tmp_path), checkout) == [f"angon_tooling moved {first} → {now} (1 commit(s))"]
    archive = {"tooling_root": str(tooling), "tooling_version": "0.11.0", "tooling_commit": None}
    assert stale_reasons(str(tmp_path), archive) == ["angon_tooling 0.11.0 → 0.11.1"]


def test_stale_line_names_upgrade_only_for_a_git_checkout():
    """Follow-up of #0244: a git checkout of angon_tooling is updated with `angon.py upgrade`; an archive is not."""
    from angon.status import stale_line
    from angon.guards.tooling import UPGRADE_HINT
    checkout = stale_line({"tooling_commit": "abc1234"}, ["angon_tooling moved"])
    assert "angon.py render`, then restart the session." in checkout and UPGRADE_HINT in checkout
    assert "angon.py upgrade" in UPGRADE_HINT
    archive = stale_line({"tooling_commit": None, "tooling_version": "0.13.0"}, ["angon_tooling 0.13.0 → 0.14.0"])
    assert "upgrade" not in archive and archive.endswith("then restart the session.")
