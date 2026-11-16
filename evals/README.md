# Evals

Scenarios that run headless Claude Code (`claude -p`) on the shop fixture and score the result (ADR 0009).
Evals cost real model usage: they are started by hand and are never part of the pytest suite.

## Run
```
python3 scripts/run_evals.py trial_web_tests --out ~/code/angon_evals/2026-11-17_trial_web_tests --runs 3
```
Options: `--arm angon|bare|both` (default: the scenario's `ARMS`), `--model M` (default: the fixture config's
models), `--budget USD` per run (default 1), `--max-total-usd` (default 10: later runs are skipped and counted),
`--timeout S` per run (default 600), `--ws-root DIR` (default `~/angon_evals_ws`).

Before the first run on a machine, trust each workspace once (`claude -p` ignores the allow rules of an untrusted
dir, so the runner refuses to start until it is trusted):
```
mkdir -p ~/angon_evals_ws/angon && cd ~/angon_evals_ws/angon && claude   # accept the dialog, /exit
```
The same for `~/angon_evals_ws/bare` before a baseline run. The `--ws-root` must not lie under a trusted dir: an
interactive session inherits a parent's trust and shows no dialog, but `claude -p` checks the exact path only
(Claude Code 2.1.325). `--out` and `--ws-root` must lie outside any dir with `CLAUDE.md`
or `.claude/` (Claude Code would load it into every run); `--out` must be absent or empty. Runs are sequential.

Each run: the fixture is rebuilt in `<ws-root>/<arm>` (`--render` for `angon`, `--bare` for `bare`), `claude -p` runs
there with `--setting-sources project,local --strict-mcp-config --permission-mode acceptEdits`, without the
calling session's `CLAUDE_*` env and without auto-memory, then the checks run and the workspace moves into the
result dir.

## Results
```
<out>/result.json                                rates per scenario x arm, models, Claude Code + tooling version, cost
<out>/<scenario>/<arm>/run-<n>/run.json          exit code, timeout, models, cost, denials, each check
<out>/<scenario>/<arm>/run-<n>/transcript.jsonl  raw stream-json
<out>/<scenario>/<arm>/run-<n>/stderr.log
<out>/<scenario>/<arm>/run-<n>/workspace/        the fixture after the run
```
`rate` = runs with every check passed / runs (the headline number); `mean_score` = mean fraction of checks passed.
A timed-out run is failed.

## Scenario format
`evals/<name>.py`, plain Python:
```python
PROMPT = "..."                        # required
CHECKS = [ran_web_tests, repos_clean]  # required: functions check(run) -> bool; one that raises counts as failed
ARMS = ("angon",)                     # optional; "bare" = the fixture without angon
ALLOWED_TOOLS = ["Bash(python3 *)"]   # optional extra --allowedTools for both arms
BUDGET_USD = 1.0                      # optional, wins over --budget
TIMEOUT_S = 600                       # optional, wins over --timeout
ANGON_ONLY = {"task_dir_created"}     # optional: checks not scored in the bare arm
```
A check gets a `Run`: `run.workspace`, `run.repo(name)`, `run.git(name, *args)`, `run.events` (parsed
transcript), `run.calls` (`ToolCall(name, input, id, parent, ok)`: `parent` = the subagent's Agent call id or None,
`ok` = the call returned without error, so denied and hook-blocked calls are `False`), `run.bash_commands()`,
`run.files_used(tools)`, `run.meta` (model, models, claude_code_version, cost_usd, permission_denials, ...) and
`run.result_text`.
