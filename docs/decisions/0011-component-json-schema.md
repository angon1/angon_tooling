# 0011 — The component.json schema

- **Status:** accepted, implemented by #0128/#0130, amended by ADR 0022 (key `state`; `optional_uses` replaced by
  template sections); the body describes the state before the implementation
- **Date:** 2026-11-17
- **Decided by:** project owner, 2026-11-17, task #0061 (reviewed before acceptance)

## Context
ADR 0010 fixes the target tree (`components/<name>/component.json`) and leaves the schema open. Today `module.json`
has `description`, `requires`, `skills` and `renamed`. Everything else is implicit:
- file ownership comes from the directory a file sits in (`LAYOUT` in `scripts/angon.py`), and a double owner is
  found only at render time (`put()`: `two modules produce the same file`);
- seed versus managed is the directory (`seed/` versus the rest), and `root/` and `templates/` are two more dirs.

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
  "description": "Project docs convention: ...",
  "requires": ["tasks"],
  "skills": {"angon-next": "when to use it"},
  "renamed": {"old.sh": "new.sh"},
  "templates": {
    "docs/adr.md":        {"dest": ".claude/angon/templates/docs/adr.md", "kind": "managed"},
    "docs/repos/__repo__.md": {"dest": "docs/repos/__repo__.md", "kind": "seed"}
  }
}
```
- `description` and `requires` are required. `skills` and `renamed` keep their meaning from module.json and must be maps
  of strings. Unknown keys are an error.
- `requires`: hard dependencies; they are enabled with the component and load before it; no cycles.
- `optional_uses` is deferred to the M5 task that gets a reader (no consumer today: most `if "x" in enabled` checks gate
  central Python code, not a component). `dirs` is not in the schema either (unused; render code is M5 step 3).
- `templates`: `<src under templates/>` -> `{dest, kind}`. `dest` is relative to project_dir, normalized as a posix
  path (`./a` is `a`), never empty or absolute, no `..`, may contain `__repo__` (once per repo). Every file under
  `templates/` must be declared, and a dest may be declared once.
- `kind` sets how render treats the file: `managed` is angon-owned (manifest-tracked, overwritten); `seed` is written
  once, then the project's. A seed `.md` is rendered with `render_text`, any other file is a byte copy; the exec
  bit comes from the source file.
- Owned by convention, not listed: `skills/`, `agents/`, `rules/`, `bin/`, `hooks/` (destinations as in ADR 0010).
  `claude.md` and `settings.json` are contributions that merge, not owned files.
- `githooks/` stays a convention dir read by library code, not a template. This is a deliberate deviation from the
  ADR 0010 step 3 row: git hooks install into `<repo>/.git/hooks/` of task-branch repos (with `@BASE_REF@` filled and
  `.angon-orig` chaining), so they are not a project_dir file with an owner.
- `angon_local/`: a local `component.json` replaces the upstream one whole. Validation runs on the merged tree and is
  wired into render in M5 step 3.
- Validator: `angon/components.py`, library only (no CLI). It checks all components found, not only the enabled
  ones. Render does not call it until M5 step 3; `module.json` files stay valid and unconverted until then.

## Consequences
- Unknown names, `requires` cycles, undeclared templates and static double owners are found before render, by a pure
  function that tests can feed. `put()` stays for what a static check cannot see: expanded `__repo__` paths and
  code-generated outputs (`CLAUDE.md`, `.claude/settings.json`, `lib/`, `docs/db/README.md`).
- A stray file in a code dir is owned without being listed; only `templates` need entries. The conversion in M5 writes
  about 17 template entries (a test rehearses it on today's 15 `module.json` files).
- Adding a field later (`optional_uses`, `dirs`) needs an amendment or a new ADR, since an unknown key is rejected.
- Until M5 the validator has no caller in render.
