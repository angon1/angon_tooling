"""Subagent report capture (ADR 0018, task #0107): the SubagentStop hook writes the final report into the task dir.
Samples in tests/samples/ are trimmed from a live Claude Code 2.1.328 probe (task #0107 logs)."""
import json
import re
import sys
from pathlib import Path

import pytest

from angon.tasks import ops, reports
from conftest import TOOLING, git_repo, run
from test_contracts_check import branch

SAMPLES = Path(__file__).parent / "samples"
HOOK = TOOLING / "components/tasks/hooks/report_capture.py"
REPORT = ("## Changed\n- src/app.py\n\n## Tests\n- 3 passed\n\n## Contract impact\nnone\n\n## Decision impact\nnone\n\n"
          "## Open issues\nnone\n")


def sample(name, project, transcript=None):
    ev = json.loads((SAMPLES / name).read_text())
    ev["cwd"] = str(project)
    ev["agent_transcript_path"] = str(transcript or project / "missing.jsonl")
    return ev


def brief_line(brief):
    """A transcript's first line: the brief as the agent's first user message."""
    return json.dumps({"type": "user", "message": {"role": "user", "content": brief}})


def handback_transcript(path, message, stray=None, brief=None):
    """The probe's transcript tail with `message` as the handback text (and an earlier stray text message, and the
    brief as the first user message)."""
    lines = (SAMPLES / "subagentstop_handback_tail.jsonl").read_text().splitlines()
    lines[1] = lines[1].replace('"message": "REPORT"', f'"message": {json.dumps(message)}')
    if stray is not None:
        lines.insert(1, json.dumps({"type": "assistant", "message": {"role": "assistant",
                                                                     "content": [{"type": "text", "text": stray}]}}))
    if brief is not None:
        lines.insert(0, brief_line(brief))
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def project(tmp_path):
    """Repos web (alias w) and api; no task yet."""
    cfg = {"repos": [{"name": "web", "alias": "w", "path": "web"}, {"name": "api", "path": "api"}],
           "conventions": {"base_branch": "main"}}
    (tmp_path / ".claude/angon").mkdir(parents=True)
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    (tmp_path / ".claude/angon/manifest.json").write_text(json.dumps({"components": ["core", "tasks", "specialists"]}))
    git_repo(tmp_path / "web", {"src/app.py": "x = 1\n"})
    git_repo(tmp_path / "api", {"app.py": "x = 1\n"})
    return tmp_path


def start(project, slug="t", repos=("web",)):
    m = ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=list(repos), status="in_progress")
    if repos:
        branch(project / repos[0], m["branch"])
    return project / "tasks" / f"{m['id']}_{slug}"


def specialist_event(project, text=REPORT, agent_type="angon-w-specialist"):
    ev = sample("subagentstop_last_message_event.json", project)
    ev.update(agent_type=agent_type, last_assistant_message=text)
    return ev


def specialist_handback(project, text=REPORT, brief=None, agent_type="angon-w-specialist"):
    """A specialist stop whose final report is a SubagentHandback (no last message)."""
    path = handback_transcript(project / f"t{len(list(project.glob('t*.jsonl')))}.jsonl", text, brief=brief)
    ev = sample("subagentstop_handback_event.json", project, path)
    ev.update(agent_type=agent_type, agent_id="a9b2793e59d7d1c07")
    return ev


def hook(project, event):
    stdin = event if isinstance(event, str) else json.dumps(event)
    return run([sys.executable, str(HOOK)], stdin=stdin, env={"CLAUDE_PROJECT_DIR": str(project), "PYTHONPATH": str(TOOLING)},
               check=False)


# --- text source ------------------------------------------------------------------------------------------------

def test_last_message_sample(project):
    ev = sample("subagentstop_last_message_event.json", project)
    assert reports.report_text(ev) == ("## Changed\n- nothing\n\n## Tests\n- none run (probe)", "last_message")


def test_handback_sample_has_no_last_message_and_reads_the_transcript(project):
    ev = sample("subagentstop_handback_event.json", project, handback_transcript(project / "t.jsonl", REPORT))
    assert "last_assistant_message" not in ev
    assert reports.report_text(ev) == (REPORT, "handback")


