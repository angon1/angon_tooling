"""The git commit-msg hook render installs (ADR 0006): the commit subject follows conventions.commit_format."""
import json
import stat
import subprocess

import pytest

from angon.config.base import COMMIT_PATTERNS, DEFAULT_COMMIT_FORMAT
from angon.render.githooks import commit_pattern, git_hook_text
from conftest import run
from test_pre_push import GIT_ENV, git, l2_project

HOOK = ".git/hooks/commit-msg"
BLOCKED = "angon commit-msg: blocked"


TASK_BRANCH = "feature/0001-x"


@pytest.fixture
def cm(tmp_path):
    """l2_project with svc-api on a task branch: the hook checks subjects only there (task #0154)."""
    project = l2_project(tmp_path)[0]
    git(project.root / "svc-api", "checkout", "-qb", TASK_BRANCH)
    return project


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


SUBJECTS = ["[0024] Add hook", "[3241-1] x", "#3241-1: x", "[3241-] x", "[12]x", "feat: x", "feat(api)!: x", "fix(): y", "ABC-12: x", "ABC-12 x", "AB-x",
            "[ABC-1] x", "#12: x", "#12 x", "# 12 x", "chore x", "x"]


@pytest.mark.parametrize("name", list(COMMIT_PATTERNS))
def test_patterns_are_posix_ere(tmp_path, name):
    """grep -E (the hook) and Python re (discover) agree on every pattern."""
    import re
    rx = COMMIT_PATTERNS[name][0]
    for subject in SUBJECTS:
        grep = subprocess.run(["grep", "-Eq", "--", rx], input=subject + "\n", text=True).returncode == 0
        assert grep == bool(re.match(rx, subject)), (rx, subject)


HOOK_SUBJECTS = {"conventional": "feat(api): x", "ticket-prefix": "ABC-12: x", "bracket-ticket": "[ABC-12] x",
                 "hash-id": "#12: fix login", "bracket-id": "[12] x"}


def proposed_format(name):
    """The commit_format discover proposes for a known pattern, its project key filled in (ABC)."""
    return COMMIT_PATTERNS[name][1].replace("{key}", "ABC")


def test_every_pattern_has_a_hook_subject():
    assert set(HOOK_SUBJECTS) == set(COMMIT_PATTERNS)


@pytest.mark.parametrize("name", list(COMMIT_PATTERNS))
def test_rendered_hook_accepts_matching_subject_per_pattern(tmp_path, name):
    """The rendered hook itself (not only the regex) on a message file, for every known format."""
    hook = tmp_path / "commit-msg"
    cfg = {"conventions": {"commit_format": proposed_format(name)}}
    hook.write_text(git_hook_text("commit-msg", cfg, tmp_path, "main"))
    git_repo_dir = tmp_path / "repo"
    run(["git", "init", "-q", "-b", "feature/0001-x", str(git_repo_dir)])
    msg = tmp_path / "msg"
    msg.write_text(f"{HOOK_SUBJECTS[name]}\n\nBody.\n")
    proc = run(["sh", str(hook), str(msg)], cwd=git_repo_dir, env=GIT_ENV, check=False)
    assert proc.returncode == 0, proc.stderr
    msg.write_text("x\n")
    proc = run(["sh", str(hook), str(msg)], cwd=git_repo_dir, env=GIT_ENV, check=False)
    assert proc.returncode != 0 and BLOCKED in proc.stderr


def test_hash_id_commit_end_to_end(cm):
    set_format(cm, "#{task_id}: {short description}")
    api = cm.root / "svc-api"
    proc = try_commit(api, "-m", "#12: fix login")
    assert proc.returncode == 0, proc.stderr
    assert git(api, "log", "-1", "--format=%s").stdout.strip() == "#12: fix login"


def test_task_id_patterns_accept_child_ids():
    """Ticket-child task ids `3241-1` (ADR 0024) pass the `[{task_id}]` and `#{task_id}` formats."""
    import re
    bracket, hash_id = COMMIT_PATTERNS["bracket-id"][0], COMMIT_PATTERNS["hash-id"][0]
    for subject in ("[3241-1] x", "[0042] x", "[10000] x"):
        assert re.match(bracket, subject), subject
    for subject in ("#3241-1: x", "#3241-1 x", "#0042: x"):
        assert re.match(hash_id, subject), subject
    for subject in ("[3241-] x", "[JB-3241] x", "#-1: x"):
        assert not re.match(bracket, subject) and not re.match(hash_id, subject), subject


def grep_matches(rx, subject):
    return subprocess.run(["grep", "-Eq", "--", rx], input=subject + "\n", text=True).returncode == 0


@pytest.mark.parametrize("name", list(COMMIT_PATTERNS))
def test_commit_pattern_derived_from_every_proposed_format(name):
    """Task #0157: the hook regex comes from the format itself; it accepts the pattern's subject, rejects "x", and
    grep -E and Python re agree on it."""
    import re
    rx = commit_pattern(proposed_format(name))
    for subject, want in ((HOOK_SUBJECTS[name], True), ("x", False)):
        assert bool(re.match(rx, subject)) == grep_matches(rx, subject) == want, (rx, subject)


def test_commit_pattern_of_format():
    assert commit_pattern(DEFAULT_COMMIT_FORMAT) == r"^\[[0-9]+(-[0-9]+)?\] "  # unchanged: goldens stay as they are
    assert commit_pattern("{type}: {short description}") == COMMIT_PATTERNS["conventional"][0]
    assert commit_pattern("#{task_id}: {short description}") == r"^#[0-9]+(-[0-9]+)?: "
    assert commit_pattern("JB#{ticket} {short description}") == r"^JB#[0-9]+ "
    assert commit_pattern("PROJ-{ticket}: {short description}") == r"^PROJ-[0-9]+: "
    assert commit_pattern("(v1.{ticket}) {short description}") == r"^\(v1\.[0-9]+\) "
    assert commit_pattern("{whatever} custom") == ""
    assert commit_pattern("{short description}") == ""


