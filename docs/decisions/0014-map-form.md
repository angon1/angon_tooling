# 0014 — Map form: deterministic code index plus one short narrative page

- **Status:** accepted, narrowed by 0015
- **Date:** 2026-11-19
- **Decided by:** project owner, 2026-11-19, task #0097

## Context
Roadmap M3 item 9: which form of map helps agents most. Today the tooling ships LLM-written maps: the project map
(`@`-imported into CLAUDE.md), repo maps `docs/repos/*.md` (`/angon-update-repo-map`), `docs/api-contracts.md`,
`docs/change-recipes.md`, and a map-refresh step at task close. They cost tokens to write, to keep current and to
carry in every request, and they lag the code.

Two evals compared four arms (a: LLM maps, b: no maps, c: deterministic code index + short narrative page,
d: graphify AST graph), k = 1:
- [shop fixture smoke](../baselines/2026-11-18_map_eval_smoke.md) (task #0092): 20/20 pass, no discrimination;
  a full LLM map regeneration costs about 1.11 USD against about 1 s and 0 tokens for an index.
- [playground copy](../baselines/2026-11-19_playground_eval.md) (task #0097): a copy of a real 6-repo project,
  about 100k lines of non-test code, five scenarios (locate, architecture, synthetic cross-repo field, two real
  queued tasks).

| arm | pass | cost USD | wall s | search_total |
|---|---|---|---|---|
| a mapped | 4/5 | 9.46 | 3055 | 229 |
| b none | 5/5 | 7.23 | 4100 | 170 |
| c indexed | 5/5 | 6.89 | 3112 | 184 |
| d graphify | 5/5 | 6.04 | 2936 | 184 |

Pass rate does not discriminate (floor effect: 1-11 searches before the target in every arm). Arm a's extra cost is
map upkeep (`pg_0382`: two extra map specialist runs, about 32 Edits on map files, 2.7x the cache-read tokens of
arm b); its one miss is a contract copy not refreshed. The index (c) and the graph (d) were queried only 1-6 times
per run. d is cheapest and fastest, c close; the gap is within k = 1 noise.

## Options
1. **a: LLM-written maps (today)** — prose an agent reads at once / most expensive arm, upkeep at every task close,
   lags the code, one real miss.
2. **b: no maps** — zero upkeep / slowest arm (4100 s), and no cross-service overview for planning.
3. **c: deterministic code index + one short narrative page** — stdlib, regenerated in about 1 s at no token cost,
   never stale; the narrative carries what code cannot (product, request flow, local run) / second-cheapest, used
   lightly by agents in these scenarios.
4. **d: graphify** — cheapest and fastest here / an external dependency with its own release cycle, integration and
   install cost; the gain over c is within noise.

## Decision
Option 3: the deterministic code index is the map form, developed KISS. It is kept together with one short narrative
page (Product / Request flow / Local run), refreshed only when the cross-service flow or the local run changes.

Dropped (removal planned in M4, not done in task #0097):
- LLM-written repo maps `docs/repos/*.md` and `/angon-update-repo-map`;
- `docs/api-contracts.md` (shapes come from the contracts registry, ADR 0013) and `docs/change-recipes.md`;
- the map-refresh step at task close.

This narrows ADR 0013 section 6: the prose `docs/api-contracts.md` it keeps for common rules, proxies and
mismatches goes away; what is still needed of it moves to the narrative page or the contracts registry, and
`angon-update-project-map` shrinks to that page.

Graphify is not part of 1.0 (dependencies, integration cost). After 1.0.0 it may come as an optional integration,
only if a re-eval (indexed vs graphify, k >= 3, on the finished tooling) shows a clear win.

## Consequences
- No more token cost for map upkeep at task close, and no stale repo maps; session start stops flagging maps that
  lag the code (only the narrative page remains).
- Agents lose the prose repo overview; they query the index and read code. Repo docs (`architecture.md`, ADRs,
  features) stay.
- M4 work: remove the dropped maps, skills, seeds and close step; generate "Request flow" deterministically from the
  contracts registry; add Python HTTP client calls (httpx / requests) to the code index, matched to contract
  operations like TS fetch calls.
- Limits of the evidence: k = 1; pass rate did not separate the arms; the index was available rather than used; the
  scenarios did not test vocabulary mismatch, implicit cross-repo coupling or very large codebases. Harder evals are
  planned after 1.0.0. A clear failure of c there (or a clear graphify win) reopens this decision.