def test_handback_wins_over_stray_text_and_the_last_handback_counts(project):
    path = handback_transcript(project / "t.jsonl", REPORT, stray="Let me hand back.")
    first = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": "SubagentHandback", "input": {"message": "old"}}]}})
    path.write_text(first + "\nnot json\n" + path.read_text())
    ev = sample("subagentstop_handback_event.json", project, path)
    ev["last_assistant_message"] = "Let me hand back."
    assert reports.report_text(ev) == (REPORT, "handback")


def test_no_text_anywhere(project):
    ev = sample("subagentstop_handback_event.json", project)
    assert reports.report_text(ev) is None
    ev["last_assistant_message"] = "  \n"
    assert reports.report_text(ev) is None


# --- target -----------------------------------------------------------------------------------------------------

def cfg(project):
    return json.loads((project / ".claude/angon.config.json").read_text())


def test_specialist_maps_by_alias_or_name_to_the_single_task_with_the_repo(project):
    d = start(project)
    start(project, "other", repos=("api",))
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist") == (d, "w", "web")
    assert reports.target(project / "tasks", cfg(project), "angon-web-specialist") == (d, "w", "web")


@pytest.mark.parametrize("tasks, why", [((), "no work task in progress with repo web"),
                                        (("a", "b"), "2 work tasks in progress with repo web (0001, 0002), none on "
                                                     "their branch: name the task dir (tasks/<dir>) in the brief")])
def test_specialist_without_a_single_task_names_why(project, tasks, why):
    for slug in tasks:
        ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=["web"], status="in_progress")
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist") == why


def test_unknown_alias_names_why(project):
    start(project)
    assert reports.target(project / "tasks", cfg(project), "angon-nope-specialist") == "no repo with alias nope"


def test_planned_and_container_tasks_do_not_count(project):
    ops.new_task(project / "tasks", project, slug="p", type="feature", repos=["web"], status="planned")
    d = start(project)
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist") == (d, "w", "web")


def test_other_agent_goes_to_the_task_its_brief_names(project):
    t = project / "tasks"
    assert reports.target(t, cfg(project), "general-purpose", "Read tasks/0001_t/memo.md") is None
    d = start(project)
    e = start(project, "other", repos=("api",))
    assert reports.target(t, cfg(project), "general-purpose", "Read tasks/0002_other/memo.md") == (
        e, "general-purpose", None)
    assert reports.target(t, cfg(project), "my:plugin agent", f"Task dir: {d}/") == (d, "my_plugin_agent", None)
    assert reports.target(t, cfg(project), "general-purpose", "tasks/0001_t and tasks/0002_other") is None
    assert reports.target(t, cfg(project), "general-purpose", "tasks/0001_tx/memo.md") is None


def test_other_agent_without_a_brief_task_is_not_captured(project):
    start(project)
    assert reports.target(project / "tasks", cfg(project), "general-purpose") is None
    assert reports.target(project / "tasks", cfg(project), "general-purpose", "Review the README.") is None


def test_specialist_follows_its_brief_even_without_its_repo_in_the_task(project):
    m = ops.new_task(project / "tasks", project, slug="triage", type="analysis", repos=[], status="in_progress")
    d = project / "tasks" / f"{m['id']}_triage"
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist", f"Task {m['id']} ({d}/)") == (
        d, "w", "web")


def test_specialist_picks_the_task_on_the_repo_branch(project):
    start(project, "a")
    b = start(project, "b")  # checks out web on b's branch
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist") == (b, "w", "web")
    assert reports.target(project / "tasks", cfg(project), "angon-w-specialist", "tasks/0001_a/memo.md")[0] == \
        project / "tasks/0001_a"


@pytest.mark.parametrize("agent_type", reports.SKIP_TYPES + ("",))
def test_skip_types_are_never_captured(project, agent_type):
    start(project)
    assert reports.target(project / "tasks", cfg(project), agent_type) is None


# --- capture ----------------------------------------------------------------------------------------------------

