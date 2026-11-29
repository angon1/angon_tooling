"""No direct reads of tasks/*/task.json outside angon/tasks/ (evals/ and tests/ exempt): code goes through the
task library or the tasks.py CLI. Python is scanned for code literals; skills, agents and claude.md for
instructions that tell the agent to read task.json."""
import re

from conftest import TOOLING

PY_SKIP = {".git", "__pycache__", "tests", "evals", "dist"}  # dist/: build output, smoke projects
PY_READ = re.compile(r"""["'/](task|tasks_map)\.json["']""")
MD_READ = re.compile(r"\b(read|open|cat|check|parse)\b[^\n]*\btask\.json\b", re.I)


def scan(root):
    hits = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root)
        if PY_SKIP & set(rel.parts) or rel.parts[:2] == ("angon", "tasks"):
            continue
        hits += [f"{rel}:{n}" for n, ln in enumerate(p.read_text().splitlines(), 1) if PY_READ.search(ln)]
    md = [*root.glob("components/*/skills/*/SKILL.md"), *root.glob("components/*/agents/*.md"), *root.glob("components/*/claude.md")]
    for p in sorted(md):
        hits += [f"{p.relative_to(root)}:{n}" for n, ln in enumerate(p.read_text().splitlines(), 1) if MD_READ.search(ln)]
    return hits


def test_no_direct_task_json_reads_in_the_tree():
    assert list(TOOLING.glob("components/*/skills/*/SKILL.md"))  # not vacuous after a move
    assert scan(TOOLING) == []


def test_scan_flags_planted_reads_but_not_the_allowed_places(tmp_path):
    for rel, text in {
        "components/x/hooks/h.py": 'open("tasks/0001_a/task.json")\n',
        "angon/tasks/store.py": 'path = d / "task.json"\n',
        "evals/e.py": 'glob("tasks/*/task.json")\n',
        "components/x/skills/s/SKILL.md": "- Read its `task.json` first.\n- It creates `task.json`.\n",
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert scan(tmp_path) == ["components/x/hooks/h.py:1", "components/x/skills/s/SKILL.md:1"]
