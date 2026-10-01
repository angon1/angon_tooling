## Maps (routing)
Read the maps instead of exploring cold. Maps can lag the code: verify a claim before relying on it for a change.

- **Project map** — repos, services, request flow, where to look. It is always loaded:
  @docs/project-map.md
- **Repo maps** — read one before working in that repo (specialists read theirs themselves):
{{repo_maps_list}}
- **Cross-service contracts** — endpoints and payloads between services: `docs/api-contracts.md`.
  Read it before any change that crosses a service boundary.
- **Keeping the maps current:**
  - after a task that changes a repo's structure (new modules, endpoints, models, env vars, commands), run
    `/angon-update-repo-map <repo>` before closing the task;
  - after changes to service interactions, run `/angon-update-project-map`.
- The maps in `docs/` are project-owned files, created once and then maintained by those skills. Re-rendering
  never overwrites them.