def test_capture_writes_header_and_verbatim_text_and_counts_up(project):
    d = start(project)
    (d / "reports").mkdir()
    (d / "reports/w_1.md").write_text("earlier")
    (project / "web/dirty.txt").write_text("x")
    path, warning, block = reports.capture(project, specialist_event(project))
    assert warning is None and block is None and path == d / "reports/w_2.md"
    head = run(["git", "-C", str(project / "web"), "rev-parse", "HEAD"]).stdout.strip()
    h = reports.header(path)
    assert h["agent"] == "angon-w-specialist (agent_id a9b2793e59d7d1c07)"
    assert (h["repo"], h["branch"], h["head"], h["dirty"]) == ("web", "feature/0001-t", head, "yes")
    assert h["source"] == "last_message" and h["captured"].endswith("Z")
    text = path.read_text()
    assert text.startswith("# Report w_2 — task 0001\n")
    assert text.split(reports.SEPARATOR, 1)[1] == REPORT
    assert reports.capture(project, specialist_handback(project))[0] == d / "reports/w_3.md"


def test_a_stop_without_handback_is_saved_only_while_the_agent_has_no_report(project):
    d = start(project)
    assert reports.capture(project, specialist_event(project, text="Waiting."))[0] == d / "reports/w_1.md"
    assert reports.capture(project, specialist_event(project, text="Still waiting.")) == (None, None, None)
    other = {**specialist_event(project, text="Plan."), "agent_id": "other"}
    assert reports.capture(project, other)[0] == d / "reports/w_2.md"


def test_handback_after_a_waiting_stop_is_the_report(project):
    """Regression (task #0194): a mid-work stop while a background run goes on, then the SubagentHandback."""
    d = start(project)
    (project / "web/new.py").write_text("x")
    path, warning, block = reports.capture(project, specialist_event(project, text="Waiting for the test run."))
    assert (path, warning, block) == (d / "reports/w_1.md", None, None)  # a stop without handback is never gated
    path, warning, block = reports.capture(project, specialist_handback(project))
    assert (path, warning, block) == (d / "reports/w_2.md", None, None)
    assert reports.header(path)["source"] == "handback"
    assert reports.close_row(d, "w", "web", "feature/0001-t")["ok"]


def test_capture_never_overwrites_a_file_that_appears_meanwhile(project, monkeypatch):
    d = start(project)
    real = reports.next_path

    def racing(folder, prefix):
        p = real(folder, prefix)
        if not p.exists() and p.name == "w_1.md":
            p.parent.mkdir(exist_ok=True)
            p.write_text("other agent")
        return p
    monkeypatch.setattr(reports, "next_path", racing)
    path, _, _ = reports.capture(project, specialist_event(project))
    assert path == d / "reports/w_2.md" and (d / "reports/w_1.md").read_text() == "other agent"


def test_capture_other_agent_has_no_repo_fields(project):
    d = start(project)
    ev = sample("subagentstop_handback_event.json", project,
                handback_transcript(project / "t.jsonl", "analysis", brief="Read tasks/0001_t/memo.md"))
    path, warning, _ = reports.capture(project, ev)
    assert warning is None and path == d / "reports/general-purpose_1.md"
    h = reports.header(path)
    assert "repo" not in h and "branch" not in h and h["source"] == "handback"


def test_specialist_miss_warns_other_miss_is_silent(project):
    assert reports.capture(project, specialist_event(project)) == (None, "angon-w-specialist: no work task in "
                                                                         "progress with repo web; report not saved", None)
    assert reports.capture(project, sample("subagentstop_handback_event.json", project)) == (None, None, None)
    start(project)
    assert reports.capture(project, specialist_event(project, text="")) == (
        None, "angon-w-specialist: no final text (no SubagentHandback message, no last message); report not saved",
        None)


# --- format gate (ADR 0020) ---------------------------------------------------------------------------------------

REQUIRED = ("Changed", "Tests", "Contract impact", "Decision impact", "Open issues")
BAD = "## Summary\nDone.\n\n## Tests\n- 3 passed\n\n## Changed\n- src/app.py\n\n## Notes\nnone\n"


