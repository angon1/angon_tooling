# How to add your own skill (beta)

An own skill is a skill that belongs to your project, not to angon_tooling: a repeated command or workflow wrapped
into a `/name` the coordinator routes to. It lives in a **whole local component** under `angon_local/`, so render
generates it, lists it in the CLAUDE.md skills table and removes it when you drop the component.
Ready-made starting points: `recipes/` in angon_tooling.

## Steps
1. Create `angon_local/components/<name>/` (same layout as `components/` in angon_tooling):
   ```
   angon_local/components/<name>/component.json
   angon_local/components/<name>/skills/<skill>/SKILL.md
   ```
2. `component.json`: a `description`, `requires` (components it needs, `[]` if none) and a `skills` map. The map
   value is the "use it when" text of the routing row in CLAUDE.md:
   ```json
   {"description": "Release flow of the team", "requires": [],
    "skills": {"team-release": "cut a release: bump, tag, changelog"}}
   ```
3. `SKILL.md` starts with frontmatter `name` (equal to the skill dir and the `skills` key) and `description`.
4. Add `<name>` to `components` in the config (draft, then apply, then render):
   ```
   cp .claude/angon.config.json notes/angon.config.draft.json      # add "<name>" to "components"
   python3 angon_tooling/scripts/angon.py apply-config notes/angon.config.draft.json
   python3 angon_tooling/scripts/angon.py render
   ```
5. Check: `.claude/skills/<skill>/SKILL.md` exists and CLAUDE.md has the row `/<skill>`. A second render writes
   nothing.

## Rules
- **Name without the `angon-` prefix** (`team-release`, not `angon-team-release`): that prefix is the upstream
  namespace, and two components producing the same file make render stop (`two components produce the same file`).
- **A whole component, not a lone `SKILL.md`** dropped into an upstream component's `skills/` dir: it would be
  rendered, but with no `skills` entry there is no routing row, so nothing sends the coordinator to it.
- **Never edit `.claude/`**: it is generated and the next render overwrites it. Change the source in `angon_local/`
  and render.
- `angon_local/` is project-owned and shared by `/angon-get-setup-script`.

## Removing it
Delete `angon_local/components/<name>/`, remove `<name>` from `components` (draft, apply-config), render. The skill
file and its routing row are removed by that render.
