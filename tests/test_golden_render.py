import json
import re

import pytest

import golden

# every intended difference from the baseline (tests/golden/render_<case>.json), re-recorded at each milestone close
EXPECTED = {  # task #0114: close gate fixes after the M4 review
    ".claude/angon/lib/angon/tasks/gate.py": "changed",
    ".claude/angon/lib/angon/tasks/ops.py": "changed",
    ".claude/skills/angon-new-task/SKILL.md": "changed",
    ".claude/angon/hooks/report_capture.py": "changed",
    ".claude/angon/lib/angon/tasks/reports.py": "changed",
    ".claude/angon/hooks/git_guard.py": "changed",  # task #0127: core.hooksPath on commit
    ".claude/agents/angon-api-specialist.md": "changed",  # task #0127: run_in_background for long suites
    ".claude/agents/angon-web-specialist.md": "changed",  # task #0132: rules only in the repo rule, a pointer here
    ".claude/angon/lib/angon/prs.py": "changed",  # task #0128: comment names components/tasks/bin/prchecks
    ".claude/angon/lib/angon/components.py": "changed",  # task #0128: validator over several roots, load_merged
    ".claude/angon/hooks/tooling_guard.py": "changed",  # task #0128: texts naming angon_local/components/...
    ".claude/rules/angon-tooling.md": "changed",
    ".claude/skills/angon-start/SKILL.md": "changed",
    # task #0129: entry-script logic moved into the library; the rendered entry scripts are thin
    ".claude/angon/lib/angon/guards/__init__.py": "added",
    ".claude/angon/lib/angon/guards/tooling.py": "added",
    ".claude/angon/lib/angon/guards/tmp.py": "added",
    ".claude/angon/hooks/tmp_guard.py": "changed",
    ".claude/angon/lib/angon/guards/env.py": "added",
    ".claude/angon/lib/angon/guards/git.py": "added",
    ".claude/angon/lib/angon/overlay.py": "added",
    ".claude/angon/lib/angon/status.py": "added",
    ".claude/angon/hooks/session_status.py": "changed",
    ".claude/angon/lib/angon/context.py": "added",
    ".claude/angon/lib/angon/usage_guard.py": "added",
    ".claude/angon/lib/angon/hud.py": "changed",
    ".claude/angon/hooks/context_monitor.py": "changed",
    ".claude/angon/lib/angon/tasks/cli.py": "added",
    ".claude/angon/bin/roadmap.py": "changed",
    ".claude/angon/lib/angon/tasks/fresh_main.py": "added",
    ".claude/angon/lib/angon/tasks/prchecks.py": "added",
    ".claude/angon/bin/fresh_main.py": "changed",
    ".claude/angon/bin/prchecks": "changed",
    ".claude/angon/lib/angon/env/__init__.py": "added",
    ".claude/angon/lib/angon/env/envrun.py": "added",
    ".claude/angon/lib/angon/db/__init__.py": "added",
    ".claude/angon/lib/angon/db/mcp.py": "added",
    ".claude/angon/lib/angon/db/dbmap.py": "added",
    ".claude/angon/lib/angon/maps/__init__.py": "added",
    ".claude/angon/lib/angon/maps/code_index.py": "added",
    ".claude/angon/bin/code_index.py": "changed",
    # task #0135: scripts/angon.py logic moved into angon/config and angon/render
    ".claude/angon/lib/angon/config/__init__.py": "added",
    ".claude/angon/lib/angon/config/base.py": "added",
    ".claude/angon/lib/angon/config/load.py": "added",
    ".claude/angon/lib/angon/render/__init__.py": "added",
    ".claude/angon/lib/angon/render/overlay.py": "added",
    ".claude/angon/lib/angon/render/githooks.py": "added",
    ".claude/angon/lib/angon/render/context.py": "added",
    ".claude/angon/lib/angon/render/settings.py": "added",
    ".claude/angon/lib/angon/render/plan.py": "added",
    ".claude/angon/lib/angon/render/commands.py": "added",
    ".claude/angon/lib/angon/config/discover.py": "added",
    ".claude/angon/lib/angon/config/export_setup.py": "added",
    ".claude/angon/lib/angon/cli.py": "changed",
    # task #0130: schema 3 (repos[].profiles -> stacks, repos[].stack -> tech) and the stack/tech wording
    ".claude/angon.config.json": "changed",  # input: the migrated config
    ".claude/rules/angon-repo-api.md": "changed",
    ".claude/rules/angon-repo-web.md": "changed",
    ".claude/skills/angon-adopt/SKILL.md": "changed",
    ".claude/skills/angon-init/SKILL.md": "changed",
    "CLAUDE.md": "changed",  # Repos table column "tech", specialists fragment
    # task #0137: packages.json resolver
    ".claude/angon/lib/angon/packages.py": "added",
    ".claude/angon/lib/angon/manifest.py": "added",  # instance readers take the enabled components from the manifest
    ".claude/settings.json": "changed",  # canonical component order (packages.json): hook order
    ".claude/angon/lib/angon/contracts/check.py": "changed",  # task #0137: vocabulary in a docstring
    ".claude/angon/lib/angon/render/state.py": "added",  # task #0131: render prunes .claude/angon/state/ (ADR 0022)
}
# task #0137: vocabulary module -> component in the generated header and the prose; every rendered file of these
# kinds changes (the before/after line diff is in tasks/0137_*/logs/render_diff_c3_*.txt)
VOCAB = re.compile(r"^(\.claude/(skills|agents|rules)/.+\.md|CLAUDE\.md|angon-get-fresh-main\.sh|(.+/)?docs/db/README\.md"
                   r"|[^/]+/\.git/hooks/(commit-msg|pre-commit|pre-push))$")
