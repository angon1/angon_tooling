import json

import pytest

import golden
from conftest import TOOLING

# every intended difference from the baseline (tests/golden/render_<case>.json), re-recorded at each milestone close
EXPECTED = {
    ".claude/angon/bin/roadmap.py": "added",
    ".claude/angon/lib/angon/tasks/roadmap.py": "added",
    ".claude/angon/lib/angon/tasks/roadmap_render.py": "added",
}
# changed inputs of one case (not render output), e.g. {"playground": {"angon_local/...": "changed"}}
INPUTS = {
    "playground": {
        "Makefile": "changed",
        ".claude/skills/angon-ops-setup/SKILL.md": "changed",
        ".claude/skills/angon-ops/SKILL.md": "changed",
    }
}


@pytest.mark.parametrize("case", golden.CASES)
def test_render_differs_from_baseline_only_as_expected(case, tmp_path):
    baseline = json.loads((golden.GOLDEN / f"render_{case}.json").read_text())
    now = golden.snapshot(golden.render_case(case, tmp_path / "p"))
    assert golden.diff(baseline, now) == {**EXPECTED, **INPUTS.get(case, {})}


def test_snapshot_does_not_depend_on_the_render_date(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d, day in ((a, "2030-01-02"), (b, "2031-05-06")):
        d.mkdir()
        (d / "map.md").write_text(f"Updated: {day}\n")
    assert golden.snapshot(a, today="2030-01-02") == golden.snapshot(b, today="2031-05-06")
