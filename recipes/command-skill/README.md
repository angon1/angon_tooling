---
name: command-skill
description: Wrap a repeated repo command or workflow into a project skill the coordinator routes to
signal: the same command or short command sequence of a repo is run again and again (tests of one package, a release, a data refresh)
---
# command-skill

## Steps
1. Decide the placeholders:
   - `<component>`: the local component (`<repo>-skills`, or `team`)
   - `<skill-name>`: the skill, without the `angon-` prefix (`<repo>-release`)
   - `<routing-row>`: "use it when" text of the CLAUDE.md row
   - `<description>`: one line of `SKILL.md` frontmatter, what it does and when to use it
   - `<repo>`: the repo path from project_dir
   - `<command>`: the command, run from `<repo>`
2. Fill the placeholders in `files/` (names and contents) and copy it to the project dir.
3. Edit `SKILL.md`: add the checks and the report the workflow needs; keep it short.
4. Add `<component>` to `components` (draft, apply-config), render. Check
   `.claude/skills/<skill-name>/SKILL.md` and the `/<skill-name>` row in CLAUDE.md.

## Alternatives
A command with no judgment in it may need no skill: a Makefile target (`/angon-ops-setup`) or, for a command
the agent keeps being asked about, a `permissions.allow` rule in the config. Use a skill when the steps, the
checks or the report vary.
