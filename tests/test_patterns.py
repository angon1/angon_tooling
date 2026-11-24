"""Pattern counters: the argument-free key rule and the PostToolUse hook that counts it (ADR 0025, task #0164)."""
import json

import pytest

from angon import patterns
from conftest import git_repo

HOOK = "pattern_count.py"
TEST_CMD = "uv run --no-project --python 3.13 --with pytest pytest -q tests"
SKIPS = [TEST_CMD, "uv run pytest"]


@pytest.mark.parametrize("command, key", [
    ("make test-api", "make test-api"),
    ("FOO=1 npm run e2e --watch", "npm run"),
    ("cd web && pnpm build", "pnpm build"),
    ("cd web; npm run lint -- --fix", "npm run"),
    ("npm run e2e 2>&1 | tail -20", "npm run"),
    ("curl https://u@host/x", "curl"),
    ("docker compose up -d api", "docker compose"),
    ("/usr/local/bin/terraform plan -out x", "terraform plan"),
    ("TOKEN=abc ./scripts/deploy.sh staging", "deploy.sh staging"),
    ("npx playwright@1.4 test", "npx"),
    ("python3 manage.py migrate", "python3 manage.py"),
    ('python3 -c "print(1)"', None),
    ("python3 - <<'EOF'\nprint(1)\nEOF", None),
    ("git status", None),
    ("gh pr view 12", None),
    ("ls -la | head", None),
    ("sudo apt install x", None),
    ("python3 .claude/angon/bin/tasks.py next", None),
    ("python3 angon_tooling/scripts/angon.py render", None),
    ("make up", None),
    ("make logs s=api n=50", None),
    (TEST_CMD + " -k x", None),
    (TEST_CMD, None),
    ("uv run --no-project --python 3.12 --with pytest pytest -q tests", "uv run"),
    (".claude/angon/bin/envrun api -- npm run dev", "npm run"),
    (".claude/angon/bin/envrun api -- FOO=1 uv run pytest", None),
    ("uv run pytestx", "uv run"),
    ('"$HOME/bin/tool" x', None),
    ("(cd x && make)", None),
    ("Rscript a.R", None),
    ("", None),
    ("   \n", None),
    ("kubectl deploy-prod-key123", "kubectl deploy-prod-key123"),  # the documented gap of ADR 0025
])
def test_bash_key_table(command, key):
    assert patterns.bash_key(command, SKIPS) == key


@pytest.mark.parametrize("tool, key", [
    ("mcp__playwright__browser_click", "mcp__playwright"),
    ("mcp__claude_ai_Claude_Docs__batch", "mcp__claude_ai_Claude_Docs"),
    ("mcp__angon-shop_ro__query", None),
    ("mcp__", None),
    ("Read", None),
    ("Edit", None),
])
def test_mcp_and_other_tools(tmp_path, tool, key):
    assert patterns.key_of({"tool_name": tool, "tool_input": {}}, str(tmp_path)) == key


def test_bash_key_of_reads_the_repo_commands_from_the_config(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(
        {"repos": [{"name": "a", "test_command": "npm test", "lint_command": None}, {"name": "b"}]}))
    event = {"tool_name": "Bash", "tool_input": {"command": "npm test -- --watch"}}
    assert patterns.key_of(event, str(tmp_path)) is None
    event["tool_input"]["command"] = "npm testx"
    assert patterns.key_of(event, str(tmp_path)) == "npm testx"


def test_record_counts_calls_and_distinct_sessions(tmp_path):
    path = tmp_path / "state" / "patterns.json"
    for sid, day in [("s1", "2026-11-20"), ("s1", "2026-11-20"), ("s2", "2026-11-21"), ("s1", "2026-11-22"),
                     ("s3", "2026-11-24")]:
        patterns.record(str(path), "npm run", sid, day)
    data = json.loads(path.read_text())
    entry = data["keys"]["npm run"]
    assert data["version"] == 1
    assert (entry["calls"], entry["sessions"], entry["first"], entry["last"]) == (5, 3, "2026-11-20", "2026-11-24")
    assert len(entry["recent"]) <= patterns.RING
    patterns.record(str(path), "npm run", "s4", "2026-11-24")
    patterns.record(str(path), "npm run", "s1", "2026-11-24")  # fell out of the ring: counted again (approximate)
    entry = json.loads(path.read_text())["keys"]["npm run"]
    assert entry["sessions"] == 5 and len(entry["recent"]) == patterns.RING
    assert not list(path.parent.glob("*.tmp"))


