import json

import pytest

import golden

# every intended difference from the baseline (tests/golden/render_<case>.json), re-recorded at each milestone close
# re-recorded at M5a close, task #0141 (2026-11-23)
EXPECTED = {
    ".claude/angon/lib/angon/render/commands.py": "changed",  # #0142: render after a vanished component
    ".claude/angon/lib/angon/config/load.py": "changed",  # #0142: MIGRATE_FROM_2 follows the CHANGELOG order
    ".claude/angon/lib/angon/guards/tmp.py": "changed",  # #0144: word-start temp roots, mktemp as a command
    ".claude/angon/lib/angon/guards/tooling.py": "changed",  # #0144: checkout/switch allowed, cd-relative paths
    ".claude/angon/lib/angon/tasks/gate.py": "changed",  # #0144: VERSION is not code for test-paths
    ".claude/angon/lib/angon/hud.py": "changed",  # #0145: usage warn levels are constants
    ".claude/angon/lib/angon/usage.py": "changed",  # #0145: usage warn levels are constants
    ".claude/angon/lib/angon/usage_guard.py": "changed",  # #0145: usage warn levels are constants
    ".claude/angon/lib/angon/tasks/stats.py": "changed",  # #0145: no fix-within-14-days metric
    ".claude/angon/lib/angon/tasks/cli.py": "changed",  # #0145: stats help without that metric
}
# intended render differences whose paths depend on the case, e.g. {"shop": {".claude/agents/angon-api-specialist.md": "changed"}}
PER_CASE = {}
# changed inputs of one case (not render output), e.g. {"playground": {"angon_local/...": "changed"}}
INPUTS = {}


@pytest.mark.parametrize("case", golden.CASES)
def test_render_differs_from_baseline_only_as_expected(case, tmp_path):
    baseline = json.loads((golden.GOLDEN / f"render_{case}.json").read_text())
    now = golden.snapshot(golden.render_case(case, tmp_path / "p"))
    assert golden.diff(baseline, now) == {**EXPECTED, **PER_CASE.get(case, {}), **INPUTS.get(case, {})}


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
