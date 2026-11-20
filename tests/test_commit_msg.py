"""The git commit-msg hook render installs (ADR 0006): the commit subject follows conventions.commit_format."""
import importlib.util
import json
import stat
import subprocess

import pytest

from conftest import ANGON, run
from test_pre_push import GIT_ENV, git, l2_project

HOOK = ".git/hooks/commit-msg"
BLOCKED = "angon commit-msg: blocked"


def load_angon():
    spec = importlib.util.spec_from_file_location("angon_commit_msg", ANGON)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


angon = load_angon()


@pytest.fixture
def cm(tmp_path):
    return l2_project(tmp_path)[0]


def head(repo):
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def try_commit(repo, *args):
    (repo / "f.txt").write_text(repo.joinpath("f.txt").read_text() + "x\n" if (repo / "f.txt").exists() else "x\n")
    git(repo, "add", "f.txt")
    return git(repo, "commit", "-q", *args, check=False)


def set_format(project, fmt):
    cfg = json.loads(project.read(".claude/angon.config.json"))
    project.config(**{**cfg, "conventions": {"commit_format": fmt}})
    project.angon("render")


SUBJECTS = ["[0024] Add hook", "[12]x", "feat: x", "feat(api)!: x", "fix(): y", "ABC-12: x", "ABC-12 x", "AB-x",
            "[ABC-1] x", "#12: x", "#12 x", "# 12 x", "chore x", "x"]


@pytest.mark.parametrize("name", list(angon.COMMIT_PATTERNS))
def test_patterns_are_posix_ere(tmp_path, name):
    """grep -E (the hook) and Python re (discover) agree on every pattern."""
    import re
    rx = angon.COMMIT_PATTERNS[name][0]
    for subject in SUBJECTS:
        grep = subprocess.run(["grep", "-Eq", "--", rx], input=subject + "\n", text=True).returncode == 0
        assert grep == bool(re.match(rx, subject)), (rx, subject)


HOOK_SUBJECTS = {"conventional": "feat(api): x", "ticket-prefix": "ABC-12: x", "bracket-ticket": "[ABC-12] x",
                 "hash-id": "#12: fix login", "bracket-id": "[12] x"}


def test_every_pattern_has_a_hook_subject():
    assert set(HOOK_SUBJECTS) == set(angon.COMMIT_PATTERNS)


