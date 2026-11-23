"""Skill prose of task #0109: the task's `model` reaches the Agent call (Y13), standing orders (Y9), pr-state."""
from conftest import TOOLING

SKILLS = TOOLING / "components/tasks/skills"


def flat(path):
    return " ".join(path.read_text().split())


def test_new_task_passes_the_task_model_to_the_agent_call():
    skill = flat(SKILLS / "angon-new-task/SKILL.md")
    assert "has a `model` (sonnet, opus, haiku), pass it as the Agent tool's `model` parameter" in skill


def test_plan_tasks_may_set_a_model_per_task():
    assert '"model": "opus" | "sonnet" | "haiku"' in flat(SKILLS / "angon-plan-tasks/SKILL.md")


def test_standing_orders_replace_the_start_question():
    """Y9 (task #0109): a standing order in the in-progress milestone's memo counts as the user's go."""
    nxt = flat(SKILLS / "angon-next/SKILL.md")
    assert "Standing orders" in nxt and "covers starting the next task" in nxt
    new_task = flat(SKILLS / "angon-new-task/SKILL.md")
    assert "Standing orders" in new_task and "covers starting the next task" in new_task
    assert "never widens a repo's git level and never allows a merge" in new_task


def test_pr_and_ci_state_come_from_pr_state():
    """Task #0109 scope addition: branch, PR and CI state are read from `tasks.py pr-state`, never recalled."""
    assert "tasks.py pr-state <id>" in flat(SKILLS / "angon-next/SKILL.md")
    report = flat(SKILLS / "angon-new-task/SKILL.md").split("6. Report to the user", 1)[1]
    assert "tasks.py pr-state <id>" in report
