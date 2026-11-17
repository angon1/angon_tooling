import json

import pytest

import golden
from conftest import TOOLING

LIB = ".claude/angon/lib/angon/"
# every intended difference from the baseline recorded before M2 (tests/golden/render_<case>.json)
EXPECTED = {
    LIB + "__init__.py": "added",
    LIB + "__main__.py": "added",
    LIB + "cli.py": "added",
    LIB + "components.py": "added",
    LIB + "tasks/__init__.py": "added",
    LIB + "tasks/cleanup.py": "added",
    LIB + "tasks/graph.py": "added",
    LIB + "tasks/mapfile.py": "added",
    LIB + "tasks/ops.py": "added",
    LIB + "tasks/stats.py": "added",
    LIB + "tasks/store.py": "added",
    ".claude/angon/bin/tasks.py": "changed",
    ".claude/angon/hooks/session_status.py": "changed",
    ".claude/skills/angon-new-task/SKILL.md": "changed",
    "CLAUDE.md": "changed",
}
# changed inputs of one case (not render output): the playground's override of tasks.py follows upstream (#0059)
INPUTS = {"playground": {"angon_local/modules/tasks/bin/tasks.py": "changed"}}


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