VOCAB_COUNT = {"shop": 30, "playground": 34}
# intended render differences whose paths depend on the case, e.g. {"shop": {".claude/agents/angon-api-specialist.md": "changed"}}
PER_CASE = {"shop": {".claude/angon/bin/tasks.py": "changed",  # playground overrides tasks.py in angon_local/
                     ".claude/agents/angon-worker-specialist.md": "changed",
                     ".claude/rules/angon-repo-worker.md": "changed"},  # task #0130: stack/tech wording
            "playground": {".claude/agents/angon-docs-specialist.md": "changed",
                           ".claude/rules/angon-repo-docs.md": "changed",  # task #0130: stack/tech wording
                           # task #0129: thin entry scripts of the env and db modules (enabled here only)
                           ".claude/angon/hooks/env_guard.py": "changed",
                           ".claude/angon/bin/envrun": "changed",
                           ".claude/angon/bin/dbmcp": "changed",
                           ".claude/angon/bin/dbmap.py": "changed"}}
# changed inputs of one case (not render output), e.g. {"playground": {"angon_local/...": "changed"}}
INPUTS = {"playground": {  # task #0128: angon_local/modules/ -> angon_local/components/, module.json -> component.json
    "angon_local/modules/journeys/claude.md": "removed",
    "angon_local/modules/journeys/module.json": "removed",
    "angon_local/modules/journeys/skills/journey-map/SKILL.md": "removed",
    "angon_local/modules/tasks/bin/tasks.py": "removed",
    "angon_local/components/journeys/claude.md": "added",
    "angon_local/components/journeys/component.json": "added",
    "angon_local/components/journeys/skills/journey-map/SKILL.md": "added",
    "angon_local/components/tasks/bin/tasks.py": "added",
}}


@pytest.mark.parametrize("case", golden.CASES)
def test_render_differs_from_baseline_only_as_expected(case, tmp_path):
    baseline = json.loads((golden.GOLDEN / f"render_{case}.json").read_text())
    now = golden.snapshot(golden.render_case(case, tmp_path / "p"))
    vocab = {p: "changed" for p in baseline if VOCAB.match(p)}
    assert len(vocab) == VOCAB_COUNT[case]
    assert golden.diff(baseline, now) == {**EXPECTED, **PER_CASE.get(case, {}), **vocab, **INPUTS.get(case, {})}


def test_snapshot_does_not_depend_on_the_render_date(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d, day in ((a, "2030-01-02"), (b, "2031-05-06")):
        d.mkdir()
        (d / "map.md").write_text(f"Updated: {day}\n")
    assert golden.snapshot(a, today="2030-01-02") == golden.snapshot(b, today="2031-05-06")


def test_shop_renders_the_same_from_packages_or_its_components_reversed(tmp_path):
    """ADR 0021 (task #0137): the config is a set; packages are sugar for the components they hold."""
    import subprocess
    import sys
    from make_fixture import make_fixture
    a = golden.render_case("shop", tmp_path / "a")
    b = make_fixture(tmp_path / "b")["project_dir"]
    path = b / ".claude/angon.config.json"
    cfg = json.loads(path.read_text())
    assert cfg["packages"] == ["tasks", "guards", "specialists", "maps", "docs"] and "components" not in cfg
    enabled = json.loads((a / ".claude/angon/manifest.json").read_text())["components"]
    path.write_text(json.dumps({**cfg, "packages": [], "components": enabled[::-1]}))
    subprocess.run([sys.executable, str(golden.ROOT / "scripts/angon.py"), "--project-dir", str(b), "render"],
                   check=True, capture_output=True)
    snap_a, snap_b = golden.snapshot(a), golden.snapshot(b)
    assert snap_a.pop(".claude/angon.config.json") != snap_b.pop(".claude/angon.config.json")
    assert snap_a == snap_b
