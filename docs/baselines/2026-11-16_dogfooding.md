# Baseline: dogfooding project — 2026-11-16

- Project: angon_tooling dogfooding project (one repo, angon_tooling_src), run with angon_tooling since
  2026-11-13.
- Tooling: v0.2.0 (8da1b78).
- Claude Code: 2.1.325.
- Measured with: `tasks.py stats` at bbd6497, as of 2026-11-16.
- Notes: small sample (24 closed tasks), so percentages move a lot per task. One repo: every task touches
  `angon_tooling_src/...`, so "fix within 14 days" (area overlap) is heavily inflated here; 25 feedback
  entries.

```
angon stats as of 2026-11-16T12:13:37 (closed = done, containers excluded)
process
  closed tasks                   24   (+1 milestones/roadmaps, not counted)
  code tasks                     22   feature/bugfix/hotfix/refactor
  tests in memo                  22   100% of code
  implementation_plan.md         15   68% of code
  decisions.md                   17   71% of closed
  user decisions with quote       8   33% of closed
outcome
  fix within 14 days             18   82% of code tasks (closed code tasks that got a bugfix/hotfix, linked or same area)
  feedback per 10 tasks        10.4   skill 4.2, other 2.1, rule 1.7, hook 1.2, agent 1.2
  close checks green 1st time  not available yet (M3)
  red CI after a push          not available yet (needs CI)
```
