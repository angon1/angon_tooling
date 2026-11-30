# 0025 — Pattern proposals: deterministic counters, consent, decisions outside state

- **Status:** accepted. Amended 2026-11-24 by task #0167 (Opus M8 review): answers `now|not-now|never` replace
  `yes|no|mute`; the feedback signal is dropped; keys are argument-light and the export reduces them to the program;
  shell keywords, generic install/fetch keys and the repos' test/lint command keys are not counted; an MCP key also
  needs the calls; the line is shown only at session startup. Amended 2026-11-29 by task #0174 (tuning-data prep,
  Opus M8 review M3, M5-M7, N4, M7 plan review F3.2): one key per script, a leading comment line is skipped, a ring
  of 8, a per-key `shown` counter, a top-level `since` and `sessions`, scripts exported as `*.<ext>`.
- **Date:** 2026-11-24
- **Decided by:** project owner, 2026-11-24, task #0164 (plan reviewed before acceptance; M8 answers of task #0010);
  amendments: project owner, 2026-11-24, task #0167; project owner, 2026-11-29, task #0174
- **Relates to:** ADR 0010 (hook import cost), ADR 0012 (state files are disposable), ADR 0021 (packages),
  ADR 0022 (`state` key, 7-day prune)

## Context
M8 "user adaptation": the tooling should notice that a project repeats a workflow (the same command family, the
same MCP server) and offer to turn it into a project skill built from a recipe
(`recipes/command-skill`, `recipes/mcp-skill`, task #0163). Own skills already render from `angon_local/`; what is
missing is the signal and a way to ask once without nagging.

Constraints: the signal ships to M7 testers, whose counters may be exported (`tasks.py stats --json`), so it must
store nothing private; it runs on every Bash/MCP call, so it must be cheap (ADR 0010: a hook imports only its own
module); `.claude/angon/state/` is disposable and pruned after 7 days idle (ADR 0022), so nothing that must last
may live there; nothing may be generated without the user's consent.

## Options
1. **LLM or transcript analysis** (read session transcripts at session start, let a model spot workflows).
   Richest signal; costs tokens, is non-deterministic, reads private content, cannot be tested by a table.
2. **Deterministic counters from a PostToolUse hook** over argument-light keys, a threshold, one proposal line in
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
- Tooling feedback was a third signal until task #0167 dropped it: the feedback rule makes agents log entries
  without being asked (also positive ones), so it fired at once in every project, and for M7 testers the feedback
  file is the upstream report, not a local-fix queue. The feedback stats stay in `tasks.py stats --json`.

**Counting.** A PostToolUse hook with matcher `Bash|mcp__.*` (`components/patterns/settings.json`) runs a thin
entry script that imports only `angon.patterns` (stdlib `json`, `os`, `re`, `sys`, `time`). It never prints and
always exits 0; any error is swallowed (a counter is not worth a broken turn). Subagent calls count under the
parent's session id. Only successful calls are seen (PostToolUse). Per key the state file keeps `calls`, `sessions` (distinct sessions,
tracked with a ring of the last 8 short session ids, so its size is bounded; 8 since task #0174, so parallel sessions
do not evict live ids), `first` and `last` (dates) and `shown` (how often the session start proposed it). At the top
it keeps `since` (the day the file was created, kept while the file lives) and `sessions` (distinct sessions with a
counted call, the same ring): the denominator of the tuning data; a pruned file shows as a later `since`. At most
300 keys; on overflow the key seen longest ago is dropped. Writes are atomic (`patterns.json.<pid>.tmp` +
`os.replace`), with no lock: parallel calls may lose an update and the counts are approximate, which a threshold
tolerates. `decide` and the session start's `shown` write can race with the hook the same way (theoretical: a lost
`not-now` reset means one extra proposal). A missing, corrupt or foreign-version file is treated as empty and rewritten.

**Key normalization = the privacy rule.** From the first line of a Bash command: split on `&&`, `||`, `;`, `|`;
drop leading `cd`/`pushd` segments; drop leading `NAME=value` tokens; unwrap angon's `envrun <repo> -- <cmd>`.
A leading comment line is skipped (the first line that is not a comment counts). The program is the basename of the
first token; after an interpreter (`python*`, `bash`, `sh`, `zsh`, `node`, `ruby`, `perl`, with a version suffix) it
is the basename of the next token, the script, and with no script (a flag such as `-m`, `-c`, `-x`, or nothing) the
call is not counted: `python3 -m mod` is not counted, since a module name is not a workflow on its own and no skill
rule could tell a tool from a test runner. The program must match `^[a-z][a-z0-9_.:-]*$`, else nothing is counted. A
program with a file extension (a script: `deploy.sh`, `x.py`) is the key alone, so a script gives one key however it
is called (`python3 scripts/x.py` → `x.py`; `bash scripts/deploy.sh` and `./scripts/deploy.sh prod` → `deploy.sh`).
Otherwise the key is the program plus the next token only if that token matches the same regex (no `/`, `=`, `@`,
quotes, uppercase, digit first); otherwise the program alone. The keys are therefore **argument-light**, not argument-free:
the second token is kept when it is a plain word, and a plain word may still be a hostname (`ssh prod-db.acme.com`),
a file name (`sqlite3 data.db`) or a client name (`make deploy-customer-acme`). That is why the export reduces keys
(below). Nothing else is stored: no further arguments, paths with `/`, cwd, env values, output, full session ids.

