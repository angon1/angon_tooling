# 0018 — Specialist report capture: SubagentStop hook, close check `report`

- **Status:** accepted; amended by task #0194 (target by brief and branch, see Amendment)
- **Date:** 2026-11-19
- **Decided by:** project owner, 2026-11-19, task #0107

## Context
A specialist's final report reached only the coordinator's chat. The coordinator retold it in the memo, or not
at all. In the playground a specialist returned a placeholder instead of the report format (2026-10-27), and
analysis subagents refused three times to write their report file (2026-10-17, 10-27, 11-08). Close could not
tell. ADR 0015 lists this as 7.3-2 and PG-5: a repeated prompt-rule failure becomes a hard check.

Verified on Claude Code 2.1.328 in task #0107 (the input schema in the binary, two `claude -p` probe runs and one
live run in an interactive coordinator session, n=1):
- `SubagentStop` input carries `agent_id`, `agent_type` (the agent's name, e.g. `angon-src-specialist`;
  `general-purpose` for a built-in agent), `agent_transcript_path` and an optional `last_assistant_message` (the text
  blocks of the agent's last message). Exit 2 keeps the subagent running.
- In a `-p` run that ended with text, the transcript read at hook time lacked the final assistant entry;
  `last_assistant_message` held the text.
- In the live coordinator session the agent ended with a `SubagentHandback` tool call. `SubagentStop` fired; the
  event had no `last_assistant_message`; the transcript at hook time already held the assistant entry with the
  `SubagentHandback` call (its full `input.message`, the report) and its tool result.

## Options
1. A prompt rule: the coordinator saves the report. That is the rule that failed.
2. `tasks.py report` run by the coordinator after each specialist, reading the transcript. Deterministic text, but
   someone must remember to run it, and it depends on the undocumented transcript path layout.
3. A `SubagentStop` hook writes the report; close checks it. No step to remember.
4. A `PreToolUse` hook on `SubagentHandback` reads `tool_input.message` directly, with `SubagentStop` only for agents
   that end with text. Rejected: whether a tool hook inside a subagent carries `agent_type` is unverified, it adds a
   second hook for a source the transcript already gives at `SubagentStop`, and the transcript read works (live
   probe above).

## Decision
Option 3.
- **Capture.** Hook `report_capture.py` (tasks module, `SubagentStop`; code `angon/tasks/reports.py`). Text: the
  last `SubagentHandback` message in `agent_transcript_path`, else `last_assistant_message`. Target:
  `angon-<alias>-specialist` → repo by alias → the single work task in progress with that repo. The file
  `tasks/NNNN_slug/reports/<alias>_<n>.md` (n counts up; created exclusively, the next n on a clash; never
  overwritten) holds a header written by the hook (agent and agent_id, repo, `branch`, `head` and `dirty` from git
  at capture, time, text source), a `---` line and the agent's text verbatim. Git facts come from git, never from
  the text.
- **Other subagents.** Captured best effort to `reports/<agent_type>_<n>.md` when exactly one work task is in
  progress in the project, except `SKIP_TYPES` (locator and helper agents: `Explore`, `angon-code-searcher`,
  `angon-log-reader`, `claude-code-guide`, `statusline-setup`; and `fork`, which shares the coordinator's context).
  A miss is silent. Close never checks them.
- **Fail-open.** The hook always exits 0; bad input or any error writes and prints nothing. A specialist with no
  target (no task, several tasks, unknown alias) or no text prints one `[angon report]` systemMessage.
- **Close check `report`** (amends ADR 0017's gate). With the `specialists` module, per task repo with a code diff
  (the `test-paths` filter): the newest report of that repo whose body has a `## Tests` heading must carry the task
  branch (trunk: the base branch) as its header `branch`. `head` is information only: a rebase does not break the
  check. `report` is a reserved check name; `--skip report --reason "..."` covers a change the coordinator made
  itself and the general-purpose fallback specialist (the error message names it).
- **Report format.** The specialist's final message is its report, with the headings `## Changed` (files and its
  commits), `## Tests`, `## Contract impact`, `## Decision impact`, (`## Feature impact`), `## Open issues`. It never
  writes a report file itself.

## Consequences
- The report is on disk without anyone retelling it; close refuses a code change with no report with tests, or one
  captured on another branch.
- Every stop writes a file: a plan-only pass, a resumed agent, a follow-up answer. Close therefore looks for the
  newest report that has `## Tests`, not the newest file.
- Limits (documented, not engineered around):
  - two in-progress tasks on one repo: no specialist report (warning);
  - other subagents map project-wide, not per session: with one task in progress, a subagent of another session
    lands in it; with two or more, nothing is captured, silently;
  - worktree agents (`isolation: "worktree"`): branch, head and dirty are read from the main checkout, so close
    refuses with a branch mismatch;
  - the general-purpose fallback specialist (first session after a render) is captured as `general-purpose_<n>.md`;
    close then needs `--skip report --reason`;
  - `claude -p` and eval runs without the tasks module capture nothing;
  - harness drift in the hook fields or the transcript shape (covered by the Claude Code version warning). The
    handback facts rest on one live probe.
- The branch check proves where the report was written, not that it covers the last commit; the recorded test run
  (ADR 0017) covers that.

## Amendment (task #0194): target by brief and branch
Decided by: project owner, 2026-11-29, task #0194. The transcripts showed the misses blamed on a handback after a
background wait were target misses: `SubagentStop` fires on the handback too (also after a background wait, and
again when a later notification wakes the agent), but the hook had refused it for two in-progress tasks on the
repo (0151, 0187, 0139/0147, 0152/0155), or found no task (an analysis task with no repos, 0191).
- **Target.** Any captured agent whose brief (the first user message in `agent_transcript_path`) names exactly one
  in-progress work task dir (`tasks/<dir>`) goes to that task. Otherwise a specialist goes to the in-progress work
  task with its repo; among several, to the one whose `branch` the repo is checked out on. A brief must name the
  task dir.
- **Other subagents** are captured only through their brief; the "exactly one task in progress" fallback is gone.
- **Stops without a handback** (a mid-work end of turn, e.g. waiting on a background run) are written only while
  that agent (agent_id) has no report yet; ADR 0020 gates only handback text.
- **Limits (replacing the first two above):** a resumed agent's transcript may start without its brief (then the
  branch rule only); two tasks named in one brief decide nothing. In 2 of 31 recorded stops the hook found no
  handback in a transcript that holds it now (most likely not yet flushed when the hook read it); not engineered
  around, close then needs `--skip report --reason`.
