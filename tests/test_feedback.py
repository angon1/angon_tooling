"""/angon-feedback (task #0175): human entries the stats parser reads, the local export (order, blocks, privacy, cap),
`installed_at` in the manifest."""
import json
import re
from pathlib import Path

import pytest

from angon import feedback
from angon.tasks import stats
from conftest import Project

SECRETS = ("build-07.acme-internal.example", "/home/jdoe/clients/acme-billing", "Migrate ACME invoices to Stripe",
           "sk-live-4f9a8b7c6d5e", "clientx-deploy", "acme-api", "s3ss10n1")


def write(root, rel, text):
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)


def task(root, tid, slug, title, created, closed=None):
    meta = {"id": tid, "slug": slug, "title": title, "type": "feature", "status": "done" if closed else "in_progress",
            "created": created, "updated": closed or created, "parent": None, "depends_on": [], "touched": []}
    if closed:
        meta["closed"] = closed
    write(root, f"tasks/{tid}_{slug}/task.json", json.dumps(meta))


@pytest.fixture
def seeded(tmp_path):
    """A project whose config, tasks, CLAUDE.local.md, angon_local and state carry the SECRETS strings."""
    root = tmp_path
    write(root, ".claude/angon.config.json", json.dumps({
        "schema_version": 3, "project_name": "acme", "packages": ["recommended", "my-own"], "components": ["core"],
        "repos": [{"name": "acme-api", "path": SECRETS[1], "stacks": ["python-uv", "own-stack"],
                   "test_command": f"pytest --host {SECRETS[0]}"}]}))
    write(root, ".claude/angon/manifest.json", json.dumps({
        "installed_at": "2026-11-01T10:00:00", "first_rendered_at": "2026-11-01T10:20:00",
        "components": ["core", "tasks", SECRETS[4]],
        "local_overrides": {"components/tasks/skills/angon-next/SKILL.md": "ab12"}}))
    task(root, "0001", "old", "before install", "2026-10-01T09:00:00", "2026-10-02T09:00:00")
    task(root, "0002", "acme_invoices", SECRETS[2], "2026-11-01T10:30:00", "2026-11-01T12:00:00")
    write(root, "CLAUDE.local.md", f"# local\nSTRIPE_KEY={SECRETS[3]}\nuse {SECRETS[0]}\n")
    write(root, f"angon_local/components/{SECRETS[4]}/component.json", "{}")
    write(root, "angon_local/components/tasks/component.json", "{}")  # an override of upstream: not an own component
    write(root, ".claude/angon/state/patterns.json", json.dumps({
        "version": 1, "since": "2026-11-01", "sessions": 3, "recent": [SECRETS[6]], "keys": {
            f"ssh {SECRETS[0]}": {"calls": 5, "sessions": 2, "recent": [SECRETS[6]], "first": "2026-11-03",
                                  "last": "2026-11-05", "shown": 1}}}))
    write(root, "notes/angon_feedback.md", "# Tooling feedback\n"
          "- 2026-10-15 [hook] before the install, left out\n"
          f"- 2026-11-02 [skill|hook] angon-next ignored {SECRETS[1]} and {SECRETS[2]} → x\n"
          f"- 2026-11-03 [{SECRETS[5]}] the repo {SECRETS[5]} on {SECRETS[0]}: {SECRETS[3]}\n")
    return root


def section(text, heading):
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert m, f"no section {heading}"
    return m.group(1)


def test_a_human_entry_is_one_line_the_stats_parser_reads_with_a_category_split(tmp_path):
    line = feedback.add_entry(tmp_path, ["skill", "hook"], "annoying", "human", "the skill\nasked twice",
                              today="2026-11-29")
    assert line == "- 2026-11-29 [skill|hook] (annoying, human) the skill asked twice"
    feedback.add_entry(tmp_path, ["hook"], "positive", "human", "fast", today="2026-11-29")
    assert (tmp_path / "notes/angon_feedback.md").read_text().splitlines() == [
        line, "- 2026-11-29 [hook] (positive, human) fast"]
    fb = stats.collect_stats(tmp_path, "2026-11-30T00:00:00")["outcome"]["feedback"]
    assert fb["entries"] == 2
    assert {c: v["n"] for c, v in fb["by_category"].items()} == {"hook": 2, "skill": 1}


def test_add_refuses_an_unknown_category_or_severity(tmp_path):
    with pytest.raises(ValueError, match="category"):
        feedback.add_entry(tmp_path, ["skill", "acme"], "minor", "human", "x")
    with pytest.raises(ValueError, match="severity"):
        feedback.add_entry(tmp_path, ["skill"], "urgent", "human", "x")
    assert not (tmp_path / "notes").exists()


def test_the_cli_adds_an_entry_and_writes_the_export(tmp_path):
    project = Project(tmp_path)
    out = project.angon("feedback", "add", "--category", "skill|map", "--severity", "minor", "map is long").stdout
    assert re.match(r"- \d{4}-\d\d-\d\d \[skill\|map\] \(minor, human\) map is long", out)
    out = project.angon("feedback", "export").stdout
    assert "notes/angon_feedback_export.md" in out
    text = project.read("notes/angon_feedback_export.md")
    assert "map is long" in section(text, "Feedback entries")
    assert "gh " not in out and "gh " not in text  # it prints no send command


def test_the_export_has_the_form_headings_in_order_with_the_feedback_first(seeded):
    text = feedback.build_export(seeded)
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert headings == list(feedback.FORM_HEADINGS)
    assert headings[0] == "Feedback entries"
    head = text[:text.index("## Feedback entries")]
    assert "nothing was sent" in head.lower() and "public" in head.lower()
    assert "review" in section(text, "Feedback entries").lower()


