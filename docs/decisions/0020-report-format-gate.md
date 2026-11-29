# 0020 — Report format gate: SubagentStop blocks a specialist report off the format once

- **Status:** accepted; extends [0018](0018-specialist-report-capture.md) (same hook, now also checks the format).
  Amended by task #0194: only a `SubagentHandback` text is gated (see Amendment). Amended by task #0114: a mismatch writes the report first (`format: off (...)` header), then blocks; the re-stop
  overwrites that file, so a handback stop that is not resumed keeps its report
- **Date:** 2026-11-20
- **Decided by:** project owner, 2026-11-20, task #0122

## Context
ADR 0018 captures the specialist's final report, but its format (the headings `## Changed` … `## Open issues`)
is still a prompt rule. The M4 eval `specialist_report_format` (task #0113) was red on exactly that: the report was
captured on the right branch, but used `## Summary / Changed / Tests / Commit / Notes` and had no `## Open issues`.
The 2026-11-16 baseline had the same drift (1/3 in format). ADR 0015 says a repeated prompt-rule failure becomes a
hard check.

Verified on Claude Code 2.1.329 in task #0122 (two `claude -p` probe runs, haiku, a custom subagent, a
`SubagentStop` hook that blocks once):
- stdout `{"decision": "block", "reason": ...}` with exit 0 keeps the subagent running; it gets the reason, sends a
  new final message and stops again;
- the re-stop carries `stop_hook_active: true` (false on the first stop);
- the coordinator's Agent tool result holds the fixed message only.
- Not verified: a subagent that ends with a `SubagentHandback` call. The tool does not exist in `claude -p`
  sessions (the probe agent found no match), so it could not be reproduced. ADR 0018's live probe showed that
  `SubagentStop` fires after a handback; whether a block there resumes the agent is open.

## Options
1. Keep the prompt rule; the eval and the coordinator notice drift. That is the rule that failed.
2. Check every specialist stop. A plan-only pass, a follow-up answer or a question back is not a report; ADR 0018
   captures them too, and a gate on the text alone would block each of them.
3. Check only an implementation stop, decided from git, and block at most once.

## Decision
Option 3, in the ADR 0018 hook (`report_capture.py`, logic in `angon/tasks/reports.py`).
- **Headings, one source.** `REPORT_HEADINGS` in `reports.py` (Changed, Tests, Contract impact, Decision impact,
  Feature impact, Open issues). Feature impact is required only where the specialist template renders it (docs
  module on, no specs of the repo's own: `required_headings`). `evals/_shop.py` imports the constant; a test pins
  the specialist template's list to it.
- **Check.** Each required heading occurs as a Markdown `## Name` line, in that order. Other headings are allowed.
  Bold `**Name:**` does not count.
- **Scope.** Only `angon-<alias>-specialist` with a capture target (ADR 0018), and only an implementation stop: the
  repo is dirty, or HEAD differs from the `head` of that specialist's newest report (no report yet: from the base
  branch tip; trunk repos: dirty only). Other agents, a specialist with no target or no text, and unknown git state
  are never blocked.
- **Block once.** A mismatch prints `{"decision": "block", "reason": ...}` and writes nothing; the reason lists the
  missing and out-of-order headings and the required list. On the re-stop (`stop_hook_active`) the report is written
  as-is with one `[angon report] ... report format still off (...)` systemMessage. The hook still always exits 0.
- **No opt-out key.** It blocks at most once and only on implementation stops.

## Consequences
- A specialist that finishes code work gets one chance to fix its report before the coordinator sees it; the
  captured file and the coordinator's copy are the fixed report.
- One extra model turn per drifted report.
- A follow-up answer after new commits is blocked once (HEAD moved since the last report); a no-change
  implementation that leaves a clean tree is not checked.
- Limits: the handback case is unverified (above); harness drift in `decision`/`stop_hook_active` is covered by the
  Claude Code version warning.

## Amendment (task #0194): gate handback text only
Decided by: project owner, 2026-11-29, task #0194. A specialist that waits on a background run ends a turn
("Waiting for the test run result."); with a dirty tree that counted as an implementation stop and was blocked,
which pushed the agent to report before its tests had finished (11 of 31 recorded stops). Now only a report taken
from a `SubagentHandback` message is checked and blocked; a stop without a handback is never gated (and written only
while that agent has no report yet, ADR 0018).
