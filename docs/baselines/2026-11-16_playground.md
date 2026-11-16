# Baseline: playground — 2026-11-16

- Project: playground, a multi-repo test project (6 repos) run with angon_tooling since 2026-10; the copy was read
  only, nothing in the project was changed.
- Tooling: v0.1.0 (9fb3982), rendered 2026-11-08.
- Claude Code: 2.1.325.
- Measured with: `tasks.py stats` at bbd6497 on a copy of `tasks/` and `notes/angon_feedback.md`, as of
  2026-11-16.
- Notes: synthesis 7.1 (2026-11-04) is an earlier snapshot of the same project; the numbers grew since. 162 feedback
  entries.

```
angon stats as of 2026-11-16T12:13:37 (closed = done, containers excluded)
process
  closed tasks                  302   (+10 milestones/roadmaps, not counted)
  code tasks                    250   feature/bugfix/hotfix/refactor
  tests in memo                 208   83% of code
  implementation_plan.md        166   66% of code
  decisions.md                  242   80% of closed
  user decisions with quote      55   18% of closed
outcome
  fix within 14 days             82   33% of code tasks (closed code tasks that got a bugfix/hotfix, linked or same area)
  feedback per 10 tasks         5.4   other 1.7, skill 1.5, hook 0.9, agent 0.6, map 0.4
  close checks green 1st time  not available yet (M3)
  red CI after a push          not available yet (needs CI)
```