def test_headings_single_source_matches_the_specialist_template():
    template = (TOOLING / "components/specialists/agents/angon-__repo__-specialist.md").read_text()
    listed = re.findall(r"^  - `## ([^`]+)`|\{\{(repo_feature_line)\}\}", template, re.M)
    names = [a or "Feature impact" for a, _ in listed]
    assert tuple(names) == reports.REPORT_HEADINGS
    assert "`## Feature impact`" in (TOOLING / "angon/render/context.py").read_text()


def test_required_headings_follow_the_rendered_feature_line(project):
    c = cfg(project)
    enabled = ["core", "tasks", "specialists"]
    assert reports.required_headings(c, "web", enabled) == REQUIRED
    assert reports.required_headings(c, "web", enabled + ["docs"]) == reports.REPORT_HEADINGS
    c["repos"][0]["spec"] = "openspec"
    assert reports.required_headings(c, "web", enabled + ["docs"]) == REQUIRED


@pytest.mark.parametrize("text, problems", [
    (REPORT, []),
    ("## Intro\nx\n" + REPORT + "## Commit\nabc\n", []),
    (REPORT.replace("## Contract impact\nnone\n\n", ""), ["missing ## Contract impact"]),
    (REPORT.replace("## Changed", "**Changed:**"), ["missing ## Changed"]),
    ("## Tests\nx\n## Changed\nx\n## Contract impact\nx\n## Decision impact\nx\n## Open issues\nx\n",
     ["out of order: ## Tests"]),
    (BAD, ["missing ## Contract impact", "missing ## Decision impact", "missing ## Open issues",
           "out of order: ## Tests"]),
])
def test_format_problems(text, problems):
    assert reports.format_problems(text, REQUIRED) == problems


def test_optional_feature_impact_must_sit_in_its_slot():
    full = reports.REPORT_HEADINGS
    ok = REPORT.replace("## Open issues", "## Feature impact\nnone\n\n## Open issues")
    assert reports.format_problems(ok, full) == []
    assert reports.format_problems(REPORT, full) == ["missing ## Feature impact"]
    early = REPORT.replace("## Changed", "## Feature impact\nnone\n\n## Changed")
    assert reports.format_problems(early, full) == ["out of order: ## Feature impact"]


def test_block_reason_names_the_problems_and_the_fix():
    assert reports.block_reason(["missing ## Open issues"], REQUIRED) == (
        "[angon report] Your report is not in the required format: missing ## Open issues. Send the report again as "
        "your final message with these headings, in this order: ## Changed, ## Tests, ## Contract impact, "
        "## Decision impact, ## Open issues.")


def commit_on(project, rel="src/app.py", text="x = 2\n"):
    (project / "web" / rel).write_text(text)
    run(["git", "-C", str(project / "web"), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "c"])


def test_no_code_change_is_not_gated(project):
    d = start(project)
    path, warning, block = reports.capture(project, specialist_handback(project, text="Plan: 1. do it"))
    assert (path, warning, block) == (d / "reports/w_1.md", None, None)


def test_bad_report_after_a_commit_is_written_then_blocked(project):
    d = start(project)
    commit_on(project)
    path, warning, block = reports.capture(project, specialist_handback(project, text=BAD))
    assert path == d / "reports/w_1.md" and warning is None
    assert block.startswith("[angon report] Your report is not in the required format: missing ## Contract impact;")
    assert reports.header(path)["format"].startswith("off (missing ## Contract impact;")
    assert path.read_text().endswith(BAD)  # a block that never resumes the agent still leaves the report on disk


def test_restop_after_a_block_overwrites_the_blocked_file(project):
    d = start(project)
    commit_on(project)
    reports.capture(project, specialist_handback(project, text=BAD))
    restop = {**specialist_handback(project), "stop_hook_active": True}
    assert reports.capture(project, restop) == (d / "reports/w_1.md", None, None)
    assert sorted(p.name for p in (d / "reports").iterdir()) == ["w_1.md"]
    assert "format" not in reports.header(d / "reports/w_1.md") and (d / "reports/w_1.md").read_text().endswith(REPORT)