**Not counted:**
- shell basics, git and gh, wrapper programs (`sudo`, `time`, `timeout`, `env`, ...) and shell keywords (`for`,
  `while`, `until`, `if`, `case`, `select`, `function`, `do`, `then`, `{`, `[`, `[[`): a stoplist of programs;
- interpreters with no script (`python3 -c ...`, `python3 -m mod`, `sh -x x.sh`) and generic keys that no skill
  would wrap (`curl` with no plain next token, `npm install`, `pip install`, `uv pip`, `pnpm install`,
  `yarn install`): a stoplist of keys;
- angon's own commands: any command naming `.claude/angon/` or `angon_tooling/`, and the targets of the `ops`
  Makefile (`make up`, `make logs`, ...);
- calls of angon's own generated scripts are not keys: `angon-get-fresh-main.sh` and `.claude/angon/bin/*`, however
  they are called (task #0234);
- a call whose key equals the key of a repo's configured `test_command` or `lint_command` (read from
  `.claude/angon.config.json` at hook time with `json`, as the guards do; no render import), so a narrowed test
  run (`... pytest -q tests/x.py`) is not counted either; the cost: `uv run` is never proposed in a uv repo;
- `mcp__angon-*` (angon's database servers), `mcp__ide*` (IDE diagnostics) and `mcp__claude_ai_*` (always-present
  claude.ai connectors).

**Thresholds** (constants): a Bash or MCP key ≥ 3 sessions and ≥ 10 calls (an MCP key needed only the sessions
before task #0167). A key counts only while its `last` day is within the last 30 days: lifetime counts, idle keys
ignored, not a sliding window (clarified in task #0165: the hook rewrites the state file on every call, so the per-file 7-day prune never drops an
idle key).

**Two files.**
- Counters: `.claude/angon/state/patterns.json`, declared in `component.json` `state` (disposable; pruned with the
  component or after 7 idle days, ADR 0022).
- Decisions: `notes/angon_patterns.json`, project-owned, never rendered or pruned
  (`{"version": 1, "decisions": {"<key>": {"answer": "now|not-now|never", "date": "YYYY-MM-DD"}}}`; a file with
  any other answer or a non-string date is invalid: no mapping of the earlier `yes|no|mute`).

**Consent.** At session start (source `startup`, or none; not after `/compact`, `/clear` or a resume, so an
unanswered line is not asked again mid-session) the `[angon status]` block shows at most **one** pattern line: the
undecided key over its threshold with the most sessions (then calls), naming the key, its counts, the recipe to
follow and the command that records the answer. The coordinator asks the user; nothing is generated before a `now`.
`python3 .claude/angon/bin/patterns.py decide <key> now|not-now|never` (allowlisted) records it:
- `now` → the coordinator follows the recipe with the user; the key is never proposed again;
- `not-now` → the key's counters are reset in the state file; it comes back after it crosses the threshold again;
- `never` → never proposed again, also after the state file was pruned; the decision stays in
  `notes/angon_patterns.json`, and the agent tells the user they can come back to it by reviewing the saved
  patterns (`patterns.py show`) or by asking to show them.
A broken counters or decisions file never hides the rest of the status block (one "patterns unavailable" note).

**Export.** `tasks.py stats --json` gains a `patterns` block: the file's `since` and `sessions`, a list of keys and a
list of decisions, each key reduced to its program (or `mcp__<server>`, or `*.<ext>` for a script, whose name may
name a client) plus `has_second` (whether a second token existed), with `calls`, `sessions`, `first`, `last`, `shown`
(keys) or `answer`, `date` (decisions). Threshold tuning needs the distribution of the
counts, not the names; the full keys stay in the local files, where the proposal line needs them. The session-id
ring is not exported.

**Out of scope:** transcript or LLM analysis, auto-generated skills, other signals (file edits, prompt phrases),
tunable thresholds, a scaffold command.

Implementation: counting, the component and the package in task #0164; the status line, `decide`, the decisions
file, the feedback signal and the export in task #0165; the amendments in tasks #0167 and #0174.

## Consequences
- A deterministic, table-tested key rule; counters can go to M7 testers unchanged.
- **Known privacy gap (local files only):** a plain token such as `deploy-prod-key123` or a hostname passes the
  regex and is stored as the second word of a key in the state and decisions files. The export carries only the
  program; the M7 export is still reviewed by the tester before sending.
- Runner keys are coarse: `npm run e2e` and `npm run build` both count as `npm run`; the recipe asks the user which
  workflow they mean. A third token would leak more script names; M7 data decides whether to refine.
- Commands that start with an unhandled shape (`(cd x && make)`, `"$BIN" x`, uppercase programs) are not counted.
- One more Python start per Bash/MCP call (~30–50 ms; with `hud` on, two PostToolUse hooks). Read/Edit/Grep calls
  are not matched.
- Counters restart after 7 idle days or a render that disables the package; decisions survive both.
- A `never` key stays hidden when the counters are pruned; the decisions file is the project's to edit or delete.
- Thresholds change only in code (fine for 0.x).
