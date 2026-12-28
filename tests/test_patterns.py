"""Pattern counters: the argument-light key rule and the PostToolUse hook that counts it (ADR 0025, task #0164)."""
import datetime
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
    ("docker compose up -d api", "docker compose"),
    ("/usr/local/bin/terraform plan -out x", "terraform plan"),
    ("TOKEN=abc ./scripts/deploy.sh staging", "deploy.sh"),  # a script: its basename alone, however it is called
    ("./scripts/deploy.sh prod", "deploy.sh"),
    ("bash scripts/deploy.sh prod", "deploy.sh"),
    ("sh -x scripts/deploy.sh", None),  # an interpreter flag before the script: not counted
    ("python3 scripts/x.py --fast", "x.py"),
    (".venv/bin/python3.12 scripts/x.py", "x.py"),
    ("node tools/gen.mjs", "gen.mjs"),
    ("python3 manage.py migrate", "manage.py"),
    ("python3 -m mymod", None),  # a module run is not counted (ADR 0025)
    ("python3 Scripts/X.py", None),
    ("python3", None),
    ("npx playwright@1.4 test", "npx"),
    ('python3 -c "print(1)"', None),
    ("python3 - <<'EOF'\nprint(1)\nEOF", None),
    ("git status", None),
    ("gh pr view 12", None),
    ("ls -la | head", None),
    ("sudo apt install x", None),
    ("python3 .claude/angon/bin/tasks.py next", None),
    ("python3 angon_tooling/scripts/angon.py render", None),
    ("./angon-get-fresh-main.sh angon_tooling_src", None),  # angon's own generated scripts (task #0234)
    ("bash angon-get-fresh-main.sh", None),
    ("/home/u/proj/angon-get-fresh-main.sh", None),
    (".claude/angon/bin/prchecks 12", None),
    ("/home/u/proj/.claude/angon/bin/code_index.py query x", None),
    ("./scripts/get-fresh-data.sh", "get-fresh-data.sh"),  # a project's own script is still counted
    ("make up", None),
    ("make logs s=api n=50", None),
    (TEST_CMD + " -k x", None),
    (TEST_CMD, None),
    ("uv run --no-project --python 3.12 --with pytest pytest -q tests", None),  # a narrowed test run: its key is skipped
    ("uv run --no-project --python 3.13 --with pytest pytest -q tests/test_x.py", None),
    (".claude/angon/bin/envrun api -- npm run dev", "npm run"),
    (".claude/angon/bin/envrun api -- FOO=1 uv run pytest", None),
    ("uv run pytestx", None),
    ("for f in a b; do make e2e $f; done", None),
    ("if true; then make e2e; fi", None),
    ("while true; do make e2e; done", None),
    ("until make e2e; do sleep 1; done", None),
    ("case x in a) make e2e;; esac", None),
    ("[[ -f x ]] && make e2e", None),
    ("npm install left-pad", None),
    ("pip install requests", None),
    ("uv pip install x", None),
    ("pnpm install", None),
    ("yarn install --frozen-lockfile", None),
    ("curl -s https://u@host/x", None),
    ("curl example.com", "curl example.com"),
    ('"$HOME/bin/tool" x', None),
    ("(cd x && make)", None),
    ("Rscript a.R", None),
    ("", None),
    ("   \n", None),
    ("# run e2e\nmake e2e", "make e2e"),  # a leading comment line is skipped
    ("  # a\n\n# b\nmake e2e x", "make e2e"),
    ("# only a comment", None),
    ("kubectl deploy-prod-key123", "kubectl deploy-prod-key123"),  # the documented gap of ADR 0025
])
def test_bash_key_table(command, key):
    assert patterns.bash_key(command, SKIPS) == key


