# 0015 — Hard checks over prompt rules: the M4 coverage table

- **Status:** accepted (2026-11-21, task #0114)
- **Date:** 2026-11-19
- **Decided by:** project owner, 2026-11-19, task #0102

## Context
Roadmap M4 goal: what depends on model obedience is enforced by scripts. Principle (synthesis §7.4, points 2
and 3): a feedback failure that repeated, or that had effects outside its task, becomes a hard check (script or
hook), not another prompt sentence; the prompt keeps a one-sentence rule plus a pointer.

M4 exit criterion: every synthesis §7.3 entry and every Y12 entry has a mechanism or a deliberate rejection in an
ADR. This ADR is that record. It also covers every bullet of the M4 roadmap section and the playground feedback
written after the newest entry §7.3 cites (2026-11-04; the playground file has no entry after 2026-11-09). Most of
§7.3 and Y12 was done in M0 to M3, so M4's real scope is smaller than the source lists.

Statuses: `done <sha>` (commit in this repo, checked in code or tests), `M4 #01xx` (task), `rejected` (reason),
`deferred M5+`.

## Coverage table

### Synthesis §7.3 (soft rules that failed in practice)

| # | entry | status | evidence |
|---|---|---|---|
| 7.3-1a | git run from `tasks/` (symlink into the docs repo) pushed generated status to `main` | done 48c60ea | `git_guard.py` `in_work_dir` (realpath of `tasks/`, `notes/`); pre-push hook 6475ad7 |
| 7.3-1b | block committing generated files (status page) | rejected | the failure path (git from `tasks/`) is blocked; a pathspec check per commit is guard growth (ADR 0004) |
| 7.3-2 | report "placeholder" instead of the format | done #0107 e3c72e3 | report file written by a mechanism, close checks a `## Tests` section captured on the task branch (the head is information only, ADR 0018); headings gated on `SubagentStop` (#0122 717a5f3, ADR 0020) |
| 7.3-3 | maps edited by hand without `check_maps.py` | rejected | LLM maps are dropped (ADR 0014); nothing left to lint at close |
| 7.3-4 | test command run differently than configured (`envrun ... pytest`) | done #0106 4efb641 | `tasks.py test` runs the configured command verbatim, records it |
| 7.3-5 | e2e outside CI broke after a green close | done #0106 4efb641 | `repos[].close_checks` by `touched` glob |
| 7.3-6 | contract-first: no place for a planned contract | done 6d1f3f3 | ADR 0013: contract task + frozen copy in the task dir (`check.freeze`), close 7602d76 |
| 7.3-7a | session status from a stale `tasks_map.json` | done db1c5a9 | `session_status.py` reads `task.json` through `angon.tasks` |
| 7.3-7b | warn about another active coordinator session | done #0109 b054a7f | statusline session state, warning in session status |
| 7.3-8 | `--touch a --touch b` keeps only the last | done 374bbb2 | `action="extend"`; `test_update_touch_repeats_and_commas` |
| 7.3-9 | no `update --title` / `--depends-on` | done f87ae77 | both in `tasks.py update` (`--title` since bb2b57a); the playground ran an older pin |
| 7.3-10 | tmp-guard blocks deleting `tmp/` that cleanup proposes | done 374bbb2 | `tasks.py cleanup --delete` limited to candidates; 4f5e9b1 refuses top-level dirs |

### Y12 (small items from feedback 2026-11-07..09)

| # | entry | status | evidence |
|---|---|---|---|
| Y12-1 | tmp-guard blocks reading the harness's background output | done 2fcb929 | `tmp_guard.py` `HARNESS_DIR` read-only |
| Y12-2 | `prchecks` has no time limit (subagent Bash 120 s) | done 2fcb929 | `--timeout` default 110; 5168880; `test_prchecks_default_limit_below_subagent_bash_timeout` |
| Y12-3 | newest handoff picked by name, not write time | done 2fcb929 | `newest_handoff` by mtime; `test_session_status_newest_handoff_by_mtime` |
| Y12-4 | stacked PR: retarget the child after the parent merges | done #0108 27ac584 | `prs.py` `baseRefName`, "retarget" in HUD/status |
| Y12-5 | `export-setup` without Claude on the other machine | deferred M5+ | roadmap M5 |

### Roadmap M4 section

| # | entry | status | evidence |
|---|---|---|---|
| M4-1 | close: test and lint run verbatim from config, result in the memo | done #0106 4efb641 | `tasks.py test` records `{repo, check, cmd, head_sha, ok}`; close checks the record at HEAD, re-runs nothing |
| M4-2 | close: `check_maps` on maps in `touched` | rejected | as 7.3-3 (ADR 0014) |
| M4-3 | close: optional `repos[].close_checks` by `touched` pattern | done #0106 4efb641 | as 7.3-5 |
| M4-4a | close: a contract change needs a registry update or "no impact" | done 7602d76 | `tasks.py close` contract checks block `done`; fixes in M4 #0103, #0104 |
| M4-4b | close: a change in indexed code needs map regeneration | rejected | the code index is rebuilt by a script in about 1 s (ADR 0014); a staleness gate waits for a usage signal (idea 0096) |
| M4-5a | Z14: code change without test change needs a reason | done #0106 4efb641 | companion-path rule with `--reason` |
| M4-5b | Z14: repo QA commands run like the test command | done #0106 4efb641 | `close_checks` |
| M4-6 | ADR: specialist report capture (Y4, F16) | done #0107 e3c72e3 | plan-only pass + ADR in the task |
| M4-7 | external state (PR, CI, branch) from commands (Y10) | done #0108 27ac584 | `tasks.py pr-state`, pasted by the handoff skill |
| M4-8 | stacked PR reminder (Y12) | done #0108 27ac584 | as Y12-4 |
| M4-9 | single source of git, test-first and ADR rules (F12(2), F12(3)) | done #0111 c70caf7 | duplicate-block test + word-budget test |
| M4-10 | lean `CLAUDE.md` (F13: at most 50 % of today) | done #0112 dbbdd65 | budget test from #0111; see "Where the remaining prompt rules live" |
| M4-11 | grants in skills (Y9) | done #0109 b054a7f | narrowed: `## Standing orders` in the milestone memo, shown in status; a grant command is rejected (ADR 0005 chose static permission rules) |
| M4-12 | `tasks.py roadmap` view (Y11) | done 80df4e6 | `roadmap.py` + `make roadmap`; HTML page ba96224, 00fc06e; `test_roadmap.py` |
| M4-13 | model per task (Y13) | done #0109 b054a7f | `model` in `task.json`, passed to the Agent call; per repo exists (3fcc285) |
| M4-14 | spec-driven: OpenSpec / Spec Kit updated, check at close (Z14) | done #0106 4efb641 | companion-path rule for `repos[].spec` |
| M4-15 | session status warns about another coordinator session | done #0109 b054a7f | as 7.3-7b |
| M4-16 | evals: no commit on red tests, report format, contract change mid-task | done #0113 1a8c55e | scenarios + close measures, k=1 smoke |
| M4-17 | outcome metrics for S3 (Y5) | done #0113 1a8c55e | `fix_within_14d`, feedback per 10 tasks done bc05f34; `close_checks_green_first_time` not computed yet (`stats` prints it as not available; the #0106 `test_runs` records hold the data), deferred M5; `red_ci_after_push` deferred M5+ (CI is not a gate, ADR 0002) |
| M4-X1 | exit: S3 with outcome metrics not worse than baseline | done #0114 | no eval check below M1 or v0.5.0 (fixture only, playground not migrated); outcome metrics of the dogfooding project `tasks.py stats` as of 2026-11-16 vs 2026-11-21: fix within 14 days 67% → 47%, feedback per 10 tasks 8.6 → 6.4 ([baselines/2026-11-21_evals.md](../baselines/2026-11-21_evals.md)); its instance runs 0.5.0, so M4 mechanisms are not dogfooded yet |
| M4-X2 | exit: rendered `CLAUDE.md` ≤ 50 % of F13 words; test finds duplicated rule blocks | done #0111 c70caf7, #0112 dbbdd65 | `tests/test_prompt_text.py` (shop 4380 → 1903 words) |
| M4-X3 | exit: every §7.3 and Y12 entry has a mechanism or a rejection | done #0114 | this table: every row done, rejected, covered or deferred M5+ |
| M4-X4 | exit: evals green, no regression | done #0114 | k=3: red_tests, specialist_report_format (re-scored), contract_change_midtask 3/3 |

### Playground feedback after 2026-11-04 (repeated soft-rule failures)

| # | entry | status | evidence |
|---|---|---|---|
| PG-1 | 2026-11-04, 2026-11-08: subagents cannot finish `prchecks` in one Bash call | done 2fcb929 | as Y12-2 |
| PG-2 | 2026-11-07: e2e outside CI broke specs again (repeat of 2026-11-04) | done #0106 4efb641 | as 7.3-5 |
| PG-3 | 2026-11-07: skills ask "Start…?" despite granted autonomy | done #0109 b054a7f | as M4-11 |
| PG-4 | 2026-11-07: config key to allow `gh pr merge` | rejected | merging is a human action (ADR 0001); rejected in roadmap M0 |
| PG-5 | 2026-11-08 (also 2026-10-17, 2026-10-27): analysis subagent refuses to write its report file | done #0107 e3c72e3 | capture writes the final text of the subagent, so no subagent writes report files; #0107 scope covers non-specialist subagents too |
| PG-6 | 2026-11-08 (two entries): mappers misread other repos' change-recipe steps | rejected | `docs/change-recipes.md` is dropped (ADR 0014, M4 #0105) |
| PG-7 | 2026-11-09: handoff claimed a PR merged while it was open | done #0108 27ac584 | as M4-7 |
| PG-8 | 2026-11-09: idea children block `parent_complete` | done 2a5cbd1 | Y8; `test_queue_milestone_with_only_idea_children_needs_planning` |
| PG-9 | 2026-11-07..09: handoff mtime, harness output, roadmap view, export-setup, stacked PR | covered | Y12-1..5, M4-12 |

M4 tasks outside these sources: #0103 and #0104 (contract check and OpenAPI classifier fixes, M3 review), #0105
(remove the maps dropped by ADR 0014, with migration), #0110 (guards fail closed).

## ADR 0014 narrowed
ADR 0014's Consequences list as M4 work "generate Request flow from the contracts registry" and "Python HTTP client
calls in the code index". M4 does neither:
- the contract graph comes from `contracts.py list` (and `who-consumes`);
- "Request flow" stays hand-written on the narrative page;
- code index extensions wait for a usage signal (idea 0096 first); the M3 review advises no index investment without
  one.

## Where the remaining prompt rules live
Added with task #0112 (decided by: project owner, 2026-11-20, task #0112). A rule that no script enforces stays
prompt text, in one of two places:
- **Always loaded (`CLAUDE.md`):** role, routing (skills table, maps, specialists) and the hard rules that fail
  silently when forgotten in a turn with no skill active (git levels, never merge, task dirs and no system temp,
  task metadata through `tasks.py`, quoted user decisions, guard blocks go to the user, handoff before
  auto-compaction, no quotes or secrets in tracked docs, docs change with the code, tooling feedback). An enforced
  rule is one sentence there plus a pointer. A word budget on the `shop` fixture (`tests/test_prompt_text.py`)
  only goes down.
- **On demand:** workflow rules live in module rules files (`.claude/rules/angon-tasks.md`, `angon-docs.md`,
  `angon-tooling.md`), path-scoped so Claude Code loads them when a matching file is read or written, not at
  session start. The skill step that needs one says "read it now" and points to its section by quoted name;
  `test_pointers_resolve` checks that every named path exists and every quoted section is a heading or bold label
  in its target.

Consequence: a rules file without a valid `paths:` list loads in every session and silently escapes the budget,
so `test_every_rules_file_is_path_scoped` fails on one. Rejected alternatives: everything in `CLAUDE.md` (no
saving), and the rules inside skill bodies (one rule copied into three or four skills, against one source per rule,
task #0111).

## Carriers on demand (task #0139)
Added with task #0139 (decided by: project owner, 2026-11-23, task #0139). It sharpens the section above:
- **Always loaded** is role, routing and the hard rules that fail silently in a turn with no skill active; nothing
  else.
- **On-demand text lives in its trigger**: a path-scoped rule on the file the work opens (`angon-env.md` loads with
  `.env.example`), a script's `--help` or output (`envrun --check` and `--system` say what to do about a missing
  name), or the hook message that starts the action (`[angon usage]`, the first line of `[angon status]`). Then
  `CLAUDE.md` only names the carrier.
- An unscoped rules file is rejected: it loads like `CLAUDE.md` under another name and gains nothing.
- A section explains only the config values in use (the git levels of the configured repos).
- A second ratchet in `tests/test_prompt_text.py` covers the `shop` fixture with the recommended preset and the
  status line, so the env, ops and hud sections are budgeted too; the env section has its own word limit.

## Options
1. **A prompt rule per failure** — cheap to write / grows the always-loaded context and fails the same way again.
2. **A hard check for every failure** — consistent / guard growth against ADR 0004 and KISS for one-off failures.
3. **A hard check only for repeated or out-of-task failures, the rest rejected or deferred with a reason** —
   bounded scope, every entry accounted for.

## Decision
Option 3. The coverage table above is the M4 contract: each row names its mechanism, task, or reason. Task #0114
(M4 exit) checks each row against the shipped code, updates the statuses and flips this ADR to accepted.

## Consequences
- M4's open work is the `M4 #01xx` rows; of the 17 §7.3/Y12 rows, 9 are already done, 2 rejected and 1 deferred to M5.
- A new repeated failure during M4 gets a row (or an idea task), not a new prompt sentence.
- When accepted, ADR 0014's status gains "narrowed by 0015".
- Rejections are revisited if the same failure shows up again in feedback.
