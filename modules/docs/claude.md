## Project docs (versioned)
Task files are private working notes. What the team should keep goes into versioned docs:
- **Project-wide** (architecture overview, cross-repo ADRs, roadmap, how we work, conventions) → the hub:
  {{docs_hub}}.
- **One area / one repo** → that repo's `docs/`:
  - `README.md` — what is documented where;
  - `architecture.md` — modules, data flow, key decisions;
  - `decisions/` — ADRs (`NNNN-title.md`) and the index `decisions/README.md`.
- **ADRs:**
  - Start from `.claude/angon/templates/docs/adr.md`: Status, Date, Context, Options, Decision,
    Consequences.
  - Add every ADR to the index of its `decisions/`. Supersede an ADR with a new one; never rewrite an
    accepted one.
- **No verbatim user quotes, secrets, env values or personal data in tracked docs.** Write
  `Decided by: project owner, <date>, task #<id>`. The quote stays in the task's `decisions.md`.
- **Missing docs skeleton:** a repo that has no `docs/` yet gets one inside a task, from the templates in
  `.claude/angon/templates/docs/` (`repo-README.md`, `architecture.md`, `decisions-README.md`). The hub gets
  `how-we-work.md` from there too.
- Docs change with the code they describe: the specialist updates its repo's docs in the same task, and
  reports it under "Map impact".
