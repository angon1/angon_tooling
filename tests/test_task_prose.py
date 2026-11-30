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


def test_new_task_takes_a_description_a_ticket_number_or_a_folder():
    """Task #0158: three intake forms; a ticket's content only through the user's own integration, else pasted."""
    skill = flat(SKILLS / "angon-new-task/SKILL.md")
    assert "--ticket <number>" in skill and "--materials <folder>" in skill
    assert "the user's own integration" in skill and "ask the user to paste" in skill
    assert "never invent" in skill.lower()


def test_next_relays_the_empty_queue_message():
    nxt = flat(SKILLS / "angon-next/SKILL.md")
    assert "`message`" in nxt and "backlog done" in nxt
    assert "no tasks yet" in nxt and "/angon-plan-tasks --roadmap notes/project_description.md" in nxt  # task #0187
    assert "no tasks yet" in flat(SKILLS / "angon-new-task/SKILL.md")


def test_a_project_description_means_roadmap_mode_and_start_points_there():
    """Task #0187: one rule, a blueprint/project description → roadmap mode even without the flag; /angon-start
    commits a README on the base branch of each new repo and offers that command."""
    plan = flat(SKILLS / "angon-plan-tasks/SKILL.md")
    assert "roadmap mode, with or without the flag" in plan and "(default)" not in plan
    start = flat(TOOLING / "components/core/skills/angon-start/SKILL.md")
    assert "/angon-plan-tasks --roadmap notes/project_description.md" in start
    assert 'commit -m "Initial commit with README"' in start and "first commit of a new repo" in start


def test_roadmap_mode_takes_a_blueprint_dag():
    """W12 (task #0243): an existing codebase keeps the blueprint's milestone DAG; every unblocked milestone is
    decomposed; a tentative milestone is an idea; new-task names every milestone a close unblocks."""
    plan = flat(SKILLS / "angon-plan-tasks/SKILL.md")
    assert "Existing codebase, or a blueprint that already defines milestones" in plan
    assert "every milestone with no unmet dependency" in plan and '"status": "idea"' in plan
    assert "never depends on an `idea` milestone" in plan
    assert "say which are now unblocked" in flat(SKILLS / "angon-new-task/SKILL.md")
