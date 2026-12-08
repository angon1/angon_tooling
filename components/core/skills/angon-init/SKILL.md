---
name: angon-init
description: Initialize or regenerate angon_tooling in this project_dir — run init-step, dispatch to angon-start (nothing yet) or angon-adopt (existing code), ask only the config keys still missing, one at a time, apply the draft and render the coordinator instance. Use when the user runs /angon-init or asks to set up / re-render the project tooling.
argument-hint: "[--regenerate] [path to a project description / blueprint file]"
disable-model-invocation: true
---

# angon-init

You set up (or refresh) the angon_tooling coordinator instance in the current project_dir.
Arguments: `$ARGUMENTS`

The tooling source is `angon_tooling/` in project_dir (it holds `scripts/angon.py`; if it is elsewhere, use the dir
that does). `angon.py` is deterministic: it says what is missing, validates and renders. **Your part:** the facts
about the project and the answers the user still owes. Talk in the config's `language` once it is set.

## 1. Dispatch
`--regenerate` in `$ARGUMENTS` (and a config exists): run `python3 angon_tooling/scripts/angon.py render`, report
its summary (written / removed / seeded / unchanged) and stop. No questions.

Otherwise run `python3 angon_tooling/scripts/angon.py init-step`. It reads `notes/angon.config.draft.json` when it
exists, else `.claude/angon.config.json`, creates the draft when it is missing, and prints JSON: `config` (the file
it read), `mode` and `missing` (the keys still to answer, in question order). Exit 1 means the config is an older
schema: the message holds the exact edits; propose them, write them into the draft, apply it (step 4) and run
init-step again.

- `complete` → step 4.
- `start` (no repos with code, no description) → read `.claude/skills/angon-start/SKILL.md` and follow it; pass on
  any idea from `$ARGUMENTS`.
- `adopt` (repos with code, no facts yet) → read `.claude/skills/angon-adopt/SKILL.md` and follow it.
- `init` → step 2.

`$ARGUMENTS` naming a description file: read it and continue as `init`, even when the mode says `start`. When
`.claude/skills/angon-start` or `angon-adopt` is missing (an old bootstrap), run `./angon_tooling/install.sh
--force` first. A user who clearly wants something else ("just init, I'll answer") is followed.

## 2. Missing choices, one at a time
The items with `"ask": "wizard"` are choices. Take the first one only:
- show its `question`, its `why` in one line, and the `choices` (value + label) with the `default` marked;
- the user may ask "why?" or "what if I pick X?": answer from `why`, the labels and `angon_tooling/README.md`;
- write the answer into the draft at its dotted key (`conventions.git` → `"conventions": {"git": ...}`); `packages`
  is a list of preset and package names;
- run init-step again before the next question: an answer can add one (`env.access`, or `commit_format` after
  `tickets`).

Never ask a key init-step does not list: a key that is present is the user's earlier answer.

## 3. Missing facts
The items with `"ask": "init"` are facts about the project. Fill them from what you already have (a description
file, `notes/project_scan.md`, the repos) and confirm; ask only what nothing tells you.
- **`project_name`, `project_description`:** two sentences from the description file or the repos; one question
  otherwise.
- **`repos` empty:** from a description file, create each repo with `git init -b main <name>` in project_dir;
  otherwise let the user choose: (a) they name the repos and you create them, (b) they describe the project and you
  propose a structure (mono or multirepo, a one-line reason) and create it once they agree, (c) they clone the
  repos themselves and run `/angon-init` again. Never create remotes.
- **The repo table:** for the `repos[].*` items, read only the README, the manifests and the CI workflow of each
  repo. Show one table the user corrects in one reply: name, `alias` (short, for a long name: it names the
  specialist), `description` (one line), `stacks` (from `python3 angon_tooling/scripts/angon.py discover`
  `suggested_stacks`), `test_command` (`null` = no tests; for an empty repo the command its stack will use),
  `lint_command` (from the repo's scripts or CI, runs before every commit), `"workflow": "trunk"` for a repo
  without task branches (often docs), `spec` (`openspec` / `speckit` as discover detected it), and `git` only for a
  repo whose level differs from `conventions.git`.
- **`databases`** (the `databases` package is on): per database a lowercase name (it names the MCP servers), the
  env var NAMES (one URL variable, or host/port/name/user/password; never values), local or remote (a local one
  reads its owner repo's `.env`, a remote one only the system env), `access` (`read_only`; `read_write` only for a
  local one, every write still asks), and `owner_repo`. For a remote database, recommend a read-only endpoint or a
  SELECT-only role.
- `system_env` and `contracts` go in only as angon-adopt proposed them and the user confirmed.

Write the facts into the draft and run init-step again until the mode is `complete`. Then one line: "Advanced
options (models, commit format, permissions, layout, ...): `angon_tooling/README.md`, section
'Project knobs'. Go through them? [no]". On yes, go through the ones they name; each goes into the draft.

## 4. Apply and render
1. When init-step read the draft (`config` is `notes/angon.config.draft.json`): `python3
   angon_tooling/scripts/angon.py apply-config notes/angon.config.draft.json`. It validates everything, rejects
   unknown keys, installs `.claude/angon.config.json` and removes the draft. On an error, fix the draft and run it
   again. Never write `.claude/angon.config.json` yourself.
2. `python3 angon_tooling/scripts/angon.py render`. Pre-existing files it refuses (an old `CLAUDE.md`): show the
   list; only with the user's yes run it again with `--adopt` (backups go to `notes/angon_backup/`). Seeded files
   (`*` lines) are created once and then belong to the project.
3. `env` enabled: `.claude/angon/bin/envrun --sync <repo>` for each repo with a `.env.example` (it refuses when git
   does not ignore `.env`: the user adds it to that repo's `.gitignore`). Names left empty are real secrets: say
   which `<repo>/.env` they go in. `.claude/angon/bin/envrun --system`: give an `export NAME=...` line for
   `~/.bashrc` per missing name.
4. `db` enabled: `.claude/angon/bin/dbmcp check <db>` per database; pass on what it says is missing.
5. `maps` enabled and a repo has code: `python3 .claude/angon/bin/code_index.py build`. Offer
   `/angon-update-project-map` (and `/angon-update-db-map all` with databases) for after the restart: they cost
   tokens, the user decides.

## 5. Report
- The enabled components (from render), the repos and the files written.
- **Restart Claude in project_dir** to load them.
- Generated files are never edited by hand (a guard blocks it): change the install answers with
  `./angon_tooling/install.sh --reconfigure`, other keys through the config draft, then `/angon-init`.
- Next: `/angon-plan-tasks <feature or materials>`; then "what is next?" and "ok, do it". Work mode
  `tickets`: paste a ticket or `/angon-new-task <ticket>` (numbers need your tracker MCP).
