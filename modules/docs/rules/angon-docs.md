---
paths:
  - "**/docs/**"
  - "**/README.md"
---

# Versioned docs
- These files are tracked and read by the team. No verbatim user quotes, secrets, env values or personal data:
  record decisions as `Decided by: project owner, <date>, task #<id>`.
- ADRs: `docs/decisions/NNNN-title.md` from `.claude/angon/templates/docs/adr.md`, listed in
  `docs/decisions/README.md`. An accepted ADR is superseded, never rewritten.
- Project-wide topics belong in the hub (see "Project docs" in CLAUDE.md), not in one repo's docs.
- Generated files (status page, maps under `docs/repos/`, `docs/db/`) are never edited by hand.
