# 0023 — The install wizard is the config source; /angon-init checks completeness

- **Status:** accepted; implemented by task #0148 (the wizard, `install.sh`, `options.json`, `conventions.git`) and
  task #0149 (`init-step` and the /angon-init rewrite)
- **Date:** 2026-11-23
- **Decided by:** project owner, 2026-11-23, task #0147 (direction 2026-11-20)
- **Extends:** [ADR 0021](0021-packages-json-and-config-schema-3.md) (packages and presets are the installer's
  choices), [ADR 0022](0022-disabled-component-leaves-nothing.md) (questions per component)

## Context
Today `install.sh` only bootstraps the init-phase skills, and `/angon-init` collects the whole config in one
LLM interview of eleven numbered questions (project, language, packages, repos, conventions, hub and layout,
models, handoff, env, databases). The answers are not reproducible, the interview repeats on every init, and
evals cannot build an instance without Claude. Vision §4.1 asks for a deterministic, repeatable install; the
M5b plan settles a stdlib Python wizard (`angon.py wizard`) called by `install.sh` and a non-interactive
`--preset`.

Two facts shape the design: the init dispatch (`discover.suggest_mode`) depends on more than the config's
existence (description candidates → start, empty repos), so a new completeness check must keep those drivers;
and a config key with a default cannot tell "chosen" from "never asked".

## Options
1. **Wizard writes `.claude/angon.config.json`; init re-asks what it wants.** Two sources of answers, the
   repeated questions the owner wants gone.
2. **Wizard writes the draft (`notes/angon.config.draft.json`) with answered and pre-filled keys only; a
   deterministic `init-step` reports what is missing per enabled component; init asks only that.**
3. **Wizard writes a separate answers file read by init.** A third file with its own format next to the
   draft and the config.
4. **Option texts per component in `component.json`** (instead of one `options.json`). Per-component
   ownership, but the wizard order is scattered and no local component needs its own question yet.

## Decision
Option 2, with one central `options.json`.

- **Wizard** (`angon.py wizard`, stdlib, called by `install.sh` before `bootstrap`; skipped when a config
  exists unless `--reconfigure`): asks the language Claude talks in (free text, default English), how to
  configure (here / with Claude), then the packages (preset `recommended` plus detected `databases`/`openspec`;
  a deselected package that others need is named and kept), the git level and the env access (`environment`
  on). The summary lists effects: files in project_dir, git hooks in each repo (they also check the user's own
  commits), what agents may do, how to change answers later and how to uninstall. It writes the draft with
  fixed key order and no timestamps. `--preset <names>` (a comma list of packages/presets) answers everything
  with the named list and the defaults (language English): the same fixture and preset give a byte-identical
  draft. No `--needs` flags.
- **Absent key = not answered.** The wizard writes only what the user answered or what it pre-fills
  (`project_name`, discovered `repos`). The "configure with Claude" choice writes only the language and the
  pre-filled keys.
- **The draft is the pending change set.** `init-step` reads the draft when it exists, else the config (both
  through `load_config`), and seeds the draft from an incomplete config. Answers always land in the draft;
  apply-config validates and writes the config. `install.sh --reconfigure` (the wizard pre-filled from the
  config) is the one way to change an answer later.
- **`options.json`** (tooling root, next to `packages.json`) is the one source of option texts: `key`,
  `component`, `ask` (`wizard` | `init` | `advanced`), and for asked entries `question`, `why`, optional
  `choices` (free text when absent), `default`. `advanced` entries carry no texts or defaults: the code
  defaults are the answers. A test keeps choices and defaults equal to the code constants. The check of
  user-facing config keys against the known-key list (apply-config alone ignores unknown keys, so typos pass)
  comes with the full entry list (task #0149).
  A disabled component's entries are never asked or required.
- **Completeness** (`angon.py init-step`): prints the mode (`complete` | `start` | `adopt` | `init`) and the
  missing keys. `start`/`adopt` come from `suggest_mode()` with "config or draft exists" in place of "config
  exists"; `adopt` only without config and draft facts. Required = the `wizard` and `init` entries of enabled
  components (explicitly present; `null` where allowed).
- **/angon-init**: `complete` → apply-config and render, zero questions. Otherwise it asks the missing choices
  one at a time with the option's `why`, writes them into the draft, and fills facts (repos, descriptions, test
  commands, databases) through angon-start, angon-adopt or the repo table. The configure-with-Claude path is the
  same loop over all choices; advanced options only when the user asks for them.
- **apply-config stays the only writer** of `.claude/angon.config.json`.
- **Git level:** `conventions.git` is the project default; `repos[].git` overrides it per repo and is filled
  from the default at load, so existing callers keep reading the repo's level.

## Consequences
- `install.sh` becomes interactive by default; evals and CI use `--preset`. Without a terminal and without
  `--preset` the wizard stops with that hint. All preconditions (python, init skills already installed) are
  checked before the first question.
- The summary says what the first render does with an existing CLAUDE.md or `.claude/settings.json` that angon
  did not write: /angon-init asks, then backs it up to `notes/angon_backup/` and replaces it.
- apply-config and export-setup write the config file as written: the `conventions.git` default filled at load
  never lands in `repos[].git`, so a later change of the default reaches every repo without its own level.
- `install.sh --reconfigure` needs an existing config (or, since task #0154, a draft not applied yet: it then
  starts from the draft) and never reinstalls the init skills (a rendered instance
  owns them). It drops each `repos[].git` equal to the default the wizard showed, so the new answer applies.
- angon-init's interview shrinks to facts and missing choices; angon-start and angon-adopt no longer propose
  packages or models (only a `+databases`/`+openspec` delta). angon-init writes `repos[].git` only for a repo
  that differs from the default.
- A config written before this ADR lacks explicit wizard keys: the first `/angon-init` asks them once;
  `--regenerate` never asks.
- `notes/installer_config_register.md` is superseded by `options.json`; every new user-facing config key gets an
  entry there (task #0148 tests that the wizard keys have texts).
- `language` is personal but lives in the shared config: a teammate's setup inherits it (known limit, no
  per-user override yet).
- The README states what lands in the repos (git hooks) and documents uninstalling; an uninstall command is
  left for later.
- `conventions.git` is an additive, optional schema 3 key (no schema bump).
- Not decided here: hub repo and `layout` questions, worktrees, export-setup without Claude (all M9 or later),
  `doctor` (task #0151), per-repo commit formats (M6), an `uninstall` command.
