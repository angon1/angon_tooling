"""Prose about contracts (ADR 0013 section 6, task #0085): shapes come from `contracts.py`, a map refresh never
touches `tasks/` (F10), briefs carry the frozen contract (F11); the maps ADR 0014 dropped are gone (task #0105)."""
import re

import pytest
from angon.contracts.cli import main
from conftest import TOOLING

PROSE = sorted(p for d in ("components", "profiles") for p in (TOOLING / d).rglob("*.md"))
# F12(1): sentences that send agents to prose for shapes (`docs/api-contracts.md` itself is gone: see the last test)
CONTRADICTIONS = [
    "endpoints and payloads between services",
    "Verify against the code before relying on a shape",
    "| endpoint / message | method | request | response",
    "a table of endpoint/message, method, request shape, response shape",
    "mirrors the backend contract",
]


def flat(path):
    return " ".join(path.read_text().split())


def test_no_prose_contradicts_the_contract_model():
    assert any(p.is_relative_to(TOOLING / "components") for p in PROSE)  # not vacuous after a move
    found = [f"{p.relative_to(TOOLING)}: {s}" for p in PROSE for s in CONTRADICTIONS if s.lower() in flat(p).lower()]
    assert found == []


def test_map_module_never_names_task_dirs_except_to_forbid_them():
    maps = TOOLING / "components/maps"
    lines = [(p, line) for p in maps.rglob("*") if p.is_file() for line in p.read_text().splitlines()
             if re.search(r"\btasks/", line)]
    assert [(str(p.relative_to(maps)), line) for p, line in lines if "never" not in line] == []
    skill = flat(maps / "skills/angon-update-project-map/SKILL.md")
    assert "never reads or writes `tasks/`" in skill


def test_no_prose_or_code_names_the_dropped_maps():
    """ADR 0014: repo maps, api-contracts.md, change-recipes.md, the map lint and the narrative contract type are
    gone; only the registry's migration finding still names `narrative`."""
    dropped = re.compile(r"update-repo-map|docs/repos|api-contracts|change-recipes|check_maps|repo_maps_list")
    files = [p for d in ("components", "profiles", "angon") for p in (TOOLING / d).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    # render deletes the dropped maps from old instances: MAP_LEFTOVERS is the one line that names them
    text = {p: "".join(line for line in p.read_text().splitlines(True) if not line.startswith("MAP_LEFTOVERS = "))
            for p in files}
    found = [f"{p.relative_to(TOOLING)}: {m.group(0)}" for p in files for m in dropped.finditer(text[p])]
    found += [str(p.relative_to(TOOLING)) for p in files
              if "narrative" in p.read_text() and p != TOOLING / "angon/contracts/registry.py"]
    assert found == []


def test_new_task_briefs_carry_the_frozen_contract_and_the_barrier():
    skill = flat(TOOLING / "components/tasks/skills/angon-new-task/SKILL.md")
    for needle in ("contracts.py show <id> --task <T>", "contracts.py show <id>`", "`contract_ref`",
                   "frozen path", "provider first"):
        assert needle in skill, needle
    agent = flat(TOOLING / "components/specialists/agents/angon-__repo__-specialist.md")
    assert "contracts.py show" in agent and "never from the other repo's code" in agent


def test_contracts_help_lists_every_command_and_the_task_rules_point_to_it(capsys):
    """Task #0112: the command reference is the script's own help; the task rules point to it."""
    assert "`contracts.py --help`" in flat(TOOLING / "components/tasks/rules/angon-tasks.md")
    with pytest.raises(SystemExit):
        main(["--help"])
    text = capsys.readouterr().out
    for cmd in ("list", "show", "who-consumes", "diff", "check"):
        assert re.search(rf"^\s+{cmd}\s", text, flags=re.M), cmd


def test_no_instruction_sets_done_through_update():
    """Task #0093: `tasks.py close` is the one way to done (ADR 0013 section 4); prose and the CLI help never tell
    an agent to run `update --status done` (the help may only say it is refused)."""
    texts = [*PROSE, TOOLING / "angon/tasks/cli.py"]
    found = [f"{p.relative_to(TOOLING)}: {m.group(0)}" for p in texts
             for m in re.finditer(r"--status done(?! is refused)", flat(p))]
    assert found == []
