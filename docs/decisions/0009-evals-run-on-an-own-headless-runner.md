# 0009 — Evals run on an own headless runner, not `claude plugin eval`

- **Status:** accepted
- **Date:** 2026-11-16
- **Decided by:** project owner, 2026-11-16, task #0036 (choice made in task #0035)

## Context
Milestone M1 needs scenario evals of a rendered angon project: a scenario runs k times on a fresh fixture
(`fixtures/shop/`, `scripts/make_fixture.py`), the result is a rate; checks look at artifacts (`task.json`,
memo, git log, contract files) and at the transcript (which tools and files were used); a run records the
model ids, the Claude Code version and the cost; an "angon vs no angon" pair of arms gives a baseline.

Claude Code 2.1.325 ships `claude plugin eval` (runs per case, scores, parallelism, cost cap, a with/without
ablation). A spike (task #0035, one trial run plus the official docs) found:
- its runs load only a plugin: project `CLAUDE.md`, `.claude/` and `settings.json` are never read, even when
  the workspace contains them, so a rendered angon instance never loads;
- git hooks are switched off in every run, so angon's `pre-push` and `commit-msg` hooks cannot be exercised;
- graders cannot run code: no checks on git history, JSON fields or byte-equality of two files;
- its with/without ablation compares "plugin loaded" with "no plugin", which says nothing about angon;
- workspaces go to the system temp dir.

## Options
1. **`claude plugin eval` with angon packaged as a plugin.** Official, maintained, has scoring and cost
   control. Measures a second product (a plugin copy of the skills and hooks, no `CLAUDE.md`, no project
   permissions, no git hooks), not what users run; artifact checks need the agent to grade itself.
2. **Own headless runner.** A stdlib Python script builds a fresh fixture per run, starts
   `claude -p --output-format stream-json` in it, and checks the workspace and the parsed transcript with
   plain Python functions. Arms are fixture variants (rendered / bare). We own the code and track the
   stream-json format.
3. **Hybrid** (plugin eval for transcript checks, own code for artifacts). Two tools, and the plugin-eval half
   still never loads the instance.

## Decision
Option 2. `scripts/run_evals.py` runs scenarios (`evals/<name>.py`: a prompt and a list of check functions)
k times per arm, sequentially. Each run rebuilds the fixture in a fixed workspace per arm, runs `claude -p` with
project and local settings only (`--setting-sources project,local`, `--strict-mcp-config`), without the calling
session's `CLAUDE_*` environment and without auto-memory, under `acceptEdits` with a per-run budget and timeout,
then moves the workspace into the run's result dir. It writes each run's transcript, a `run.json` and one
`result.json` with the rates, the model ids, the Claude Code version, the tooling version and the cost. Evals
are started by hand; they are never part of the pytest suite.

The workspace path is fixed (`<ws-root>/<arm>`) because `claude -p` ignores the allow rules of a workspace whose
trust dialog was never accepted, and a fresh path per run is never trusted. The owner trusts each path once
interactively; the runner only reads `~/.claude.json` and stops with an instruction when the path is not
trusted. The path must not lie under a trusted dir: an interactive session inherits a parent's trust
and shows no dialog, while `claude -p` checks the exact path only (Claude Code 2.1.325), so the default
`--ws-root` is `~/angon_evals_ws`, outside the usual trusted code dirs. Copying the rules into `--allowedTools` (measures another loading path) and writing the trust flag
from the runner (edits the user's Claude Code state) were rejected.

From plugin eval we borrow the design only: run score = fraction of checks passed, k runs per case, a
with/without pair, one JSON result with the version.

## Consequences
- Easier: evals exercise exactly what users run — `CLAUDE.md`, skills, agents, project permissions, PreToolUse
  guards and git hooks; any check is a few lines of Python; transcripts are kept next to the result.
- Harder: we own the runner and depend on the `claude -p` stream-json format (helpers degrade to null
  fields; the Claude Code version is recorded in every result); no OS sandbox comes for free, so evals run only
  on our own fixture, outside any project dir (the runner refuses an out dir or workspace root under a
  `CLAUDE.md` or `.claude/`). Runs cannot run in parallel (one trusted workspace per arm).
- One manual step per machine: trust `<ws-root>/angon` and `<ws-root>/bare` once.
- Each run costs real model usage; budgets per run and in total are flags of the runner.
- Revisit when: `claude plugin eval` can load a project's configuration and git hooks, or angon ships as a plugin.
