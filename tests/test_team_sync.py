"""ADR 0031 (task #0259): every team sync runs through one adapter — publish as compare-and-swap, a transaction that
re-runs its op on a rejected publish (at most 3 rounds), offline reported, nothing lost (conflicts:
test_team_conflicts.py). Two machines A and B share one bare remote on disk (tests/team_fixture.py)."""
import json
import platform
import subprocess

import pytest

from team_fixture import Team, bare

from angon.tasks import team, team_git

HOST = platform.node().split(".")[0]


def test_publish_is_one_commit_and_reaches_the_other_machine(two_machines):
    t = two_machines
    t.write("A", "notes/a.md", "hello\n")
    t.write("A", "tasks/0001_x/tmp/scratch.txt", "local only\n")
    out = json.loads(t.run("A", "sync").stdout)
    assert out["synced"] is True and out["rounds"] == 1
    assert t.remote_log() == [f"sync: a@{HOST} sync"]
    assert "notes/a.md" in t.remote_files()
    assert not [f for f in t.remote_files() if "/tmp/" in f or f.endswith(".lock")]
    out = json.loads(t.run("B", "sync").stdout)
    assert out["pulled"] == 1 and out["changed"] == ["notes"]
    assert (t.dir("B") / "notes/a.md").read_text() == "hello\n"
    assert (t.dir("B") / "tasks/tasks_map.json").exists()  # derived files rebuilt after the pull


def test_rejected_publish_re_runs_the_op(two_machines):
    t = two_machines
    calls = []

    def op():
        calls.append(1)
        if len(calls) == 1:  # B publishes between A's pull and A's publish
            t.write("B", "notes/b.md", "b\n")
            t.run("B", "sync")
        t.write("A", f"notes/a{len(calls)}.md", "a\n")
        return len(calls)

    result, rounds = team.transaction(t.backend("A"), op, "make a")
    assert (result, rounds) == (2, 2)
    assert t.remote_log()[0] == f"sync: a@{HOST} make a"
    files = t.remote_files()
    assert "notes/b.md" in files and "notes/a2.md" in files and "notes/a1.md" not in files


def test_three_lost_rounds_fail_loudly_and_apply_nothing(two_machines):
    t = two_machines
    t.run("A", "sync")
    calls = []

    def op():
        calls.append(1)
        t.write("B", f"notes/b{len(calls)}.md", "b\n")
        t.run("B", "sync")
        t.write("A", "notes/mine.md", "a\n")

    with pytest.raises(team.TeamRaceLost, match="3 times"):
        team.transaction(t.backend("A"), op, "make a")
    assert len(calls) == 3
    assert not (t.dir("A") / "notes/mine.md").exists()
    assert f"sync: a@{HOST} make a" not in t.remote_log()
    assert t.git("A", "status", "--porcelain").stdout == ""


def test_offline_sync_is_reported_and_nothing_is_lost(two_machines):
    t = two_machines
    t.write("A", "notes/a.md", "a\n")
    with t.offline():
        proc = t.run("A", "sync", check=False)
    assert proc.returncode == 3
    out = json.loads(proc.stdout)
    assert out["synced"] is False and out["offline"] is True and out["unpublished"] == 1
    assert "nothing lost" in out["message"]
    assert t.git("A", "log", "--format=%s", "-1").stdout.strip() == f"sync: a@{HOST} sync"
    assert (t.dir("A") / "notes/a.md").read_text() == "a\n"
    assert json.loads(t.run("A", "sync").stdout)["synced"] is True
    assert "notes/a.md" in t.remote_files()


def test_offline_transaction_never_runs_the_op(two_machines):
    t = two_machines
    ran = []
    with t.offline(), pytest.raises(team.TeamOffline):
        team.transaction(t.backend("A"), lambda: ran.append(1), "claim 0001")
    assert ran == []


def test_empty_remote_with_an_unborn_master_head_publishes_main(tmp_path):
    remote = bare(tmp_path, branch="master")
    t = Team(tmp_path, remote)
    t.git("A", "symbolic-ref", "HEAD", "refs/heads/master")  # clone with init.defaultBranch=master
    t.git("B", "symbolic-ref", "HEAD", "refs/heads/master")
    t.write("A", "notes/a.md", "a\n")
    t.run("A", "sync")
    assert "notes/a.md" in t.remote_files("main")
    t.write("B", "notes/b.md", "b\n")
    t.run("B", "sync")
    assert t.git("B", "symbolic-ref", "--short", "HEAD").stdout.strip() == "main"
    assert (t.dir("B") / "notes/a.md").exists()
    assert {"notes/a.md", "notes/b.md"} <= set(t.remote_files("main"))


