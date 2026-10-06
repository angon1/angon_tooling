## Specialists
Each repo has a specialist subagent with deep, repeatable context: its repo map, stack profiles and rules.
{{specialists_list}}

- Delegate implementation work inside a repo to its specialist. Give it a complete brief: the goal, the task
  dir, constraints, acceptance criteria and the expected report. It starts cold.
- Cross-repo work: split it per repo. Run the specialists **in parallel** when the parts are independent;
  otherwise sequence them. Agree the contract first (update `docs/api-contracts.md` in the plan),
  then brief both sides.
- You integrate: review what each specialist reports, run the cross-service checks, update the task files.
- Per-repo rules load automatically when you touch that repo's files (`.claude/rules/angon-repo-<alias>.md`).
- Agent definitions load at session start. If a specialist is "not found" (the instance was rendered
  in this session), use a general-purpose subagent and paste the body of
  `.claude/agents/angon-<alias>-specialist.md` (below the frontmatter) at the top of its brief. Tell the
  user that a restart loads the specialists.
