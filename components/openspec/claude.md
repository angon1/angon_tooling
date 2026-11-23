## OpenSpec (task = change)
OpenSpec repos: {{openspec_repos}}. CLI: `{{openspec_command}}` (run inside the repo).
- A task that changes behavior in one of these repos is **one OpenSpec change**, named after the task slug
  (kebab-case). Its artifacts (proposal, spec deltas, design, `tasks.md`) are the plan: they replace
  `implementation_plan.md` for that repo, and the user approves them like a plan. `/angon-openspec` has the
  steps: start, brief, close.
- No behavior change (refactor, dependency bump, docs, tests only) → no change; the memo says "spec impact:
  none".
- `openspec/specs/` is never edited directly. The change is validated and archived at task close, on the task
  branch, so the merged PR carries the updated specs.
- The tooling never installs OpenSpec or runs `openspec init`. A missing CLI → tell the user how to install
  it (`/angon-openspec`); until then, work as in a detect-only repo (the specialist reports the spec delta).
