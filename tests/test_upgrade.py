"""`angon.py upgrade` (task #0244) on a fake tooling repo: a git upstream with release tags and a stub angon.py that
logs which version ran which command."""
import json
import sys

import pytest

from conftest import ANGON, git_repo, run

from angon.upgrade import crossed_migrations, newest_tag, upgrade

STUB = """import os, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
project = Path(sys.argv[sys.argv.index("--project-dir") + 1])
cmd = sys.argv[-1]
with open(project / "calls.log", "a") as f:
    f.write((root / "VERSION").read_text().strip() + " " + cmd + "\\n")
sys.exit(1 if os.environ.get("FAKE_" + cmd.upper() + "_FAIL") else 0)
"""

CHANGELOG = """# Changelog

## [Unreleased]

## [0.10.0] - 2026-12-01
### Migration from 0.9.0
- edit the config

## [0.9.0] - 2026-11-30
- no migration

## [0.2.0] - 2026-11-29
### Migration from 0.1.0
- move a file

## [0.1.0] - 2026-11-28
### Migration from 0.0.9
- never shown
"""


def git(path, *args):
    return run(["git", "-C", str(path), *args]).stdout.strip()


def release(upstream, version):
    (upstream / "VERSION").write_text(version + "\n")
    git(upstream, "add", "-A")
    git(upstream, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", version)
    git(upstream, "tag", "v" + version)


@pytest.fixture
def fake(tmp_path):
    """(project_dir, tooling): tooling cloned from an upstream with v0.1.0 v0.2.0 v0.9.0 v1.0.0-rc1 nightly, detached
    at v0.1.0; v0.10.0 is tagged upstream after the clone, so only a fetch finds it."""
    upstream = git_repo(tmp_path / "upstream", {"VERSION": "0.1.0\n", "CHANGELOG.md": CHANGELOG,
                                                 "scripts/angon.py": STUB})
    git(upstream, "tag", "v0.1.0")
    for version in ("0.2.0", "0.9.0"):
        release(upstream, version)
    git(upstream, "tag", "v1.0.0-rc1")
    git(upstream, "tag", "nightly")
    project = tmp_path / "project"
    project.mkdir()
    tooling = project / "angon_tooling"
    run(["git", "clone", "-q", str(upstream), str(tooling)])
    git(tooling, "-c", "advice.detachedHead=false", "checkout", "-q", "v0.1.0")
    release(upstream, "0.10.0")
    return project, tooling


def head_tag(tooling):
    return git(tooling, "describe", "--tags", "--exact-match")


def calls(project):
    log = project / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def test_newest_tag_sorts_by_number_and_ignores_other_tags():
    assert newest_tag(["v0.9.0", "v0.10.0", "v0.2.0", "v1.0.0-rc1", "nightly"]) == "v0.10.0"
    assert newest_tag(["nightly"]) is None


def test_crossed_migrations_names_the_sections_between_old_and_new():
    assert crossed_migrations(CHANGELOG, "0.1.0", "0.10.0") == ["0.10.0", "0.2.0"]
    assert crossed_migrations(CHANGELOG, "0.2.0", "0.9.0") == []


def test_a_dirty_checkout_is_refused(fake, capfd):
    project, tooling = fake
    (tooling / "VERSION").write_text("changed\n")
    with pytest.raises(SystemExit):
        upgrade(tooling, project, None)
    assert "uncommitted changes" in capfd.readouterr().err
    assert head_tag(tooling) == "v0.1.0" and calls(project) == []


def test_not_a_git_checkout_is_refused(tmp_path, capfd):
    tooling = tmp_path / "angon_tooling"
    tooling.mkdir()
    with pytest.raises(SystemExit):
        upgrade(tooling, tmp_path, None)
    assert 'README "Updating"' in capfd.readouterr().err


def test_default_ref_is_the_newest_fetched_tag_and_the_new_code_renders(fake, capfd):
    project, tooling = fake
    assert upgrade(tooling, project, None) == 0
    out = capfd.readouterr().out
    assert head_tag(tooling) == "v0.10.0"
    assert calls(project) == ["0.10.0 render", "0.10.0 doctor"]
    assert "angon_tooling: v0.1.0 → v0.10.0" in out
    assert 'CHANGELOG.md [0.2.0] "Migration from' in out and 'CHANGELOG.md [0.10.0] "Migration from' in out
    assert "[0.1.0]" not in out
    assert out.strip().splitlines()[-1].startswith("restart the Claude Code session")


def test_explicit_ref_to_a_tag_fetched_by_the_upgrade(fake):
    project, tooling = fake
    upgrade(tooling, project, "v0.2.0")
    assert head_tag(tooling) == "v0.2.0" and calls(project) == ["0.2.0 render", "0.2.0 doctor"]
    upgrade(tooling, project, "v0.10.0")
    assert head_tag(tooling) == "v0.10.0"


def test_a_branch_ref_is_refused_naming_the_newest_tag(fake, capfd):
    """Task #0254: `fetch --tags` does not move local branches, so `--ref main` would check out a stale local main."""
    project, tooling = fake
    with pytest.raises(SystemExit):
        upgrade(tooling, project, "main")
    err = capfd.readouterr().err
    assert "'main' is not a release tag" in err and "branches are not upgrade targets" in err
    assert "newest: v0.10.0" in err
    assert head_tag(tooling) == "v0.1.0" and calls(project) == []


def test_a_prerelease_tag_is_valid_with_an_explicit_ref(fake, capfd):
    project, tooling = fake
    assert upgrade(tooling, project, "v1.0.0-rc1") == 0
    assert "angon_tooling: v0.1.0 → v1.0.0-rc1" in capfd.readouterr().out
    assert git(tooling, "rev-parse", "HEAD") == git(tooling, "rev-parse", "v1.0.0-rc1^{commit}")


def test_an_experimental_tag_is_never_the_default_target(tmp_path):
    """Task #0288: stable `vX.Y.Z` is the default; `vX.Y.Z-exp.N` only with an explicit --ref."""
    upstream = git_repo(tmp_path / "upstream", {"VERSION": "0.14.1\n", "CHANGELOG.md": CHANGELOG,
                                                 "scripts/angon.py": STUB})
    git(upstream, "tag", "v0.14.1")
    release(upstream, "0.15.0-exp.1")
    project = tmp_path / "project"
    project.mkdir()
    tooling = project / "angon_tooling"
    run(["git", "clone", "-q", str(upstream), str(tooling)])
    assert upgrade(tooling, project, None) == 0
    assert head_tag(tooling) == "v0.14.1"
    assert upgrade(tooling, project, "v0.15.0-exp.1") == 0
    assert head_tag(tooling) == "v0.15.0-exp.1"


def test_a_tag_moved_on_the_remote_is_fetched_and_checked_out(fake):
    """Task #0288: a re-pointed tag on a bare remote updates the local tag instead of failing the fetch."""
    project, tooling = fake
    upstream, bare = tooling.parents[1] / "upstream", tooling.parents[1] / "bare.git"
    run(["git", "clone", "-q", "--bare", str(upstream), str(bare)])
    git(tooling, "remote", "set-url", "origin", str(bare))
    git(tooling, "fetch", "-q", "--tags")
    (upstream / "fix.txt").write_text("fix\n")
    git(upstream, "add", "-A")
    git(upstream, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fix")
    git(upstream, "tag", "-f", "v0.10.0")
    run(["git", "-C", str(upstream), "push", "-q", "--force", str(bare), "refs/tags/v0.10.0"])
    assert upgrade(tooling, project, None) == 0
    assert git(tooling, "rev-parse", "HEAD") == git(upstream, "rev-parse", "HEAD")
    assert (tooling / "fix.txt").exists()


def test_a_moved_tag_at_head_names_the_commit_change(fake, capfd):
    """Task #0295: the checked-out tag moved upstream: not "already at", the old and new commit are named."""
    project, tooling = fake
    upstream, bare = tooling.parents[1] / "upstream", tooling.parents[1] / "bare.git"
    run(["git", "clone", "-q", "--bare", str(upstream), str(bare)])
    git(tooling, "remote", "set-url", "origin", str(bare))
    old = git(tooling, "rev-parse", "--short", "HEAD")
    (upstream / "fix.txt").write_text("fix\n")
    git(upstream, "add", "-A")
    git(upstream, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fix")
    git(upstream, "tag", "-f", "v0.1.0")
    run(["git", "-C", str(upstream), "push", "-q", "--force", str(bare), "refs/tags/v0.1.0"])
    assert upgrade(tooling, project, "v0.1.0") == 0
    new = git(tooling, "rev-parse", "--short", "HEAD")
    out = capfd.readouterr().out
    assert old != new and f"angon_tooling: v0.1.0 (tag moved: {old} → {new})" in out and "already at" not in out
    assert [c.split()[1] for c in calls(project)] == ["render", "doctor"]


def test_from_a_branch_ends_detached_with_a_note(fake, capfd):
    project, tooling = fake
    git(tooling, "checkout", "-q", "main")
    upgrade(tooling, project, None)
    assert "note: was on branch main; now detached at v0.10.0 (back: git -C angon_tooling switch main)" \
        in capfd.readouterr().out


def test_already_at_the_target_still_renders(fake, capfd):
    project, tooling = fake
    upgrade(tooling, project, "v0.1.0")
    assert "angon_tooling: already at v0.1.0" in capfd.readouterr().out
    assert calls(project) == ["0.1.0 render", "0.1.0 doctor"]


def manifest(project, version):
    path = project / ".claude/angon/manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"tooling_version": version, "components": []}))


def test_migrations_count_from_the_instance_manifest(fake, capfd):
    """Task #0296: the tooling was checked out to the target by hand after a render by 0.1.0: already at, and the
    notes from the manifest's tooling_version."""
    project, tooling = fake
    manifest(project, "0.1.0")
    git(tooling, "-c", "advice.detachedHead=false", "checkout", "-q", "v0.2.0")
    upgrade(tooling, project, "v0.2.0")
    out = capfd.readouterr().out
    assert "angon_tooling: already at v0.2.0" in out
    assert 'read CHANGELOG.md [0.2.0] "Migration from ..." before going on' in out and "[0.10.0]" not in out


def test_migrations_from_the_manifest_also_on_a_real_upgrade(fake, capfd):
    project, tooling = fake
    manifest(project, "0.9.0")  # the checkout (v0.1.0) is older than the rendered instance
    upgrade(tooling, project, None)
    out = capfd.readouterr().out
    assert "[0.10.0]" in out and "[0.2.0]" not in out


def test_a_moved_tag_render_failure_points_back_to_the_old_commit(fake, capfd, monkeypatch):
    project, tooling = fake
    upstream, bare = tooling.parents[1] / "upstream", tooling.parents[1] / "bare.git"
    run(["git", "clone", "-q", "--bare", str(upstream), str(bare)])
    git(tooling, "remote", "set-url", "origin", str(bare))
    old = git(tooling, "rev-parse", "--short", "HEAD")
    git(upstream, "tag", "-f", "v0.1.0", "v0.2.0")
    run(["git", "-C", str(upstream), "push", "-q", "--force", str(bare), "refs/tags/v0.1.0"])
    monkeypatch.setenv("FAKE_RENDER_FAIL", "1")
    assert upgrade(tooling, project, "v0.1.0") == 1
    assert f"back: git -C angon_tooling checkout {old})" in capfd.readouterr().out


def test_downgrade_is_allowed_with_a_note(fake, capfd):
    project, tooling = fake
    upgrade(tooling, project, "v0.10.0")
    capfd.readouterr()
    upgrade(tooling, project, "v0.1.0")
    out = capfd.readouterr().out
    assert head_tag(tooling) == "v0.1.0"
    assert "note: 0.1.0 is older than 0.10.0 (downgrade)" in out and "Migration from" not in out


def test_a_failed_render_stops_before_doctor(fake, capfd, monkeypatch):
    project, tooling = fake
    monkeypatch.setenv("FAKE_RENDER_FAIL", "1")
    assert upgrade(tooling, project, None) == 1
    assert calls(project) == ["0.10.0 render"]
    assert "back: git -C angon_tooling checkout v0.1.0" in capfd.readouterr().out


def test_doctor_problems_give_its_exit_code_and_the_restart_line(fake, capfd, monkeypatch):
    project, tooling = fake
    monkeypatch.setenv("FAKE_DOCTOR_FAIL", "1")
    assert upgrade(tooling, project, None) == 1
    assert "restart the Claude Code session" in capfd.readouterr().out


def test_a_pending_draft_is_not_applied(fake, capfd):
    project, tooling = fake
    draft = project / "notes" / "angon.config.draft.json"
    draft.parent.mkdir()
    draft.write_text("{}")
    upgrade(tooling, project, None)
    assert "note: a config draft is pending; it was not applied" in capfd.readouterr().out
    assert draft.read_text() == "{}"


def test_cli_has_the_upgrade_command():
    out = run([sys.executable, str(ANGON), "upgrade", "--help"]).stdout
    assert "--ref" in out