def test_session_ids_are_stored_short(tmp_path):
    path = tmp_path / "patterns.json"
    patterns.record(str(path), "make x", "0123456789abcdef-long-session-id", "2026-11-24")
    assert "long-session-id" not in path.read_text()


def test_record_caps_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(patterns, "MAX_KEYS", 3)
    path = str(tmp_path / "patterns.json")
    for key, day in [("a", "2026-11-22"), ("b", "2026-11-20"), ("c", "2026-11-23"), ("d", "2026-11-24")]:
        patterns.record(path, key, "s1", day)
    assert sorted(json.loads(open(path).read())["keys"]) == ["a", "c", "d"]


def render(project):
    git_repo(project.root / "svc-api")
    project.config(packages=["adaptation"], repos=[
        {"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API", "tech": ["python"],
         "stacks": [], "test_command": "uv run pytest"}])
    project.angon("render")


def bash(command, sid="s1", **extra):
    return {"hook_event_name": "PostToolUse", "session_id": sid, "tool_name": "Bash",
            "tool_input": {"command": command}, **extra}


def state(project):
    return json.loads(project.read(".claude/angon/state/patterns.json"))["keys"]


def test_hook_end_to_end(project):
    render(project)
    settings = json.loads(project.read(".claude/settings.json"))
    assert {"matcher": "Bash|mcp__.*", "hooks": [{"type": "command", "command":
            'python3 "$CLAUDE_PROJECT_DIR/.claude/angon/hooks/pattern_count.py"'}]} in settings["hooks"]["PostToolUse"]
    events = [bash("FOO=1 npm run e2e --watch"), bash("npm run build", "s2"),
              bash("npm run e2e", "s2", agent_id="sub1"),  # subagent calls count under the parent's session
              bash("uv run pytest -x"), bash("git status"), bash("python3 .claude/angon/bin/tasks.py next"),
              {"session_id": "s1", "tool_name": "mcp__playwright__browser_click", "tool_input": {"x": 1}},
              {"session_id": "s1", "tool_name": "mcp__angon-shop_ro__query", "tool_input": {}}]
    for event in events:
        out = project.hook(HOOK, event)
        assert (out.returncode, out.stdout, out.stderr) == (0, "", "")
    keys = state(project)
    assert sorted(keys) == ["mcp__playwright", "npm run"]
    assert (keys["npm run"]["calls"], keys["npm run"]["sessions"]) == (3, 2)
    text = project.read(".claude/angon/state/patterns.json")
    assert not [w for w in ("e2e", "watch", "FOO", "build", "click") if w in text]


@pytest.mark.parametrize("content", [None, "{", "[]", '{"version": 9, "keys": {"x": 1}}', '{"version": 1, "keys": []}'])
def test_hook_missing_or_corrupt_state(project, content):
    render(project)
    path = project.root / ".claude/angon/state/patterns.json"
    if content is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    out = project.hook(HOOK, bash("make test-api"))
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")
    assert list(state(project)) == ["make test-api"]


@pytest.mark.parametrize("stdin", ["not json", "[]", '{"tool_name": "Bash"}', '{"tool_name": "Bash", "tool_input": 3}'])
def test_hook_bad_event(project, stdin):
    from conftest import run
    render(project)
    out = run(["python3", str(project.root / ".claude/angon/hooks" / HOOK)], stdin=stdin,
              env={"CLAUDE_PROJECT_DIR": str(project.root)}, check=False)
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")
    assert not project.exists(".claude/angon/state/patterns.json")


def test_recommended_enables_patterns(project):
    project.config(packages=["recommended"])
    project.angon("render")
    assert "patterns" in json.loads(project.read(".claude/angon/manifest.json"))["components"]
