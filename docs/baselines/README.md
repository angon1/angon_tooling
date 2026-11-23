# Baselines

Metrics of real projects, recorded before a change so later work can be compared with them. One file per
project and date; never mix two projects in one file. Produced by `tasks.py stats` (see
[features/tasks.md](../features/tasks.md)) or, for evals, by `scripts/run_evals.py` (see [features/evals.md](../features/evals.md)).

| file | project | tooling | Claude Code |
|---|---|---|---|
| [2026-11-16_playground.md](2026-11-16_playground.md) | playground (multi-repo test project) | v0.1.0 (9fb3982) | 2.1.325 |
| [2026-11-16_dogfooding.md](2026-11-16_dogfooding.md) | angon_tooling dogfooding project | v0.2.0 (8da1b78) | 2.1.325 |
| [2026-11-16_evals.md](2026-11-16_evals.md) | eval scenarios on the shop fixture (`run_evals.py`); reference of v0.3.0 | v0.2.0 (b054805) | 2.1.325 |
| [2026-11-18_evals.md](2026-11-18_evals.md) | S1/S2 eval scenarios after M3 on the shop fixture | v0.3.0 (49f9ce6) | 2.1.327 |
| [2026-11-18_map_eval_smoke.md](2026-11-18_map_eval_smoke.md) | map eval smoke (k=1, four map arms) on the shop fixture | v0.3.0 (49f9ce6) | 2.1.327 |
| [2026-11-19_playground_eval.md](2026-11-19_playground_eval.md) | map eval (k=1, four map arms) on the playground copy (6 repos) | v0.3.0 (f494261..71747e3) | 2.1.327 / 2.1.328 |
| [2026-11-21_evals.md](2026-11-21_evals.md) | M4 exit: thresholds + S3 vs M1 on the shop fixture | v0.5.0 (3a74b56) | 2.1.330 |
| [2026-11-23_evals.md](2026-11-23_evals.md) | M5a exit: `red_tests` + `specialist_report_format` vs v0.6.0 on the shop fixture | pre-v0.7.0 (8129689) | 2.1.330 |

How to read the numbers:
- Closed = status `done`, milestones and roadmaps excluded. Tasks closed before the `closed` field existed are
  dated by `updated`.
- "Fix within 14 days" counts a closed code task that got a bugfix/hotfix within 14 days, linked
  (`depends_on`/`parent`) or touching the same area (shared path prefix of 2+ components). The area rule
  overcounts, most in a single-repo project: read it as an upper bound and compare a project only with itself.
- "Feedback per 10 tasks" counts every entry of `notes/angon_feedback.md`, positive ones included.
