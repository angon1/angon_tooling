## Project docs (versioned)
Task files are private; what the team keeps goes to versioned docs: project-wide → {{docs_hub}}; one repo → its
`docs/` (`architecture.md`, `decisions/` ADRs, `features/`).
- **Never** put verbatim user quotes, secrets, env values or personal data in tracked docs: write
  `Decided by: project owner, <date>, task #<id>`.
- Docs change with the code they describe, in the same task (the specialist updates its repo's docs and reports
  it under "Changed"): a behavior change with no features update is not done.
- When a decision needs an ADR, the ADR flow and the features flow: `.claude/rules/angon-docs.md` (the planning
  and close steps of the skills read it).