@pytest.mark.parametrize("tool, key", [
    ("mcp__playwright__browser_click", "mcp__playwright"),
    ("mcp__claude_ai_Claude_Docs__batch", None),
    ("mcp__ide__getDiagnostics", None),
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
    assert (data["since"], data["sessions"]) == ("2026-11-20", 3)
    for i in range(patterns.RING):
        patterns.record(str(path), "npm run", f"n{i}", "2026-11-25")
    patterns.record(str(path), "npm run", "s1", "2026-11-25")  # fell out of the ring: counted again (approximate)
    data = json.loads(path.read_text())
    entry = data["keys"]["npm run"]
    assert entry["sessions"] == 3 + patterns.RING + 1 and len(entry["recent"]) == patterns.RING
    assert data["sessions"] == 3 + patterns.RING + 1 and len(data["recent"]) == patterns.RING
    assert data["since"] == "2026-11-20"  # kept
    assert not list(path.parent.glob("*.tmp"))


def test_interleaved_sessions_are_counted_once(tmp_path):
    path = str(tmp_path / "patterns.json")
    assert patterns.RING == 8
    for _ in range(6):
        for sid in ("s1", "s2", "s3", "s4", "s5"):
            patterns.record(path, "make e2e", sid, "2026-11-25")
            patterns.record(path, "npm run", sid, "2026-11-25")
    data = json.loads(open(path).read())
    assert data["sessions"] == 5
    assert data["keys"]["make e2e"]["sessions"] == data["keys"]["npm run"]["sessions"] == 5


def test_since_kept_from_an_existing_file(tmp_path):
    path = tmp_path / "patterns.json"
    path.write_text(json.dumps({"version": 1, "since": "2026-11-01", "sessions": 4, "recent": ["s1"], "keys": {}}))
    patterns.record(str(path), "make e2e", "s1", "2026-11-25")
    patterns.record(str(path), "make e2e", "s2", "2026-11-25")
    data = json.loads(path.read_text())
    assert (data["since"], data["sessions"], data["recent"]) == ("2026-11-01", 5, ["s1", "s2"])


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
    assert json.loads(text)["sessions"] == 2  # uncounted calls do not count a session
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


# ---------------------------------------------------------------- proposals, decisions, export (task #0165)


def days_ago(n):
    return (datetime.date.today() - datetime.timedelta(days=n)).isoformat()


TODAY = days_ago(0)  # the CLI and session status read the real date: a fixed one ages out after 30 days
TAIL = ("record the answer: `python3 .claude/angon/bin/patterns.py decide \"{key}\" now|not-now|never` (now = build it, "
        "not-now = ask again when it crosses the threshold again, never = do not propose it again; after never tell the "
        "user they can come back to it by reviewing the saved patterns (`python3 .claude/angon/bin/patterns.py show`) or "
        "by asking to show them).")
BASH_LINE = ("Pattern: `make test-api` ran 12 times in 3 sessions. Ask the user once whether to make it a project "
             "skill (recipe: angon_tooling/recipes/command-skill/README.md); " + TAIL.format(key="make test-api"))
MCP_LINE = ("Pattern: MCP server `playwright` was used 10 times in 3 sessions. Ask the user once whether to make a "
            "project skill around it (recipe: angon_tooling/recipes/mcp-skill/README.md); "
            + TAIL.format(key="mcp__playwright"))


def entry(calls, sessions, last=TODAY, first="2026-11-20"):
    return {"calls": calls, "sessions": sessions, "recent": ["a"], "first": first, "last": last}


def seed(root, keys=None, decisions=None):
    if keys is not None:
        (root / ".claude/angon/state").mkdir(parents=True, exist_ok=True)
        (root / patterns.STATE_REL).write_text(json.dumps({"version": 1, "keys": keys}))
    if decisions is not None:
        (root / "notes").mkdir(exist_ok=True)
        text = decisions if isinstance(decisions, str) else json.dumps({"version": 1, "decisions": decisions})
        (root / patterns.DECISIONS_REL).write_text(text)


def lines(root):
    return patterns.pattern_lines(str(root), TODAY)


@pytest.mark.parametrize("keys, expected", [
    ({"make test-api": entry(12, 3)}, [BASH_LINE]),
    ({"make test-api": entry(9, 3)}, []),
    ({"make test-api": entry(12, 2)}, []),
    ({"mcp__playwright": entry(10, 3)}, [MCP_LINE]),
    ({"mcp__playwright": entry(9, 3)}, []),  # an MCP key needs the calls too
    ({"mcp__playwright": entry(10, 2)}, []),
    ({"make test-api": entry(12, 3, last=days_ago(31))}, []),  # idle for more than 30 days: the hook keeps the file young
    ({"make test-api": entry(12, 3, last=days_ago(30))}, [BASH_LINE]),
])
def test_pick_thresholds(tmp_path, keys, expected):
    seed(tmp_path, keys)
    assert lines(tmp_path) == expected


def test_shown_counts_each_startup(tmp_path):
    seed(tmp_path, {"make test-api": entry(12, 3), "npm run": entry(10, 3)})
    assert len(lines(tmp_path)) == 1 and len(lines(tmp_path)) == 1
    keys = json.loads((tmp_path / patterns.STATE_REL).read_text())["keys"]
    assert keys["make test-api"]["shown"] == 2 and "shown" not in keys["npm run"]


def test_nothing_proposed_leaves_the_state_alone(tmp_path):
    seed(tmp_path, {"make test-api": entry(9, 3)})
    before = (tmp_path / patterns.STATE_REL).read_text()
    assert lines(tmp_path) == []
    assert (tmp_path / patterns.STATE_REL).read_text() == before


def test_pick_more_sessions_wins(tmp_path):
    seed(tmp_path, {"npm run": entry(40, 3), "make test-api": entry(12, 4), "uv run": entry(50, 4)})
    assert lines(tmp_path)[0].startswith("Pattern: `uv run` ran 50 times in 4 sessions.")
    seed(tmp_path, {"b x": entry(12, 3), "a x": entry(12, 3)})
    assert lines(tmp_path)[0].startswith("Pattern: `a x`")


def test_decided_keys(tmp_path):
    keys = {"make test-api": entry(12, 3), "npm run": entry(11, 3)}
    seed(tmp_path, keys, {"make test-api": {"answer": "never", "date": TODAY}, "npm run": {"answer": "now", "date": TODAY}})
    assert lines(tmp_path) == []
    seed(tmp_path, keys, {"make test-api": {"answer": "not-now", "date": TODAY}, "npm run": {"answer": "now", "date": TODAY}})
    assert lines(tmp_path) == [BASH_LINE]


@pytest.mark.parametrize("decisions", [
    "{nope",
    {"x": {"answer": "mute", "date": TODAY}},  # the old vocabulary is not mapped: rewrite it (CHANGELOG 0.10.1)
    {"x": {"answer": "yes", "date": TODAY}},
    {"x": {"answer": "no", "date": TODAY}},
    {"x": {"answer": "never", "date": 5}},
    {"x": "never"},
])
def test_broken_decisions_file_raises(tmp_path, decisions):
    seed(tmp_path, {"make test-api": entry(12, 3)}, decisions)
    with pytest.raises(ValueError, match="notes/angon_patterns.json is not valid"):
        lines(tmp_path)


def cli(root, *args):
    from conftest import run
    return run(["python3", str(root / ".claude/angon/bin/patterns.py"), *args], cwd=root,
               env={"CLAUDE_PROJECT_DIR": str(root)}, check=False)


def files(root):
    return {p.relative_to(root).as_posix(): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}


def test_decide_cli(project):
    render(project)
    seed(project.root, {"make test-api": entry(12, 3), "npm run": entry(3, 1)})
    before = files(project.root)
    out = cli(project.root, "decide", "make test-api", "never")
    assert out.returncode == 0 and out.stdout == (
        "recorded: make test-api → never; tell the user they can come back to it by reviewing the saved patterns "
        "(`python3 .claude/angon/bin/patterns.py show`) or by asking to show them\n")
    out = cli(project.root, "decide", "npm run", "not-now")
    assert out.stdout == "recorded: npm run → not-now; counters reset\n"
    out = cli(project.root, "decide", "pnpm x", "now")
    assert out.stdout == "recorded: pnpm x → now; note: no counters for pnpm x\n"
    data = json.loads(project.read(patterns.DECISIONS_REL))
    assert data["version"] == 1 and data["decisions"]["make test-api"]["answer"] == "never"
    assert {k: v["answer"] for k, v in data["decisions"].items()} == {
        "make test-api": "never", "npm run": "not-now", "pnpm x": "now"}
    assert list(state(project)) == ["make test-api"]
    after = files(project.root)
    assert {r for r in after if after[r] != before.get(r)} == {patterns.DECISIONS_REL, patterns.STATE_REL}
    for old in ("maybe", "yes", "no", "mute"):
        assert cli(project.root, "decide", "x", old).returncode == 2
    (project.root / patterns.DECISIONS_REL).write_text("{nope")
    out = cli(project.root, "decide", "x", "never")
    assert out.returncode == 1 and "notes/angon_patterns.json is not valid" in out.stderr
    assert project.read(patterns.DECISIONS_REL) == "{nope"


def test_show_cli(project):
    render(project)
    seed(project.root, {"make test-api": entry(12, 3), "npm run": entry(3, 1)},
         {"npm run": {"answer": "not-now", "date": TODAY}})
    out = cli(project.root, "show")
    assert out.returncode == 0
    assert "* make test-api" in out.stdout and "decided npm run: not-now" in out.stdout


@pytest.mark.parametrize("keys, decisions", [
    ({"make test-api": 3, "npm run": entry(12, 3)}, {}),  # a non-dict state entry is skipped
    ({}, {"x": {"answer": "never", "date": 5}}),  # a non-str date is a clean error
])
def test_show_cli_bad_entries(project, keys, decisions):
    render(project)
    seed(project.root, keys, decisions)
    out = cli(project.root, "show")
    assert "Traceback" not in out.stderr
    if decisions:
        assert out.returncode == 1 and "notes/angon_patterns.json is not valid" in out.stderr
    else:
        assert out.returncode == 0 and "* npm run" in out.stdout and "make test-api" not in out.stdout


def status_out(project, sid="s9", source="startup"):
    event = {"session_id": sid} if source is None else {"session_id": sid, "source": source}
    return project.hook("session_status.py", event).stdout


def use(project, command, sessions=("s1", "s2", "s3"), calls=12):
    for i in range(calls):
        project.hook(HOOK, bash(command, sessions[i % len(sessions)]))


def pattern_count(out):
    return [ln for ln in out.splitlines() if ln.startswith("Pattern:")]


def test_one_proposal_and_never_is_final(project):
    import os
    render(project)
    use(project, "make test-api", calls=9)
    assert pattern_count(status_out(project)) == []  # below the threshold
    use(project, "make test-api", calls=3)
    found = pattern_count(status_out(project))
    assert len(found) == 1 and found[0].startswith("Pattern: `make test-api` ran 12 times in 3 sessions.")
    assert len(pattern_count(status_out(project, source="compact"))) == 0
    assert len(pattern_count(status_out(project))) == 1
    assert state(project)["make test-api"]["shown"] == 2  # two startups; the compact showed nothing
    assert cli(project.root, "decide", "make test-api", "never").returncode == 0
    assert pattern_count(status_out(project)) == []
    path = project.root / patterns.STATE_REL
    old = path.stat().st_mtime - 8 * 86400
    os.utime(path, (old, old))
    project.angon("render")
    assert not path.exists()  # pruned
    use(project, "make test-api")
    assert pattern_count(status_out(project)) == []


def test_not_now_returns_after_crossing_again(project):
    render(project)
    use(project, "make test-api")
    assert len(pattern_count(status_out(project))) == 1
    cli(project.root, "decide", "make test-api", "not-now")
    assert pattern_count(status_out(project)) == []
    use(project, "make test-api")
    assert len(pattern_count(status_out(project))) == 1


@pytest.mark.parametrize("source, shown", [
    (None, 1), ("startup", 1), ("compact", 0), ("clear", 0), ("resume", 0)])
def test_pattern_line_only_at_startup(project, source, shown):
    render(project)
    seed(project.root, {"make test-api": entry(12, 3)})
    assert len(pattern_count(status_out(project, source=source))) == shown


def test_status_with_a_broken_decisions_file(project):
    render(project)
    use(project, "make test-api")
    seed(project.root, decisions="{nope")
    out = status_out(project)
    assert out.startswith("[angon status]") and "Tasks in progress" in out and "Repos:" in out
    assert [ln for ln in out.splitlines() if ln.startswith("Patterns unavailable: ")] and not pattern_count(out)


def test_package_off_no_line(project):
    project.config(packages=["tasks"])
    project.angon("render")
    seed(project.root, {"make test-api": entry(12, 3)})
    assert pattern_count(status_out(project)) == []


def test_permissions_allow_the_cli(project):
    project.config(packages=["guards", "adaptation"])
    project.angon("render")
    allow = json.loads(project.read(".claude/settings.json"))["permissions"]["allow"]
    assert "Bash(python3 .claude/angon/bin/patterns.py show)" in allow
    assert "Bash(python3 .claude/angon/bin/patterns.py decide *)" in allow


def test_stats_json_patterns_block(project):
    render(project)
    keys = {"npm run": entry(12, 3), "ssh prod-db.internal.acme.com": entry(4, 2), "ssh": entry(2, 1),
            "make deploy-customer-acme": entry(3, 1), "mcp__playwright": entry(5, 2)}
    keys["npm run"]["shown"] = 2
    keys["deploy-acme.sh"] = entry(3, 2)
    seed(project.root, keys, {"make deploy-customer-acme": {"answer": "never", "date": TODAY}})
    path = project.root / patterns.STATE_REL
    path.write_text(json.dumps({**json.loads(path.read_text()), "since": "2026-11-01", "sessions": 7, "recent": ["s1"]}))
    out = project.tasks("stats", "--json")
    assert "acme" not in out.stdout and "deploy" not in out.stdout and "prod-db" not in out.stdout
    assert '"s1"' not in out.stdout
    period = {"first": "2026-11-20", "last": TODAY}
    assert json.loads(out.stdout)["patterns"] == {
        "since": "2026-11-01", "sessions": 7,
        "keys": [{"key": "*.sh", "has_second": False, "calls": 3, "sessions": 2, "shown": 0, **period},
                 {"key": "make", "has_second": True, "calls": 3, "sessions": 1, "shown": 0, **period},
                 {"key": "mcp__playwright", "has_second": False, "calls": 5, "sessions": 2, "shown": 0, **period},
                 {"key": "npm", "has_second": True, "calls": 12, "sessions": 3, "shown": 2, **period},
                 {"key": "ssh", "has_second": True, "calls": 4, "sessions": 2, "shown": 0, **period},
                 {"key": "ssh", "has_second": False, "calls": 2, "sessions": 1, "shown": 0, **period}],
        "decisions": [{"key": "make", "has_second": True, "answer": "never", "date": TODAY}]}
    seed(project.root, decisions="{nope")
    block = json.loads(project.tasks("stats", "--json").stdout)["patterns"]
    assert block["decisions"] is None and "not valid" in block["error"]