TICKET_SUBJECTS = [("JB#3241 Add endpoint", True), ("JB#3241: x", False), ("[3241-1] Add endpoint", False),
                   ("JB#3241-1 x", False), ("JB# x", False), ("Add endpoint", False), ("jb#3241 x", False)]


@pytest.mark.parametrize("subject, ok", TICKET_SUBJECTS)
def test_ticket_format_regex(subject, ok):
    import re
    rx = commit_pattern("JB#{ticket} {short description}")
    assert bool(re.match(rx, subject)) == grep_matches(rx, subject) == ok


def test_ticket_child_subject_passes_the_rendered_hook(tmp_path):
    """Task #0157 acceptance: format `JB#{ticket} {short description}`, ticket child 3241-1 (no own --ticket):
    its ticket is the parent's, the subject built from it passes the rendered hook, one without the ticket does not."""
    from angon.tasks import ops, store
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": "svc-api", "alias": "api"}]}))
    new = lambda slug, **kw: ops.new_task(tmp_path / "tasks", tmp_path, slug=slug, type="feature", repos=["api"], **kw)
    new("parent", ticket="3241")
    child = new("api_x", parent="3241", status="planned")
    assert child["id"] == "3241-1" and store.ticket_of(child) == "3241"
    fmt = "JB#{ticket} {short description}"
    subject = fmt.replace("{ticket}", store.ticket_of(child)).replace("{short description}", "Add endpoint")
    assert subject == "JB#3241 Add endpoint"
    hook = tmp_path / "commit-msg"
    hook.write_text(git_hook_text("commit-msg", {"conventions": {"commit_format": fmt}}, tmp_path, "main"))
    repo = tmp_path / "repo"
    run(["git", "init", "-q", "-b", "feature/3241-1-api-x", str(repo)])
    msg = tmp_path / "msg"
    for text, ok in ((subject, True), ("[3241-1] Add endpoint", False), ("Add endpoint", False)):
        msg.write_text(text + "\n")
        proc = run(["sh", str(hook), str(msg)], cwd=repo, env=GIT_ENV, check=False)
        assert (proc.returncode == 0) == ok, (text, proc.stderr)


def test_render_installs_commit_msg_with_pattern(cm):
    for repo in ("svc-api", "svc-web"):
        hook = cm.root / repo / HOOK
        text = hook.read_text()
        assert "# angon-commit-msg:" in text and "@SUBJECT_RE@" not in text and "@COMMIT_FORMAT@" not in text
        assert r"^\[[0-9]+(-[0-9]+)?\] " in text and "[{task_id}] {short description}" in text
        assert hook.stat().st_mode & stat.S_IXUSR
    assert not cm.exists(f"svc-trunk/{HOOK}")


def test_render_rewrites_hook_when_format_changes(cm):
    set_format(cm, "{type}: {short description}")
    text = cm.read(f"svc-api/{HOOK}")
    assert "(feat|fix" in text and r"^\[[0-9]+(-[0-9]+)?\] " not in text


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
    git(api, "checkout", "-q", TASK_BRANCH)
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
    git(api, "checkout", "-q", TASK_BRANCH)
    proc = git(api, "cherry-pick", picked, check=False)
    assert proc.returncode == 0 or BLOCKED in proc.stderr


def test_existing_commit_msg_hook_is_chained(tmp_path):
    project, _ = l2_project(tmp_path, render=False)
    git(project.root / "svc-api", "checkout", "-qb", TASK_BRANCH)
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


@pytest.mark.parametrize("branch", ["main", "wip", "feature/x", "feature/12x", "chore/0001-x"])
def test_subject_is_free_off_task_branches(cm, branch):
    """Task #0154: a human's own commits on the base or any non-task branch keep their free-form subjects."""
    api = cm.root / "svc-api"
    git(api, "checkout", "-q", "-B", branch)
    proc = try_commit(api, "-m", "fix typo")
    assert proc.returncode == 0, proc.stderr


def test_detached_head_is_not_checked(cm):
    api = cm.root / "svc-api"
    git(api, "checkout", "-q", "--detach")
    assert try_commit(api, "-m", "fix typo").returncode == 0


def test_task_branch_pattern_follows_the_task_types(cm):
    cfg = json.loads(cm.read(".claude/angon.config.json"))
    cm.config(**{**cfg, "conventions": {"task_types": ["story", "chore"]}})
    cm.angon("render")
    api = cm.root / "svc-api"
    assert try_commit(api, "-m", "fix typo").returncode == 0  # feature/ is no task type any more
    git(api, "checkout", "-qb", "chore/0002-y")
    proc = try_commit(api, "-m", "fix typo")
    assert proc.returncode != 0 and BLOCKED in proc.stderr and "task branch chore/0002-y" in proc.stderr


def test_human_commit_on_main_passes_both_commit_hooks(tmp_path):
    """The tester's p4 repro: with the tasks component (pre-commit gate) a free-form commit on main passes."""
    project, _ = l2_project(tmp_path, render=False)
    cfg = json.loads(project.read(".claude/angon.config.json"))
    project.config(**{**cfg, "components": ["core", "tasks", "git-guard"]})
    project.angon("render")
    api = project.root / "svc-api"
    assert (api / ".git/hooks/pre-commit").exists()
    git(api, "checkout", "-q", "-B", "main")
    proc = try_commit(api, "-m", "fix typo")
    assert proc.returncode == 0, proc.stderr
