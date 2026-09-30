## Specialists
Each repo has a specialist subagent with deep, repeatable context: its repo map, stack profiles and rules.
{{specialists_list}}

- Delegate implementation work inside a repo to its specialist. Give it a complete brief: the goal, the task
  dir, constraints, acceptance criteria and the expected report. It starts cold.
- Cross-repo work: split it per repo. Run the specialists **in parallel** when the parts are independent;
  otherwise sequence them. Agree the contract first (update `.claude/context/api-contracts.md` in the plan),
  then brief both sides.
- You integrate: review what each specialist reports, run the cross-service checks, update the task files.
- Per-repo rules load automatically when you touch that repo's files (`.claude/rules/<alias>.md`).
