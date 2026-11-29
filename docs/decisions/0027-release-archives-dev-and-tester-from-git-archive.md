# 0027 — Release archives: dev and tester, built from `git archive`; the source is the publication form

- **Status:** accepted
- **Date:** 2026-11-29
- **Decided by:** project owner, 2026-11-29, task #0178 (the feedback split between the packs); accepted with the
  update consequence by project owner, 2026-11-29, task #0183
- **Relates to:** ADR 0021 (packages and presets), ADR 0002 (the release gate)

## Context
Releases leave the git checkout: a user unpacks an archive in project_dir and runs `install.sh`. GitHub's own source
archive unpacks to `angon_tooling-<ver>/` and carries every development file. Two audiences: the normal release,
where feedback is the user's own (`/angon-feedback`, on request), and external testers, whose installs should log
friction with the tooling by themselves (component `feedback`) and who get a tester guide.

## Options
1. **Source = tester form** (`feedback` in `recommended`); the dev build strips it. — Dogfooding unchanged; but the
   README, feature docs and golden describe a form nobody receives, and the main release is the rewritten one.
2. **Source = dev form** (`feedback` its own package, not in `recommended`); the tester build adds it. — The normal
   release is a plain `git archive`; docs and tests describe what ships; a project that wants the automatic entries
   names the package. One extra package name in configs that used it.
3. **Two branches or a config flag** for the packs. — More to keep in sync, no gain.

## Decision
Option 2. `.gitattributes` `export-ignore` decides what is left out (tests, fixtures, evals, ADRs, baselines, the
top-level `docs/*.md`, `BACKLOG.md`, `.github/`, dev scripts, `TESTER.md`). `scripts/build_release.py` writes the
dev archive as the gzipped `git archive --prefix=angon_tooling/` of a ref, and the tester archive from the same tar
with `feedback` appended to `recommended` in `packages.json` and `TESTER.md` added; each gets a `.sha256`. The
check is behavioural: a project rendered from each archive names only paths the archive holds.

## Consequences
- The README and the shipped docs name development files as "in the source repo".
- Configs that relied on `recommended` for the automatic entries add `"feedback"` (CHANGELOG migration).
- A config from the install wizard names the preset (`recommended`), so in a tester install the automatic entries
  depend on which archive is unpacked: tester updates use the `-tester` archive (TESTER.md), and the setup script
  always fetches the dev archive.
- A new path named by rendered text that is export-ignored fails `tests/test_build_release.py`.
- Revisit if a third pack appears: then a pack definition file beats a hard-coded transform.