@pytest.mark.parametrize("name", list(angon.COMMIT_PATTERNS))
def test_rendered_hook_accepts_matching_subject_per_pattern(tmp_path, name):
    """The rendered hook itself (not only the regex) on a message file, for every known format."""
    hook = tmp_path / "commit-msg"
    cfg = {"conventions": {"commit_format": angon.COMMIT_PATTERNS[name][1]}}
    hook.write_text(angon.git_hook_text("commit-msg", cfg, tmp_path))
    msg = tmp_path / "msg"
    msg.write_text(f"{HOOK_SUBJECTS[name]}\n\nBody.\n")
    proc = run(["sh", str(hook), str(msg)], env=GIT_ENV, check=False)
    assert proc.returncode == 0, proc.stderr
    msg.write_text("x\n")
    proc = run(["sh", str(hook), str(msg)], env=GIT_ENV, check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr


def test_hash_id_commit_end_to_end(cm):
    set_format(cm, "#{task_id}: {short description}")
    api = cm.root / "svc-api"
    proc = try_commit(api, "-m", "#12: fix login")
    assert proc.returncode == 0, proc.stderr
    assert git(api, "log", "-1", "--format=%s").stdout.strip() == "#12: fix login"


def test_commit_pattern_of_format():
    for rx, fmt in angon.COMMIT_PATTERNS.values():
        assert angon.commit_pattern(fmt) == rx
    assert angon.commit_pattern(angon.DEFAULT_COMMIT_FORMAT) == r"^\[[0-9]+\] "
    assert angon.commit_pattern("{whatever} custom") == ""


def test_render_installs_commit_msg_with_pattern(cm):
    for repo in ("svc-api", "svc-web"):
        hook = cm.root / repo / HOOK
        text = hook.read_text()
        assert "# angon-commit-msg:" in text and "@SUBJECT_RE@" not in text and "@COMMIT_FORMAT@" not in text
        assert r"^\[[0-9]+\] " in text and "[{task_id}] {short description}" in text
        assert hook.stat().st_mode & stat.S_IXUSR
    assert not cm.exists(f"svc-trunk/{HOOK}")


def test_render_rewrites_hook_when_format_changes(cm):
    set_format(cm, "{type}: {short description}")
    text = cm.read(f"svc-api/{HOOK}")
    assert "(feat|fix" in text and r"^\[[0-9]+\] " not in text


@pytest.mark.parametrize("how", ["-m", "-F"])
def test_matching_subject_passes(cm, tmp_path, how):
    api = cm.root / "svc-api"
    if how == "-m":
        proc = try_commit(api, "-m", "[0024] Add hook\n\nBody.")
    else:
        msg = tmp_path / "msg.txt"
        msg.write_text("# a comment line\n\n[0024] Add hook\n\nBody.\n")
        proc = try_commit(api, "--cleanup=strip", "-F", str(msg))
    assert proc.returncode == 0, proc.stderr
    assert git(api, "log", "-1", "--format=%s").stdout.strip() == "[0024] Add hook"


@pytest.mark.parametrize("subject", ["Add hook", "[abc] Add hook", "0024 Add hook", " [0024] Add hook"])
def test_non_matching_subject_is_blocked(cm, subject):
    api = cm.root / "svc-api"
    before = head(api)
    proc = try_commit(api, "-m", subject)
    assert proc.returncode != 0
    assert BLOCKED in proc.stderr and "[{task_id}] {short description}" in proc.stderr
    assert "--no-verify" in proc.stderr
    assert head(api) == before


def test_amend_is_checked(cm):
    api = cm.root / "svc-api"
    before = head(api)
    proc = git(api, "commit", "-q", "--amend", "-m", "bad subject", check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr and head(api) == before


def test_format_without_pattern_is_not_checked(cm):
    set_format(cm, "{component}/{short description}")
    assert cm.exists(f"svc-api/{HOOK}")
    proc = try_commit(cm.root / "svc-api", "-m", "anything goes")
    assert proc.returncode == 0, proc.stderr


def test_no_verify_skips_the_hook(cm):
    """The way out for a human: git does not run commit-msg with --no-verify (L1 blocks it for the agent)."""
    proc = try_commit(cm.root / "svc-api", "--no-verify", "-m", "bad subject")
    assert proc.returncode == 0, proc.stderr


def test_git_generated_subjects_pass(cm):
    """Subjects git writes itself: merge, revert, fixup/squash/amend."""
    api = cm.root / "svc-api"
    git(api, "checkout", "-qb", "side")
    assert try_commit(api, "-m", "[1] side work").returncode == 0
    git(api, "checkout", "-q", "feature/x")
    (api / "g.txt").write_text("g\n")
    git(api, "add", "g.txt")
    git(api, "commit", "-qm", "[1] other work")
    git(api, "merge", "--no-ff", "--no-edit", "side")
    assert git(api, "log", "-1", "--format=%s").stdout.startswith("Merge branch 'side'")
    git(api, "revert", "--no-edit", "HEAD~1")
    assert git(api, "log", "-1", "--format=%s").stdout.startswith('Revert "')
    for kind in ("fixup", "squash"):
        proc = try_commit(api, f"--{kind}", "HEAD")
        assert proc.returncode == 0, proc.stderr
        assert git(api, "log", "-1", "--format=%s").stdout.startswith(f"{kind}! ")


def test_cherry_pick_is_a_documented_limit(cm):
    """Empirical (git 2.34, tasks/0024 logs/probe_sequencer_hooks.log): the sequencer (cherry-pick, revert) does not
    run commit-msg, so a picked subject is not checked. Whatever git does, the pick never fails for another reason."""
    api = cm.root / "svc-api"
    git(api, "checkout", "-qb", "side")
    assert try_commit(api, "--no-verify", "-m", "bad subject").returncode == 0
    picked = head(api)
    git(api, "checkout", "-q", "feature/x")
    proc = git(api, "cherry-pick", picked, check=False)
    assert proc.returncode == 0 or BLOCKED in proc.stderr


def test_existing_commit_msg_hook_is_chained(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    log = tmp_path / "hook.log"
    hooks = project.root / "svc-api/.git/hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "commit-msg").write_text(f'#!/bin/sh\necho "args: $*" >> {log}\ngrep -q ok "$1"\n')
    (hooks / "commit-msg").chmod(0o755)
    project.angon("render")
    api = project.root / "svc-api"
    assert try_commit(api, "-m", "[1] ok").returncode == 0
    assert "args: .git/COMMIT_EDITMSG" in log.read_text()
    logged = log.read_text()
    proc = try_commit(api, "-m", "bad ok")
    assert proc.returncode != 0 and BLOCKED in proc.stderr and log.read_text() == logged  # ours runs first
    proc = try_commit(api, "-m", "[1] no")
    assert proc.returncode != 0 and BLOCKED not in proc.stderr  # a failing original fails the commit


def test_hook_needs_no_python(cm):
    text = cm.read(f"svc-api/{HOOK}")
    assert text.startswith("#!/bin/sh\n") and "python" not in text
    proc = run(["sh", "-n", str(cm.root / "svc-api" / HOOK)], env=GIT_ENV)
    assert proc.returncode == 0
