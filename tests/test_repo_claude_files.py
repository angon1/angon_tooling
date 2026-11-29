"""Repo-level Claude files that do not apply when claude runs from project_dir: discover and render warn (task #0177)."""
import json

from angon.config.discover import repo_claude_warning
from conftest import TWO_REPOS, git_repo

IGNORED = {".claude/settings.json": '{"hooks": {}}', ".mcp.json": '{"mcpServers": {}}',
           ".claude/agents/reviewer.md": "---\nname: reviewer\n---\n"}
LOADED = {"CLAUDE.md": "# rules\n", ".claude/rules/style.md": "x\n"}


def test_the_warning_names_each_file_and_its_target(tmp_path):
    git_repo(tmp_path / "svc", IGNORED)
    text = repo_claude_warning(tmp_path / "svc", "svc")
    assert text.startswith("svc: ") and "\n" not in text
    assert "Claude Code 2.1.302-2.1.332" in text and text.endswith("; the repo files stay as they are")
    for part in (".claude/settings.json (copy to config `permissions`, hooks/env in "
                 "angon_local/components/<name>/settings.json)", ".mcp.json (copy to project_dir/.mcp.json)",
                 ".claude/agents/ (copy to angon_local/components/<name>/agents/)"):
        assert part in text
    assert "->" not in text  # reads as "move the tracked file"; the repo file stays


def test_only_the_present_files_are_named(tmp_path):
    git_repo(tmp_path / "svc", {".mcp.json": "{}"})
    text = repo_claude_warning(tmp_path / "svc", "svc")
    assert ".mcp.json" in text and "settings.json" not in text and "agents/" not in text


def test_claude_md_and_rules_give_no_warning(tmp_path):
    git_repo(tmp_path / "svc", {**LOADED, ".claude/settings.local.json": "{}"})
    assert repo_claude_warning(tmp_path / "svc", "svc") is None


def test_discover_reports_the_warning_per_repo(project):
    git_repo(project.root / "svc-api", IGNORED)
    git_repo(project.root / "svc-web", LOADED)
    repos = {r["name"]: r for r in json.loads(project.angon("discover").stdout)["repos"]}
    assert repos["svc-api"]["claude_warning"].startswith("svc-api: ")
    assert "claude_warning" not in repos["svc-web"]


def test_render_warns_once_per_repo(project):
    git_repo(project.root / "svc-api", IGNORED)
    git_repo(project.root / "svc-web", LOADED)
    project.config(repos=TWO_REPOS)
    out = project.angon("render").stdout
    lines = [line for line in out.splitlines() if "2.1.302" in line]
    assert len(lines) == 1 and lines[0].startswith("warning: svc-api: ")
    assert ".mcp.json (copy to project_dir/.mcp.json)" in lines[0]