def test_claim_defaults_to_a_transaction(two_machines):
    t = two_machines

    def op():
        t.write("A", "notes/claimed.md", "x\n")
        return "ok"

    assert t.backend("A").claim("0001", op) == ("ok", 1)
    assert t.remote_log()[0] == f"sync: a@{HOST} claim 0001"


def test_sync_without_team_is_refused(project):
    project.config(components=["core", "tasks"], repos=[])
    project.angon("render")
    proc = project.tasks("sync", check=False)
    assert proc.returncode == 1 and "team" in proc.stderr


def test_a_network_timeout_is_offline(two_machines, monkeypatch):
    def slow(*a, **kw):
        raise subprocess.TimeoutExpired(a[0], kw.get("timeout"))

    backend = two_machines.backend("A")
    monkeypatch.setattr(team_git.subprocess, "run", slow)
    with pytest.raises(team.TeamOffline, match="no answer"):
        backend.fetch()


def test_transaction_rollback_runs_after_each_undo(two_machines, monkeypatch):
    t = two_machines
    rolled, runs = [], []

    def op():
        runs.append(1)
        t.write("B", f"notes/b{len(runs)}.md", "x\n")
        return "ok"

    assert team.transaction(t.backend("B"), op, "make b", rollback=lambda: rolled.append(1)) == ("ok", 1)
    assert rolled == []
    publish, fired = team_git.GitBackend.publish, []

    def racing_publish(self, what):
        if not fired:
            fired.append(1)
            t.write("A", "notes/a.md", "a\n")
            t.run("A", "sync")
        return publish(self, what)

    monkeypatch.setattr(team_git.GitBackend, "publish", racing_publish)
    assert team.transaction(t.backend("B"), op, "make b", rollback=lambda: rolled.append(1)) == ("ok", 2)
    assert rolled == [1]

    def offline_publish(self, what):
        raise team.TeamOffline("team: cannot reach the team remote: test")

    monkeypatch.setattr(team_git.GitBackend, "publish", offline_publish)
    with pytest.raises(team.TeamOffline):
        team.transaction(t.backend("B"), op, "make b", rollback=lambda: rolled.append(1))
    assert rolled == [1, 1]


def test_a_rebase_that_does_not_run_fails_loudly(two_machines, monkeypatch):  # F3 (task #0274)
    t = two_machines
    t.write("A", "notes/a.md", "a\n")
    t.run("A", "sync")
    t.run("B", "sync")
    t.write("A", "notes/a.md", "a2\n")
    t.run("A", "sync")
    t.write("B", "notes/b.md", "b\n")
    fetch = team_git.GitBackend.fetch

    def racing_fetch(self):  # a hook writes into the team clone while the pull fetches
        fetch(self)
        t.write("B", "notes/b.md", "b while fetching\n")

    monkeypatch.setattr(team_git.GitBackend, "fetch", racing_fetch)
    backend = t.backend("B")
    with pytest.raises(team.TeamError, match="the rebase did not run: .*unstaged changes"):
        backend.pull()
    assert not backend.rebasing()


def _refused_push(monkeypatch, line):
    """Answer every `git push` of the team clone with one refused porcelain line (as GitHub does), exit 1."""
    git = team_git.GitBackend.git

    def fake_git(self, *args, **kw):
        if args[0] == "push":
            return subprocess.CompletedProcess(args, 1, f"To origin\n{line}\nDone\n", "error: failed to push\n")
        return git(self, *args, **kw)

    monkeypatch.setattr(team_git.GitBackend, "git", fake_git)


def test_a_lost_ref_lock_is_a_rejected_publish(two_machines, monkeypatch):  # F-GH1 (task #0283)
    t = two_machines
    t.write("A", "notes/a.md", "a\n")
    _refused_push(monkeypatch, "!\tHEAD:refs/heads/main\t[remote rejected] (cannot lock ref 'refs/heads/main': "
                               "is at 2d39788 but expected 855f286)")
    assert t.backend("A").publish("sync") is False


def test_another_remote_rejection_still_fails_loudly(two_machines, monkeypatch):
    t = two_machines
    t.write("A", "notes/a.md", "a\n")
    _refused_push(monkeypatch, "!\tHEAD:refs/heads/main\t[remote rejected] (protected branch hook declined)")
    with pytest.raises(team.TeamError, match="refused the push: .*protected branch hook declined"):
        t.backend("A").publish("sync")