def test_restop_still_off_overwrites_with_a_warning(project):
    d = start(project)
    commit_on(project)
    reports.capture(project, specialist_handback(project, text=BAD))
    path, warning, block = reports.capture(project, {**specialist_handback(project, text=BAD), "stop_hook_active": True})
    assert (path, block) == (d / "reports/w_1.md", None) and "saved as-is to reports/w_1.md" in warning
    assert sorted(p.name for p in (d / "reports").iterdir()) == ["w_1.md"]


def test_a_blocked_file_of_another_agent_is_not_overwritten(project):
    d = start(project)
    commit_on(project)
    reports.capture(project, specialist_handback(project, text=BAD))
    other = {**specialist_handback(project), "stop_hook_active": True, "agent_id": "other"}
    assert reports.capture(project, other)[0] == d / "reports/w_2.md"


def test_dirty_tree_is_gated(project):
    start(project)
    (project / "web/new.py").write_text("x")
    assert reports.capture(project, specialist_handback(project, text=BAD))[2]


def test_restop_is_captured_as_is_with_a_warning(project):
    d = start(project)
    commit_on(project)
    ev = {**specialist_handback(project, text=BAD), "stop_hook_active": True}
    path, warning, block = reports.capture(project, ev)
    assert path == d / "reports/w_1.md" and block is None
    assert warning == ("angon-w-specialist: report format still off (missing ## Contract impact; missing ## Decision "
                       "impact; missing ## Open issues; out of order: ## Tests); saved as-is to reports/w_1.md")


def test_follow_up_without_a_new_commit_is_not_gated(project):
    d = start(project)
    commit_on(project)
    reports.capture(project, specialist_handback(project))
    assert reports.capture(project, specialist_handback(project, text="Answer: yes."))[1:] == (None, None)
    commit_on(project, text="x = 3\n")
    assert reports.capture(project, specialist_handback(project, text="Answer: yes."))[2]
    assert sorted(p.name for p in (d / "reports").iterdir()) == ["w_1.md", "w_2.md", "w_3.md"]  # w_3: blocked


def test_trunk_repo_without_a_report_is_gated_only_when_dirty(project):
    c = cfg(project)
    c["repos"][0]["workflow"] = "trunk"
    (project / ".claude/angon.config.json").write_text(json.dumps(c))
    ops.new_task(project / "tasks", project, slug="t", type="feature", repos=["web"], status="in_progress")
    commit_on(project)
    assert reports.capture(project, specialist_handback(project, text=BAD))[2] is None
    (project / "web/new.py").write_text("x")
    assert reports.capture(project, specialist_handback(project, text=BAD))[2]


def test_other_agents_are_never_gated(project):
    d = start(project)
    commit_on(project)
    ev = sample("subagentstop_handback_event.json", project,
                handback_transcript(project / "t.jsonl", BAD, brief="tasks/0001_t"))
    assert reports.capture(project, ev) == (d / "reports/general-purpose_1.md", None, None)


# --- hook -------------------------------------------------------------------------------------------------------

def test_hook_writes_the_report_and_prints_nothing(project):
    d = start(project)
    proc = hook(project, specialist_event(project))
    assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
    assert (d / "reports/w_1.md").exists()


def test_hook_warns_as_system_message(project):
    proc = hook(project, specialist_event(project))
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {"systemMessage": "[angon report] angon-w-specialist: no work task in progress "
                                                        "with repo web; report not saved"}


@pytest.mark.parametrize("stdin", ["not json", "[]", "{}", json.dumps({"agent_type": 5})])
def test_hook_fails_open_silently(project, stdin):
    start(project)
    proc = hook(project, stdin)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


def test_hook_blocks_a_bad_report_with_a_decision(project):
    start(project)
    commit_on(project)
    proc = hook(project, specialist_handback(project, text=BAD))
    assert proc.returncode == 0 and proc.stderr == ""
    out = json.loads(proc.stdout)
    assert out["decision"] == "block" and out["reason"].startswith("[angon report] Your report is not in the required")


def test_hook_without_a_config_warns_and_writes_nothing(tmp_path):
    proc = hook(tmp_path, specialist_event(tmp_path))
    assert proc.returncode == 0 and "[angon report]" in proc.stdout and not (tmp_path / "tasks").exists()
