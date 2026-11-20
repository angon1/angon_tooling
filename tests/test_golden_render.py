import json

import pytest

import golden
from conftest import TOOLING

# every intended difference from the baseline (tests/golden/render_<case>.json), re-recorded at each milestone close
EXPECTED = {
    ".claude/angon/bin/check_maps.py": "removed",
    ".claude/angon/bin/code_index.py": "added",
    ".claude/angon/bin/contracts.py": "changed",
    ".claude/angon/hooks/git_guard.py": "changed",
    ".claude/angon/hooks/report_capture.py": "added",
    ".claude/angon/hooks/session_status.py": "changed",
    ".claude/angon/hooks/tmp_guard.py": "changed",
    ".claude/angon/hooks/tooling_guard.py": "changed",
    ".claude/angon/lib/angon/contracts/check.py": "added",
    ".claude/angon/lib/angon/contracts/cli.py": "changed",
    ".claude/angon/lib/angon/contracts/openapi.py": "changed",
    ".claude/angon/lib/angon/contracts/registry.py": "changed",
    ".claude/angon/lib/angon/hud.py": "changed",
    ".claude/angon/lib/angon/usage.py": "changed",
    ".claude/angon/lib/angon/prs.py": "changed",
    ".claude/angon/lib/angon/sessions.py": "added",
    ".claude/angon/lib/angon/tasks/gate.py": "added",
    ".claude/angon/lib/angon/tasks/current.py": "changed",
    ".claude/angon/lib/angon/tasks/graph.py": "changed",
    ".claude/angon/lib/angon/tasks/ops.py": "changed",
    ".claude/angon/lib/angon/tasks/reports.py": "added",
    ".claude/angon/lib/angon/tasks/stats.py": "changed",
    ".claude/angon/lib/angon/tasks/store.py": "changed",
    ".claude/rules/angon-docs.md": "changed",
    ".claude/rules/angon-tasks.md": "added",
    ".claude/rules/angon-tooling.md": "added",
    ".claude/settings.json": "changed",
    ".claude/skills/angon-adopt/SKILL.md": "changed",
    ".claude/skills/angon-get-setup-script/SKILL.md": "changed",
    ".claude/skills/angon-handoff/SKILL.md": "changed",
    ".claude/skills/angon-init/SKILL.md": "changed",
    ".claude/skills/angon-new-task/SKILL.md": "changed",
    ".claude/skills/angon-next/SKILL.md": "changed",
    ".claude/skills/angon-plan-tasks/SKILL.md": "changed",
    ".claude/skills/angon-update-project-map/SKILL.md": "changed",
    ".claude/skills/angon-update-repo-map/SKILL.md": "removed",
    "CLAUDE.md": "changed",
}
# intended render differences whose paths depend on the case (specialists per repo, seeds under the docs home)
SEEDS = {"docs/api-contracts.md": "removed", "docs/change-recipes.md": "removed", "docs/project-map.md": "changed"}


def per_repo(aliases, docs=""):
    """Specialist + repo rule changed, repo-map seed gone (ADR 0014), for each repo alias; seeds under docs."""
    return {**{f".claude/agents/angon-{a}-specialist.md": "changed" for a in aliases},
            **{f".claude/rules/angon-repo-{a}.md": "changed" for a in aliases},
            **{f"{docs}docs/repos/{a}.md": "removed" for a in aliases},
            **{f"{docs}{s}": st for s, st in SEEDS.items()}}


def pre_commit(repos):
    """The git pre-commit hook of the commit gate (ADR 0019) in each branch repo."""
    return {f"{r}/.git/hooks/pre-commit": "added" for r in repos}


PER_CASE = {
    "shop": {**per_repo(("api", "web", "worker")), **pre_commit(("api", "web", "worker"))},
    "playground": {**per_repo(("api", "web", "docs"), docs="pg-docs/"), **pre_commit(("pg-api", "pg-web")),
                   ".claude/angon/hooks/env_guard.py": "changed",  # shop has no env module
                   ".claude/skills/angon-update-db-map/SKILL.md": "changed"},
}
# changed inputs of one case (not render output), e.g. {"playground": {"angon_local/...": "changed"}}
# (task #0082: tasks.py changed upstream; playground keeps its angon_local override, so only shop differs)
INPUTS = {"shop": {".claude/angon/bin/tasks.py": "changed"}}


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
