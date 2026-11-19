"""Subagent report capture (ADR 0018, task #0107): the SubagentStop hook writes the final report into the task dir.
Samples in tests/samples/ are trimmed from a live Claude Code 2.1.328 probe (task #0107 logs)."""
import json
import sys
from pathlib import Path

import pytest

from angon.tasks import ops, reports
from conftest import TOOLING, git_repo, run
from test_contracts_check import branch

SAMPLES = Path(__file__).parent / "samples"
HOOK = TOOLING / "modules/tasks/hooks/report_capture.py"
REPORT = "## Changed\n- src/app.py\n\n## Tests\n- 3 passed\n"


def sample(name, project, transcript=None):
    ev = json.loads((SAMPLES / name).read_text())
    ev["cwd"] = str(project)
    ev["agent_transcript_path"] = str(transcript or project / "missing.jsonl")
    return ev


def handback_transcript(path, message, stray=None):
    """The probe's transcript tail with `message` as the handback text (and an earlier stray text message)."""
    lines = (SAMPLES / "subagentstop_handback_tail.jsonl").read_text().splitlines()
    lines[1] = lines[1].replace('"message": "REPORT"', f'"message": {json.dumps(message)}')
    if stray is not None:
        lines.insert(1, json.dumps({"type": "assistant", "message": {"role": "assistant",
                                                                     "content": [{"type": "text", "text": stray}]}}))
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def project(tmp_path):
    """Repos web (alias w) and api; no task yet."""
    cfg = {"repos": [{"name": "web", "alias": "w", "path": "web"}, {"name": "api", "path": "api"}],
           "conventions": {"base_branch": "main"}, "modules": ["tasks", "specialists"]}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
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
                                        (("a", "b"), "2 work tasks in progress with repo web (0001, 0002)")])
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


def test_other_agents_need_exactly_one_task_and_are_silent_otherwise(project):
    assert reports.target(project / "tasks", cfg(project), "general-purpose") is None
    d = start(project)
    assert reports.target(project / "tasks", cfg(project), "general-purpose") == (d, "general-purpose", None)
    assert reports.target(project / "tasks", cfg(project), "my:plugin agent") == (d, "my_plugin_agent", None)
    start(project, "other", repos=("api",))
    assert reports.target(project / "tasks", cfg(project), "general-purpose") is None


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
    path, warning = reports.capture(project, specialist_event(project))
    assert warning is None and path == d / "reports/w_2.md"
    head = run(["git", "-C", str(project / "web"), "rev-parse", "HEAD"]).stdout.strip()
    h = reports.header(path)
    assert h["agent"] == "angon-w-specialist (agent_id a9b2793e59d7d1c07)"
    assert (h["repo"], h["branch"], h["head"], h["dirty"]) == ("web", "feature/0001-t", head, "yes")
    assert h["source"] == "last_message" and h["captured"].endswith("Z")
    text = path.read_text()
    assert text.startswith("# Report w_2 — task 0001\n")
    assert text.split(reports.SEPARATOR, 1)[1] == REPORT
    assert reports.capture(project, specialist_event(project))[0] == d / "reports/w_3.md"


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
    path, _ = reports.capture(project, specialist_event(project))
    assert path == d / "reports/w_2.md" and (d / "reports/w_1.md").read_text() == "other agent"


def test_capture_other_agent_has_no_repo_fields(project):
    d = start(project)
    ev = sample("subagentstop_handback_event.json", project, handback_transcript(project / "t.jsonl", "analysis"))
    path, warning = reports.capture(project, ev)
    assert warning is None and path == d / "reports/general-purpose_1.md"
    h = reports.header(path)
    assert "repo" not in h and "branch" not in h and h["source"] == "handback"


def test_specialist_miss_warns_other_miss_is_silent(project):
    assert reports.capture(project, specialist_event(project)) == (None, "angon-w-specialist: no work task in "
                                                                         "progress with repo web; report not saved")
    assert reports.capture(project, sample("subagentstop_handback_event.json", project)) == (None, None)
    start(project)
    assert reports.capture(project, specialist_event(project, text="")) == (
        None, "angon-w-specialist: no final text (no SubagentHandback message, no last message); report not saved")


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


def test_hook_without_a_config_warns_and_writes_nothing(tmp_path):
    proc = hook(tmp_path, specialist_event(tmp_path))
    assert proc.returncode == 0 and "[angon report]" in proc.stdout and not (tmp_path / "tasks").exists()
