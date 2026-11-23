## Specialists
Each repo has a specialist subagent with its stack rules and knowledge:
{{specialists_list}}

- Delegate implementation work inside a repo to its specialist with a complete brief (goal, task dir,
  constraints, acceptance criteria, expected report). Non-trivial: a plan-only pass first.
- Cross-repo **analysis** is never split per repo: do it yourself or give one agent everything involved.
- Cross-repo implementation: one specialist per repo, in parallel when independent, contract agreed first{{#tasks}}
  (`/angon-new-task` step 5){{/tasks}}.
- A specialist that died (API error, session limit) is resumed with SendMessage ("check git status, continue
  from step N"). "Agent not found" after a render in this session: a general-purpose subagent with the body of
  `.claude/agents/angon-<alias>-specialist.md` at the top of its brief; tell the user a restart loads it.
