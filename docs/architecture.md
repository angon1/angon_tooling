# angon_tooling architecture

## Purpose
A layer over a project's repositories for Claude Code: a coordinator, one specialist agent per repo, tasks,
maps and guards. It is rendered into a project directory from a config and never writes into the repos.

## Structure
- `install.sh` — puts the tooling next to a project and prepares the first run.
- `scripts/angon.py` — the CLI: config validation and migration (`apply-config`), `discover`, and `render`,
  which generates `CLAUDE.md` and `.claude/` of a project from the enabled modules and records what it wrote
  in a manifest.
- `modules/<module>/` — one directory per module: its `CLAUDE.md` fragment, skills, agents, rules, hooks,
  helper scripts and files to copy.
- `profiles/` — per-stack knowledge given to repo specialists.
- `tests/` — pytest suite; it renders throwaway projects and runs hooks and scripts against them.

## Data flow
`.claude/angon.config.json` of a project → `render` → generated instance files in that project. At run time
Claude Code calls the instance's hooks (guards, session status, context monitor) and skills, and the skills
call the instance's scripts (`tasks.py` and others). Project-specific changes live in `angon_local/` and
replace upstream files at render.

## Key decisions
- [0001 Three layers of base branch protection](decisions/0001-three-layers-of-base-branch-protection.md)
