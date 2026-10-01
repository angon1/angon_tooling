import json
import subprocess

import pytest

from conftest import ALL_MODULES, TWO_REPOS, git_repo


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    git_repo(project.root / "svc-web", {"a.js": "x\n"})
    project.config(modules=ALL_MODULES, repos=TWO_REPOS, handoff={"context_window": 1000, "threshold": 0.5})
    project.angon("render")
    subprocess.run(["git", "-C", str(project.root / "svc-api"), "checkout", "-qb", "feature/x"], check=True)
    return project


# ---------------------------------------------------------------- tmp-guard

@pytest.mark.parametrize("tool,inp,blocked", [
    ("Write", {"file_path": "/tmp/x.py"}, True),
    ("Write", {"file_path": "/tmp/claude-1000/scratch/a"}, True),
    ("Edit", {"file_path": "/var/tmp/a"}, True),
    ("Write", {"file_path": "/tmpfoo/a"}, False),
    ("Write", {"file_path": "PROJECT/tasks/0001_x/tmp/a"}, False),
    ("Bash", {"command": "echo hi > /tmp/a"}, True),
    ("Bash", {"command": "cd /tmp && ls"}, True),
    ("Bash", {"command": "python3 -c \"open('/tmp/x','w')\""}, True),
    ("Bash", {"command": "f=$(mktemp)"}, True),
    ("Bash", {"command": "mktemp -p tasks/0001_x/tmp"}, False),
    ("Bash", {"command": "ls ./src/tmp/x 2>/dev/null"}, False),
    ("Read", {"file_path": "/tmp/x"}, False),
])
def test_tmp_guard(proj, tool, inp, blocked):
    inp = {k: v.replace("PROJECT", str(proj.root)) for k, v in inp.items()}
    proc = proj.hook("tmp_guard.py", {"tool_name": tool, "tool_input": inp})
    assert proc.returncode == (2 if blocked else 0), proc.stderr
    if blocked:
        assert "tmp-guard: blocked" in proc.stderr


def test_tmp_guard_allowlist(proj):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    proj.config(**{**cfg, "tmp_guard": {"allow": [r"-v /tmp:/tmp"]}})
    proc = proj.hook("tmp_guard.py", {"tool_name": "Bash", "tool_input": {"command": "docker run -v /tmp:/tmp x"}})
    assert proc.returncode == 0


# ---------------------------------------------------------------- git-guard

@pytest.mark.parametrize("command,blocked", [
    ("gh pr merge 3 --squash", True),
    ("git -C svc-web merge feature/x", True),          # svc-web is on main
    ("cd svc-web && git merge feature/x", True),
    ("git -C svc-api merge main", False),              # svc-api is on feature/x
    ("git -C svc-web merge --abort", False),
    ("git -C svc-api push --force origin main", True),
    ("git -C svc-api push origin +main", True),
    ("git -C svc-web push -f origin", True),           # no refspec, on main
    ("git -C svc-api push --force-with-lease origin feature/x", False),
    ("git -C svc-web push origin main", False),
    ("git commit -m \"x\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>\"", True),
    ("git commit -m \"x\n\nCo-Authored-By: Jan <jan@example.com>\"", False),
    ("git status", False),
])
def test_git_guard(proj, command, blocked):
    proc = proj.hook("git_guard.py", {"tool_name": "Bash", "cwd": str(proj.root), "tool_input": {"command": command}})
    assert proc.returncode == (2 if blocked else 0), proc.stderr


def test_git_guard_reads_message_file(proj):
    (proj.root / "notes").mkdir(exist_ok=True)
    (proj.root / "notes/msg").write_text("m\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
    proc = proj.hook("git_guard.py", {"tool_name": "Bash", "cwd": str(proj.root),
                                      "tool_input": {"command": "git -C svc-api commit -F notes/msg"}})
    assert proc.returncode == 2


# ---------------------------------------------------------------- context monitor

def transcript(proj, tokens):
    path = proj.root / "notes" / "t.jsonl"
    path.parent.mkdir(exist_ok=True)
    rows = [{"type": "assistant", "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": tokens - 1}}},
            {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 10 ** 9}}}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return str(path)


def test_context_monitor_thresholds(proj):
    def fire(tokens):
        return proj.hook("context_monitor.py", {"session_id": "s", "transcript_path": transcript(proj, tokens)}).stdout
    assert fire(300) == ""                  # 30% < 50%
    assert "~52%" in fire(520)              # crosses the threshold
    assert fire(540) == ""                  # same 10% step: no nagging
    assert "~61%" in fire(610)              # next step
    assert (proj.root / ".claude/angon/state/handoff_s.json").exists()


# ---------------------------------------------------------------- session status

def test_session_status(proj):
    proj.tasks("new", "--type", "feature", "--slug", "y", "--repos", "svc-web")
    out = proj.hook("session_status.py", {"source": "startup"}).stdout
    assert out.startswith("[angon status]")
    assert "0001_y [in_progress]" in out
    assert "svc-api: feature/x, clean" in out
    assert "svc-web: main" in out and "expects branch feature/0001-y" in out
    assert "api: never mapped from code" in out
    assert "Planned tasks" not in out
    proj.tasks("new", "--slug", "p1", "--status", "planned")
    proj.tasks("new", "--slug", "p2", "--status", "planned", "--depends-on", "2")
    out = proj.hook("session_status.py", {}).stdout
    assert "Planned tasks: 2; next ready: 0002_p1" in out and "0002_p1 [" not in out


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
