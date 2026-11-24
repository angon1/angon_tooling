# 0025 — Pattern proposals: deterministic counters, consent, decisions outside state

- **Status:** accepted
- **Date:** 2026-11-24
- **Decided by:** project owner, 2026-11-24, task #0164 (plan reviewed before acceptance; M8 answers of task #0010)
- **Relates to:** ADR 0010 (hook import cost), ADR 0012 (state files are disposable), ADR 0021 (packages),
  ADR 0022 (`state` key, 7-day prune)

## Context
M8 "user adaptation": the tooling should notice that a project repeats a workflow (the same command family, the
same MCP server, the same kind of tooling feedback) and offer to turn it into a project skill built from a recipe
(`recipes/command-skill`, `recipes/mcp-skill`, task #0163). Own skills already render from `angon_local/`; what is
missing is the signal and a way to ask once without nagging.

Constraints: the signal ships to M7 testers, whose counters may be exported (`tasks.py stats --json`), so it must
store nothing private; it runs on every Bash/MCP call, so it must be cheap (ADR 0010: a hook imports only its own
module); `.claude/angon/state/` is disposable and pruned after 7 days idle (ADR 0022), so nothing that must last
may live there; nothing may be generated without the user's consent.

## Options
1. **LLM or transcript analysis** (read session transcripts at session start, let a model spot workflows).
   Richest signal; costs tokens, is non-deterministic, reads private content, cannot be tested by a table.
2. **Deterministic counters from a PostToolUse hook** over argument-free keys, a threshold, one proposal line in
   the session status, the answer recorded in a project-owned file. Cheap, testable, exportable; coarse.
3. **Counters with decisions in the same state file.** One file less, but the 7-day prune (ADR 0022) deletes it
   after an idle week and a muted pattern comes back.
4. **Generate the skill automatically** once a threshold is crossed. No consent; a wrong guess lands in the
   project's `angon_local/`.

## Decision
Option 2, with decisions outside `state/`. One component `patterns` in a new package `adaptation`, part of preset
`recommended`. No config key: the package is the off switch and the thresholds are constants in
`angon/patterns.py` (tuned in code from M7 data).

**Signals** (nothing else is observed):
- Bash calls: key = a command prefix (below).
- MCP calls: key = `mcp__<server>` (the tool name is dropped: the threshold is per server).
- Tooling feedback: entries of one category in `notes/angon_feedback.md` (`FEEDBACK_RE` of `angon/tasks/stats.py`),
  read at session start; key `feedback:<category>`. No hook.

**Counting.** A PostToolUse hook with matcher `Bash|mcp__.*` (`components/patterns/settings.json`) runs a thin
entry script that imports only `angon.patterns` (stdlib `json`, `os`, `re`). It never prints and always exits 0;
any error is swallowed (a counter is not worth a broken turn). Subagent calls count under the parent's session id.
Only successful calls are seen (PostToolUse). Per key the state file keeps `calls`, `sessions` (distinct sessions,
tracked with a ring of the last 3 short session ids, so its size is bounded), `first` and `last` (dates). At most
300 keys; on overflow the key seen longest ago is dropped. Writes are atomic (`patterns.json.<pid>.tmp` +
`os.replace`), with no lock: parallel calls may lose an update and the counts are approximate, which a threshold
tolerates. A missing, corrupt or foreign-version file is treated as empty and rewritten.

**Key normalization = the privacy rule.** From the first line of a Bash command: split on `&&`, `||`, `;`, `|`;
drop leading `cd`/`pushd` segments; drop leading `NAME=value` tokens; unwrap angon's `envrun <repo> -- <cmd>`.
The program is the basename of the first token and must match `^[a-z][a-z0-9_.:-]*$`, else nothing is counted.
The key is the program plus the next token only if that token matches the same regex (no `/`, `=`, `@`, quotes,
uppercase, digit first); otherwise the program alone. Nothing else is stored: no arguments, paths, cwd, env values,
output, full session ids.

**Not counted:**
- shell basics, git and gh, and wrapper programs (`sudo`, `time`, `timeout`, `env`, ...): a stoplist of programs;
- bare interpreter keys (`python3`, `node`, `bash`, `sh` with no plain next token): a stoplist of keys;
- angon's own commands: any command naming `.claude/angon/` or `angon_tooling/`, and the targets of the `ops`
  Makefile (`make up`, `make logs`, ...);
- a call that starts with a repo's configured `test_command` or `lint_command` (read from
  `.claude/angon.config.json` at hook time with `json`, as the guards do; no render import);
- `mcp__angon-*` (angon's database servers).

**Thresholds** (constants): a Bash key ≥ 3 sessions and ≥ 10 calls; an MCP key ≥ 3 sessions; a feedback category
≥ 5 entries in the last 30 days. A Bash or MCP key counts only while its `last` day is within the last 30 days
(clarified in task #0165: the hook rewrites the state file on every call, so the per-file 7-day prune never drops an
idle key).

**Two files.**
- Counters: `.claude/angon/state/patterns.json`, declared in `component.json` `state` (disposable; pruned with the
  component or after 7 idle days, ADR 0022).
- Decisions: `notes/angon_patterns.json`, project-owned, never rendered or pruned
  (`{"version": 1, "decisions": {"<key>": {"answer": "yes|no|mute", "date": "YYYY-MM-DD"}}}`).

**Consent.** At session start the `[angon status]` block shows at most **one** pattern line: the undecided key over
its threshold with the most sessions (then calls; Bash/MCP before feedback), naming the key, its counts, the recipe
to follow and the command that records the answer. The coordinator asks the user; nothing is generated before a
`yes`. `python3 .claude/angon/bin/patterns.py decide <key> yes|no|mute` (allowlisted) records it:
- `yes` → the coordinator follows the recipe with the user; the key is never proposed again;
- `no` → not now: the key's counters are reset in the state file; it may come back after it crosses the threshold
  again;
- `mute` → never proposed again, also after the state file was pruned.
A broken counters or decisions file never hides the rest of the status block (one "patterns unavailable" note).

**Export.** `tasks.py stats --json` gains a `patterns` block: keys with `calls`, `sessions`, `first`, `last`, and
the decisions. The session-id ring is not exported.

**Out of scope:** transcript or LLM analysis, auto-generated skills, other signals (file edits, prompt phrases),
tunable thresholds, a scaffold command.

Implementation: counting, the component and the package in task #0164; the status line, `decide`, the decisions
file, the feedback signal and the export in task #0165.

## Consequences
- A deterministic, table-tested key rule; counters can go to M7 testers unchanged.
- **Known privacy gap:** a plain token such as `deploy-prod-key123` passes the regex and is stored as the second
  word of a key. Stated here and in the features doc; the M7 export is reviewed by the tester before sending.
- Runner keys are coarse: `npm run e2e` and `npm run build` both count as `npm run`; the recipe asks the user which
  workflow they mean. A third token would leak more script names; M7 data decides whether to refine.
- Commands that start with an unhandled shape (`(cd x && make)`, `"$BIN" x`, uppercase programs) are not counted.
- One more Python start per Bash/MCP call (~30–50 ms; with `hud` on, two PostToolUse hooks). Read/Edit/Grep calls
  are not matched.
- Counters restart after 7 idle days or a render that disables the package; decisions survive both.
- A muted key stays muted when the counters are pruned; the decisions file is the project's to edit or delete.
- Thresholds change only in code (fine for 0.x).
