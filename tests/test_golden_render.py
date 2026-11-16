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
    LIB + "tasks/__init__.py": "added",
    LIB + "tasks/cleanup.py": "added",
    LIB + "tasks/graph.py": "added",
    LIB + "tasks/mapfile.py": "added",
    LIB + "tasks/ops.py": "added",
    LIB + "tasks/stats.py": "added",
    LIB + "tasks/store.py": "added",
}


@pytest.mark.parametrize("case", golden.CASES)
def test_render_differs_from_baseline_only_as_expected(case, tmp_path):
    baseline = json.loads((golden.GOLDEN / f"render_{case}.json").read_text())
    now = golden.snapshot(golden.render_case(case, tmp_path / "p"))
    assert golden.diff(baseline, now) == EXPECTED
