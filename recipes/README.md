---
name: recipes
description: How a recipe is written; each recipes/<name>/ shows how to build one kind of project skill for a repo
signal: -
---
# Recipes (beta)

A recipe tells you (or the coordinator) how to build a **project skill** for a repeated pattern in a repo: what
to ask, which files to create under `angon_local/`, how to enable and check them. Own-skill mechanics:
`docs/how-to/own-skill.md`.

| recipe | signal |
|---|---|
| [command-skill](command-skill/README.md) | the same repo command or workflow is run again and again |
| [mcp-skill](mcp-skill/README.md) | the same MCP server workflow is repeated |

## Format of `recipes/<name>/`
- `README.md` with frontmatter `name`, `description` and `signal` (the repeated pattern the recipe answers),
  then the steps.
- `files/`: a skeleton laid out as `angon_local/components/<component>/...`, copied to the project dir as it is.
  `<placeholders>` in file names and contents are filled in before (the steps list them).
- The test `tests/test_recipes.py` fills every recipe with sample values, renders it on the shop fixture and fails
  naming a recipe that lacks the frontmatter or `files/`. Add new placeholders to its sample values.

## A skill for one repo
Name the component and the skill after the repo (`<repo>-<verb>`), and state the repo in the skill (`git -C <repo>`,
the repo's path, its test command). Several skills of one repo can share one component.
