# 0011 — The component.json schema

- **Status:** proposed
- **Date:** 2026-11-17
- **Decided by:** project owner, 2026-11-17, task #0061 (plan accepted; ADR awaits review)

## Context
ADR 0010 fixes the target tree (`components/<name>/component.json`) and leaves the schema open. Today `module.json`
has `description`, `requires`, `skills` and `renamed`. Everything else is implicit:
- file ownership comes from the directory a file sits in (`LAYOUT` in `scripts/angon.py`), and a double owner is
  found only at render time (`two modules produce the same file`);
- seed versus managed is the directory (`seed/` versus the rest), and `root/` and `templates/` are two more dirs;
- "uses X when it is enabled" lives in code as `if "x" in enabled`, undeclared.

M5 moves modules to components and needs a declared, checkable form first.

## Options
1. **Keep the module.json shape.** Ownership stays by directory, conflicts stay render-time. Nothing new to learn,
   nothing checkable before render.
2. **component.json with every file listed.** Fully explicit, but repeats what `skills/`, `agents/`, `bin/` already say
   and drifts when a file is added.
3. **component.json: dependencies declared, code dirs by convention, templates explicit.** Declares what the tree
   cannot say (dependencies, seed or managed, destination) and nothing else.
4. **A JSON Schema file plus a third-party validator.** Breaks "stdlib only".

## Decision
Option 3.

```json
{
  "description": "...",
  "requires": ["env"],
  "optional_uses": ["permissions"],
  "skills": {"angon-next": "when to use it"},
  "renamed": {"old.sh": "new.sh"},
  "templates": {"adr.md": {"dest": "docs/adr.md", "kind": "seed"}}
}
```
- `description` and `requires` are required. `skills`, `renamed` keep their meaning from module.json.
- `requires`: hard dependencies; they are enabled with the component and load before it; no cycles.
- `optional_uses`: components this one adapts to when they are enabled. Declaration only: no pull-in, no order, cycles
  are allowed. Names must exist, must not be the component itself or also in `requires`.
- `templates`: `<src under templates/>` -> `{dest, kind}`. `dest` is relative to project_dir, never absolute, no `..`,
  may contain `__repo__` (once per repo). `kind` is `managed` (owned by angon, overwritten) or `seed` (written once,
  then the project's).
- Owned by convention, not listed: `skills/`, `agents/`, `rules/`, `bin/`, `hooks/` (destinations as in ADR 0010).
  `claude.md` and `settings.json` are contributions that merge, not owned files.
- Unknown keys are an error. A destination may have one owner.
- Validator: `angon/components.py`, library only (no CLI). Render does not call it until M5 step 3; `module.json` files
  stay valid and unconverted until then.

## Consequences
- Unknown names, `requires` cycles and double owners are found before render, by a pure function that tests can feed.
- The `if "x" in enabled` checks can later read `optional_uses` instead of hard-coding names.
- A stray file in a code dir is owned without being listed; only `templates` need an entry.
- Adding a field later needs a new ADR or an amendment, since an unknown key is rejected.
- Until M5 the validator has no caller in render; a test maps today's 15 `module.json` files to check the schema fits.
