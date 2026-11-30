# 0030 — Ideas live under a code-created Backlog container

- **Status:** accepted
- **Date:** 2026-11-30
- **Decided by:** coordinator under the M11 standing order, 2026-11-30, task #0242
- **Relates to:** task #0025 (ideas under milestones), task #0233 (`update --type` promotes an idea)

## Context
Ideas (`status: idea`) were created wherever `tasks.py new --status idea` put them: top level or under a
milestone. Top-level ideas mixed with real work on the status page, and ideas under milestones lingered after the
milestone closed. The owner asked for ideas to live in a separate backlog parent, with backlog → milestone moves
made in conversation with the agent.

## Decision
- A new plan-container type `backlog` (in `PLANNING_TYPES`): no repos, no branch, never next, closed without
  checks. It is not a user type: `new`/`update --type backlog` are refused; only the code creates it.
- `tasks.py new --status idea` without `--parent` (and not a roadmap/milestone idea) puts the idea under the
  Backlog: the lowest-id unfinished `backlog` task, created on first use (slug `backlog`, title `Backlog`, status
  `planned`, top level).
- The Backlog is never started by a child (`containers_started`/`containers_not_started` skip it), never
  `parent_complete` in `after_close`, and never in `needs_planning`.
- Promotion (`update --status planned --type --repos`) keeps the task under the Backlog; moving to a milestone is
  an explicit `update --parent <milestone>`. Existing ideas are not migrated.

## Consequences
- `next` and the session status count ideas as before (every idea, any parent); the line shape is unchanged.
- The Backlog is one more top-level tree on the status page; its ideas show as "Unassigned" in the roadmap ideas
  view, promoted tasks under it in the roadmap backlog view.
- A closed or abandoned Backlog is replaced by a new one on the next idea.