def test_the_export_carries_the_numbers(seeded):
    text = feedback.build_export(seeded)
    versions = section(text, "Versions")
    assert feedback.tooling_version() in versions and "Python" in versions and "Claude Code" in versions
    assert "recommended" in versions and "my-own" not in versions  # only angon package/preset names
    assert "repos: 1" in versions and "python-uv" in versions and "own-stack" not in versions
    usage = section(text, "Install and usage")
    assert "2026-11-01T10:00:00" in usage
    assert "first render: 20 min" in usage
    assert "first task created: 30 min" in usage and "first task closed: 120 min" in usage
    assert "since: 2026-11-01" in usage and "sessions: 3 (upper bound)" in usage
    process = json.loads(re.search(r"```json\n(.*?)```", section(text, "Process numbers"), re.S).group(1))
    assert process["process"]["closed"] == 2
    assert process["outcome"]["feedback"]["by_category"]["other"]["n"] == 1  # an unknown category is folded
    patterns = json.loads(re.search(r"```json\n(.*?)```", section(text, "Patterns"), re.S).group(1))
    assert patterns["keys"] == [{"key": "ssh", "has_second": True, "calls": 5, "sessions": 2, "shown": 1,
                                 "first_day": 2}]
    local = section(text, "Local changes")
    assert "CLAUDE.local.md lines: 3" in local
    assert "upstream overrides: 1" in local and "components/tasks/skills/angon-next/SKILL.md" in local
    assert "own local components: 1" in local
    assert "- [ ] I reviewed" in section(text, "Checklist")


def test_feedback_before_the_install_is_left_out_with_a_count(seeded):
    """Review M7 §6 (task #0187): not dropped without a word; no line when nothing is left out."""
    fb = section(feedback.build_export(seeded), "Feedback entries")
    assert "2026-10-15" not in fb and "left out: 1 entries dated before the install" in fb
    write(seeded, "notes/angon_feedback.md", "- 2026-11-02 [hook] after\n")
    assert "left out" not in feedback.build_export(seeded)


def test_process_numbers_count_severity_and_source(seeded):
    """Task #0187: entries without `(severity, source)` (the agent rule's form) count as unknown."""
    feedback.add_entry(seeded, ["skill"], "blocker", "human", "x", today="2026-11-04")
    feedback.add_entry(seeded, ["hook"], "minor", "agent", "y", today="2026-11-04")
    text = feedback.build_export(seeded)
    fb = json.loads(re.search(r"```json\n(.*?)```", section(text, "Process numbers"), re.S).group(1))["outcome"]["feedback"]
    assert fb["by_severity"] == {"blocker": 1, "minor": 1, "unknown": 3}
    assert fb["by_source"] == {"human": 1, "agent": 1, "unknown": 3}


def test_privacy_seeded_strings_appear_only_in_the_feedback_section(seeded):
    text = feedback.build_export(seeded)
    fb = section(text, "Feedback entries")
    outside = text.replace(fb, "")
    assert SECRETS[0] in fb and SECRETS[2] in fb  # the review section is verbatim
    leaked = [s for s in SECRETS + ("before install",) if s in outside]
    assert not leaked


def test_two_thousand_entries_stay_under_the_cap_with_a_truncation_line(seeded):
    lines = [f"- 2026-11-{10 + i % 19:02d} [hook] entry {i:04d} " + "x" * 80 for i in range(2000)]
    write(seeded, "notes/angon_feedback.md", "\n".join(sorted(lines)) + "\n")
    text = feedback.build_export(seeded)
    assert len(text) <= feedback.CAP
    m = re.search(r"truncated: (\d+) entries", text)
    assert m and 0 < int(m.group(1)) < 2000
    newest = sorted(lines)[-1]
    assert newest in text and sorted(lines)[0] not in text


def test_write_export_writes_the_notes_file(seeded):
    path = feedback.write_export(seeded)
    assert path == seeded / "notes/angon_feedback_export.md"
    assert path.read_text().startswith("# angon feedback export")


def test_bootstrap_writes_installed_at_and_render_carries_it_over(tmp_path):
    project = Project(tmp_path)
    project.angon("bootstrap")
    installed = json.loads(project.read(".claude/angon/manifest.json"))["installed_at"]
    project.config()
    project.angon("render")
    first = json.loads(project.read(".claude/angon/manifest.json"))
    assert first["installed_at"] == installed and first["first_rendered_at"] == first["rendered_at"]
    project.angon("render")
    again = json.loads(project.read(".claude/angon/manifest.json"))
    assert again["installed_at"] == installed and again["first_rendered_at"] == first["first_rendered_at"]


def test_a_render_over_an_older_manifest_does_not_invent_the_dates(tmp_path):
    project = Project(tmp_path)
    project.config()
    write(tmp_path, ".claude/angon/manifest.json", json.dumps({"rendered_at": "2026-10-01T09:00:00", "files": []}))
    project.angon("render")
    manifest = json.loads(project.read(".claude/angon/manifest.json"))
    assert manifest["installed_at"] is None and manifest["first_rendered_at"] is None


def test_the_skill_ships_in_core_and_names_no_send_command():
    skill = (Path(feedback.__file__).resolve().parents[1] / "components/core/skills/angon-feedback/SKILL.md").read_text()
    core = json.loads((Path(feedback.__file__).resolve().parents[1] / "components/core/component.json").read_text())
    assert "angon-feedback" in core["skills"]
    assert "gh " not in skill and "curl" not in skill
    assert "angon.py feedback add" in skill and "angon.py feedback export" in skill
    assert re.search(r"never (send|post)", skill, re.I)
