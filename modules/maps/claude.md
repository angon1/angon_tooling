## Maps (routing)
Read the maps instead of exploring cold. Maps can lag the code: verify a claim before relying on it for a change.

- **Project map** — repos, services, request flow, where to look. It is always loaded:
  @docs/project-map.md
- **Repo maps** — read one before working in that repo (specialists read theirs themselves):
{{repo_maps_list}}
- **Cross-service contracts** — shapes of a registered contract: `python3 .claude/angon/bin/contracts.py show
  <id>` (config `contracts`). `docs/api-contracts.md` holds what no spec file holds: common rules, enforcers,
  proxies, mismatches, narrative contracts. Read both before any change that crosses a service boundary.
- **Change recipes** — cross-repo step lists (repo + file + symbol, in order) for recurring changes:
  `docs/change-recipes.md`. Read it before such a change.
- **Map conventions:** structure only (no task history, no roadmap state), `file` + `symbol` pointers (never
  `:line`), compact. `python3 .claude/angon/bin/check_maps.py` lints them; a finding is fixed by the next
  map refresh, not by hand.
- **Keeping the maps current:**
  - after a task that changes a repo's structure (new modules, endpoints, models, env vars, commands), run
    `/angon-update-repo-map <repo>` before closing the task;
  - after changes to service interactions, run `/angon-update-project-map`.
- The maps in `docs/` are project-owned files, created once and then maintained by those skills. Re-rendering
  never overwrites them; a newer tooling convention shows up as `check_maps.py` findings.
