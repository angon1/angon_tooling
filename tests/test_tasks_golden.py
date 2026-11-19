import json

import golden


def test_tasks_cli_behaves_as_recorded(tmp_path):
    """Behavior golden of the instance tasks.py (recorded before task #0059 made it a thin CLI)."""
    expected = json.loads((golden.GOLDEN / "tasks_cli.json").read_text())
    steps = golden.run_task_steps(golden.tasks_case(tmp_path / "p"))
    assert [s["name"] for s in steps] == [s["name"] for s in expected]
    for got, want in zip(steps, expected):
        assert got == want, f"step {want['name']!r} differs"
