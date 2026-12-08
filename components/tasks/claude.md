## Tasks (way of working)
All work happens inside a task, started and planned with the task skills of the skills table: the user should not
need command names.
- Each task has its dir `tasks/NNNN_slug/` (`task.json`, `memo.md`, `scripts/`, `logs/`, `tmp/`). **Every scratch
  artifact lives there**: helper scripts in `scripts/`, output in `logs/`, throwaway files in `tmp/`; work with
  no task in `notes/scratch/`.
- Task metadata only through `python3 .claude/angon/bin/tasks.py` (`--help`). Branch, PR and CI state come from
  `tasks.py pr-state <id>`, never from memory.
- A decision is "the user's" only with a verbatim quote of the user's message; otherwise it is your proposal or
  your decision.
- What earlier work touched an area: read `tasks/tasks_map.json` first.
- A decision that changes a repo's role or the project's scope: propose with it a config draft, apply-config and
  render{{#maps}} (and `/angon-update-project-map` if the flow changed){{/maps}}.
- Task files, decisions, naming, commits and cleanup in detail: `.claude/rules/angon-tasks.md` (it loads when you
  touch `tasks/`).{{work_mode_tasks}}
