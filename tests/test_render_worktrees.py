"""Render for a git root with repos[].worktrees (ADR 0029 decisions 9 and 10, task 0212): git permission rules per
slot, the specialist's worktree wording and the repo rule glob; repos without the key render as before."""
import json
import subprocess
import sys

import pytest

import golden
from angon.render.context import git_paths
from conftest import git_repo


def test_git_paths_lists_the_slots_after_the_repo_path():
    cfg = {"repos": [{"name": "api", "path": "api", "git_root": "api", "worktrees": 2},
                     {"name": "web", "path": "mono/web", "git_root": "mono", "worktrees": 3},
                     {"name": "plain", "path": "plain", "git_root": "plain"}]}
    assert git_paths(cfg, cfg["repos"][0]) == ["api", "worktrees/api-1", "worktrees/api-2"]
    assert git_paths(cfg, cfg["repos"][1]) == ["mono/web", "worktrees/mono-1/web", "worktrees/mono-2/web",
                                               "worktrees/mono-3/web"]
    assert git_paths(cfg, cfg["repos"][2]) == ["plain"]


def render_levels(project, level):
    git_repo(project.root / "svc-api", {"app.py": "x\n"})
    git_repo(project.root / "svc-web", {"a.js": "x\n"})
    project.config(components=["core", "tasks", "git-guard", "permissions", "specialists"], repos=[
        {"name": "svc-api", "alias": "api", "path": "svc-api", "tech": ["python"], "stacks": [],
         "test_command": "pytest", "git": level, "worktrees": 2},
        {"name": "svc-web", "alias": "web", "path": "svc-web", "tech": ["js"], "stacks": [], "test_command": "npm test",
         "git": "push"}])
    project.angon("render")
    return json.loads(project.read(".claude/settings.json"))["permissions"]


@pytest.mark.parametrize("level", ["ask", "commit", "push"])
def test_slot_git_rules_follow_the_repo_level(project, level):
    perms = render_levels(project, level)
    allow, ask = perms["allow"], perms.get("ask", [])
    for k in (1, 2):
        slot = f"git -C worktrees/svc-api-{k}"
        assert f"Bash({slot} status *)" in allow and f"Bash({slot} rev-parse *)" in allow
        assert (f"Bash({slot} commit *)" in allow) == (level != "ask")
        assert (f"Bash({slot} commit *)" in ask) == (level == "ask")
        assert (f"Bash({slot} add *)" in allow) == (level != "ask")
        assert (f"Bash({slot} push *)" in allow) == (level == "push")
        assert (f"Bash({slot} push *)" in ask) == (level != "push")
    rules = json.dumps(perms)
    assert "worktrees/svc-api-3" not in rules and "worktrees/svc-web" not in rules


def test_the_key_changes_only_its_repo_files(tmp_path):
    """Golden criterion: the shop renders the same with `worktrees: 2` on `api`, except the config, the settings
    (additions only) and api's specialist and rule files."""
    base = golden.snapshot(golden.render_case("shop", tmp_path / "a"))
    keyed_dir = golden.render_case("shop", tmp_path / "b")
    path = keyed_dir / ".claude/angon.config.json"
    cfg = json.loads(path.read_text())
    next(r for r in cfg["repos"] if r["name"] == "api")["worktrees"] = 2
    path.write_text(json.dumps(cfg, indent=2))
    subprocess.run([sys.executable, str(golden.ROOT / "scripts/angon.py"), "--project-dir", str(keyed_dir), "render"],
                   check=True, capture_output=True)
    keyed = golden.snapshot(keyed_dir)
    changed = {k for k in base.keys() | keyed.keys() if base.get(k) != keyed.get(k)}
    assert changed <= {".claude/angon.config.json", ".claude/settings.json", ".claude/angon/manifest.json",
                       ".claude/agents/angon-api-specialist.md", ".claude/rules/angon-repo-api.md", "CLAUDE.md"}
    assert {".claude/settings.json", ".claude/agents/angon-api-specialist.md",
            ".claude/rules/angon-repo-api.md", "CLAUDE.md"} <= changed
    writers = "Repos can be worked on in parallel, never with two writers in one repo."
    assert writers in base["CLAUDE.md"].decode() and writers not in keyed["CLAUDE.md"].decode()
    assert ("never with two writers in one checkout: a repo with `repos[].worktrees` (api) takes one writer per task "
            "slot (`worktrees/<root>-<k>/`, named in the brief)") in keyed["CLAUDE.md"].decode()
    before, after = (json.loads(s[".claude/settings.json"]) for s in (base, keyed))
    for key, rules in before["permissions"].items():
        assert all(rule in after["permissions"][key] for rule in rules)
    added = [r for r in after["permissions"]["allow"] if r not in before["permissions"]["allow"]]
    assert added and all("worktrees/api-" in r for r in added)
    agent = keyed[".claude/agents/angon-api-specialist.md"].decode()
    assert "Write only inside the worktree named in your brief (`worktrees/api-<k>/`)" in agent
    assert "never the main checkout `api/`" in agent
    assert "git -C worktrees/api-<k> ..." in agent
    rule = keyed[".claude/rules/angon-repo-api.md"].decode()
    assert '  - "api/**"\n  - "worktrees/api-*/**"\n---' in rule


def test_a_part_gets_its_prefix_in_the_specialist_and_rule(project):
    git_repo(project.root / "mono", {"web/x.ts": "x\n", "api/a.py": "x\n"})
    project.config(components=["core", "tasks", "specialists", "permissions"], repos=[
        {"name": "web", "path": "mono/web", "tech": ["ts"], "stacks": [], "test_command": "npm test", "worktrees": 2},
        {"name": "api", "path": "mono/api", "tech": ["py"], "stacks": [], "test_command": "pytest", "worktrees": 2}])
    project.angon("render")
    agent = project.read(".claude/agents/angon-web-specialist.md")
    assert "(`worktrees/mono-<k>/web/`)" in agent and "never the main checkout `mono/web/`" in agent
    assert '  - "mono/web/**"\n  - "worktrees/mono-*/web/**"' in project.read(".claude/rules/angon-repo-web.md")
    allow = json.loads(project.read(".claude/settings.json"))["permissions"]["allow"]
    assert "Bash(git -C worktrees/mono-2/web status *)" in allow
    assert not any(r.startswith("Bash(git -C worktrees/mono-1 ") for r in allow)
