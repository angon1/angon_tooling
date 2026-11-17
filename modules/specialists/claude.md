## Specialists
Each repo has a specialist subagent with deep, repeatable context: its repo map, stack profiles and rules.
{{specialists_list}}

- Delegate implementation work inside a repo to its specialist. Give it a complete brief: the goal, the task
  dir, constraints, acceptance criteria and the expected report. It starts cold.
- Cross-repo **analysis** (how does X flow end to end, what breaks if Y changes) is never split per repo:
  per-repo answers miss the seams (proxies, implicit order, contradicting parts). Do it yourself, or give one
  agent all the maps (project map, contracts, recipes, the repo maps involved).
- Cross-repo **implementation**: split it per repo. Run the specialists **in parallel** when the parts are
  independent; otherwise sequence them. Agree the contract first (a contract task, or `contract_ref` to a
  frozen one: `/angon-new-task` step 5), then brief both sides.
- Non-trivial task in a repo: a **plan-only pass** first (the specialist reads the code and returns its plan
  plus questions with its recommendations), the user answers in one message, then the implementation pass.
- Briefs say "work file by file and save as you go": a specialist that dies (API error, session limit) is
  resumed with SendMessage ("check git status, continue from step N"); one stopped by the user cannot be,
  and a new agent continues from the disk state.
- You integrate: review what each specialist reports, run the cross-service checks, update the task files.
- Per-repo rules load automatically when you touch that repo's files (`.claude/rules/angon-repo-<alias>.md`).
- Agent definitions load at session start. If a specialist is "not found" (the instance was rendered
  in this session), use a general-purpose subagent and paste the body of
  `.claude/agents/angon-<alias>-specialist.md` (below the frontmatter) at the top of its brief. Tell the
  user that a restart loads the specialists.
