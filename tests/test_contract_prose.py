"""Prose about contracts (ADR 0013 section 6, task #0085): shapes come from `contracts.py`, `docs/api-contracts.md`
is narrative only, a map refresh never touches `tasks/` (F10), briefs carry the frozen contract (F11)."""
import hashlib
import re
import subprocess
import sys

from conftest import TOOLING, TWO_REPOS, git_repo

PROSE = sorted(p for d in ("modules", "profiles") for p in (TOOLING / d).rglob("*.md"))
# F12(1): sentences that make a plan or task write shapes into docs/api-contracts.md, or send agents there for shapes
CONTRADICTIONS = [
    "update `docs/api-contracts.md` in the plan",
    "contract task that updates `docs/api-contracts.md`",
    "contract change updates `docs/api-contracts.md`",
    "as agreed in `docs/api-contracts.md`",
    "also read `docs/api-contracts.md`",
    "`docs/api-contracts.md` when it crosses a service",
    "endpoints and payloads between services",
    "Verify against the code before relying on a shape",
    "| endpoint / message | method | request | response",
    "a table of endpoint/message, method, request shape, response shape",
    '"context": ["docs/api-contracts.md"',
    "mirrors the backend contract",
]


def flat(path):
    return " ".join(path.read_text().split())


def test_no_prose_contradicts_the_contract_model():
    found = [f"{p.relative_to(TOOLING)}: {s}" for p in PROSE for s in CONTRADICTIONS if s.lower() in flat(p).lower()]
    assert found == []


def test_map_module_never_names_task_dirs_except_to_forbid_them():
    maps = TOOLING / "modules/maps"
    lines = [(p, line) for p in maps.rglob("*") if p.is_file() for line in p.read_text().splitlines()
             if re.search(r"\btasks/", line)]
    assert [(str(p.relative_to(maps)), line) for p, line in lines if "never" not in line] == []
    skill = flat(maps / "skills/angon-update-project-map/SKILL.md")
    assert "never reads or writes `tasks/`" in skill
    assert "never the shapes of a registered contract" in skill


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_map_lint_leaves_a_planned_contract_untouched(project):
    """F10: the scripted part of a map refresh (check_maps) reads docs only; a planned contract in a task dir and
    its task.json stay byte-identical."""
    git_repo(project.root / "svc-api", {"app/main.py": "x = 1\n"})
    project.config(modules=["core", "tasks", "maps", "permissions"], repos=[TWO_REPOS[0]])
    project.angon("render")
    task = project.root / "tasks/0007_items_v2"
    (task / "contract").mkdir(parents=True)
    (task / "contract/items.json").write_text('{"paths": {}}\n')
    (task / "task.json").write_text('{"id": "0007", "status": "in_progress", "contract": {"items": null}}\n')
    before = tree(project.root / "tasks")
    r = subprocess.run([sys.executable, str(project.root / ".claude/angon/bin/check_maps.py"),
                        "--project-dir", str(project.root)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert tree(project.root / "tasks") == before


def test_new_task_briefs_carry_the_frozen_contract_and_the_barrier():
    skill = flat(TOOLING / "modules/tasks/skills/angon-new-task/SKILL.md")
    for needle in ("contracts.py show <id> --task <T>", "contracts.py show <id>`", "`contract_ref`",
                   "frozen path", "provider first"):
        assert needle in skill, needle
    agent = flat(TOOLING / "modules/specialists/agents/angon-__repo__-specialist.md")
    assert "contracts.py show" in agent and "never from the other repo's code" in agent


def test_tasks_fragment_lists_every_contracts_command():
    text = flat(TOOLING / "modules/tasks/claude.md")
    for cmd in ("list", "show <id> [--path PREFIX] [--task NNNN]", "who-consumes <id>", "diff <id> [--task NNNN]",
                "check [--task NNNN]"):
        assert cmd in text, cmd


def test_no_instruction_sets_done_through_update():
    """Task #0093: `tasks.py close` is the one way to done (ADR 0013 section 4); prose and the CLI help never tell
    an agent to run `update --status done` (the help may only say it is refused)."""
    texts = [*PROSE, TOOLING / "modules/tasks/bin/tasks.py"]
    found = [f"{p.relative_to(TOOLING)}: {m.group(0)}" for p in texts
             for m in re.finditer(r"--status done(?! is refused)", flat(p))]
    assert found == []
