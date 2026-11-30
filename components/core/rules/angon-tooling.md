---
paths:
  - "angon_local/**"
  - ".claude/angon.config.json"
  - "notes/angon.config.draft.json"
---

# Changing the project's tooling
Who owns what is in "Changing the tooling" in CLAUDE.md. How to change it:
- **Project-owned files** (the seeded `Makefile`, `setup_<project>.sh`, `CLAUDE.local.md`, `angon_local/`, the
  names in `layout.keep_in_project_dir`) are written once, then the project's. The tooling never checks them for
  age or freshness, and never flags them as misplaced.
- **Config key first.** A project change that only sets a value, a list or a level (keep a file in project_dir, a
  lint command, how much git autonomy a repo gets: `repos[].git`) is a config key, not a copied file. Look for the
  key first (README of angon_tooling); if there is none, log it as feedback and only then override a file.
- **Config changes:** copy `.claude/angon.config.json` to `notes/angon.config.draft.json`, edit it, then
  `python3 angon_tooling/scripts/angon.py apply-config notes/angon.config.draft.json`, then run
  `python3 angon_tooling/scripts/angon.py render` yourself (only the `/angon-init` skill is user-only, not render).
- **Overrides in `angon_local/`**, same layout as angon_tooling (`angon_local/stacks/<name>.md`,
  `angon_local/components/<component>/<path>`, or a whole new component). A file there replaces the upstream file at the
  same path: copy the upstream file first, then edit the copy, then run
  `python3 angon_tooling/scripts/angon.py render`. `angon_local/` is shared by `/angon-get-setup-script`. When an
  overridden upstream file changes later, render prints one warning: compare and merge the override.
- Your own skill (a local component with a routing row): `docs/how-to/own-skill.md` and `recipes/` in angon_tooling.
- Ideas that would help every project go to `notes/angon_feedback.md` (for upstream).
- Working on your own fork of angon_tooling? `"tooling": {"editable": true}` in the config lifts the guard.
- Personal overrides go in `.claude/settings.local.json` and `CLAUDE.local.md`, which angon never touches.
