# recipes

## Purpose
`recipes/` holds beta recipes: how to build a project skill for a repeated pattern in a repo. A recipe is a
README (the steps) plus a skeleton of files for `angon_local/`. Own-skill mechanics: `docs/how-to/own-skill.md`.

## Requirements

### Requirement: A recipe builds a project skill that survives re-render
Each `recipes/<name>/` SHALL have a `README.md` with frontmatter `name`, `description` and `signal` and a `files/`
skeleton for `angon_local/components/<component>/`, with `<placeholders>` in names and contents.
Refs: task #0163 · ADR 0010

#### Scenario: a recipe filled with sample values
- **GIVEN** the shop fixture and recipe `command-skill` filled with sample values
- **WHEN** its files are copied into `angon_local/`, the component is added to `components` and render runs
- **THEN** `.claude/skills/<name>/SKILL.md` exists and CLAUDE.md lists `/<name>` in the skills table

#### Scenario: a second render
- **GIVEN** that rendered fixture
- **WHEN** render runs again
- **THEN** nothing is written or removed and the skill is unchanged

#### Scenario: a malformed recipe
- **GIVEN** a recipe dir without frontmatter or `files/`
- **WHEN** the recipe test runs
- **THEN** it fails naming the recipe
