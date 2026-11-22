# roadmap

## Purpose
A read-only view of the plan in `tasks/`: milestones with progress, one milestone's task tree, the backlog and the
ideas. The model and views are `angon/tasks/roadmap.py`, the text and Markdown renderers
`angon/tasks/roadmap_render.py`; `roadmap.py` (`components/tasks/bin/roadmap.py`, logic: `angon/tasks/cli.py`) is the command line and `make roadmap`
the seeded Makefile target. Decided by: project owner, 2026-11-17, task #0064.

## Requirements

### Requirement: Views and selectors
The roadmap view SHALL show the milestones (default), one milestone chosen by task id or label (`0003`, `M2`, `2`,
`M2.5`), the backlog (`backlog`) or the ideas (`ideas`), and SHALL refuse an unknown, ambiguous or non-milestone
selector with `roadmap: error: <message>` and exit 1.
Refs: ADR 0010 · task #0064

#### Scenario: milestone by label
- **GIVEN** milestones `0003` titled `M2 Middle` and `0005` titled `M2.5 Between`
- **WHEN** `roadmap.py --milestone M2.5` runs
- **THEN** the view of `0005` is printed

#### Scenario: unknown milestone
- **GIVEN** no milestone labelled `M99`
- **WHEN** `roadmap.py --milestone M99` runs
- **THEN** stderr starts with `roadmap: error:` and the exit code is 1

### Requirement: Release and goal from roadmap.md
The milestones view SHALL have a `release` column and the milestone view a `Release` field, and the goal ("covers")
SHALL come from the `release` and `goal` columns of the milestone table in the `roadmap.md` of the milestone's parent
roadmap task (columns found by header name, case-insensitive; rows matched by the `id` column). Status SHALL stay
from `task.json`. When there is no `roadmap.md`, no such column or no row for the milestone, the release SHALL be `—`
and the goal the first sentence of the milestone's description.
Refs: task #0064

#### Scenario: table present
- **GIVEN** a `roadmap.md` row `| 0003 | M2 Middle | table goal two | 0002 | v0.2.0 | done |`
- **WHEN** the milestones view is built
- **THEN** milestone `0003` shows release `v0.2.0` and goal `table goal two`, and its status from `task.json`

#### Scenario: no table
- **GIVEN** no `roadmap.md` under the roadmap task
- **WHEN** the milestones view is built
- **THEN** release is `—` and the goal is the description's first sentence

### Requirement: Milestone order
Milestones SHALL be listed in topological order of their `depends_on` among milestones, ties by id; a cycle SHALL
fall back to id order. Milestones with status `idea` SHALL come last (by id), after all others.
Refs: task #0064

#### Scenario: order differs from id order
- **GIVEN** milestone `0004` depends on `0005`, which depends on `0003`
- **WHEN** the milestones view is built
- **THEN** the order is `0003`, `0005`, `0004`

#### Scenario: idea milestone
- **GIVEN** an `idea` milestone `0002` with no dependencies next to planned milestones with higher ids
- **WHEN** the milestones view is built
- **THEN** `0002` is listed after all of them

### Requirement: Progress and sections
A milestone's progress SHALL count its descendant work tasks that are not abandoned (no ideas, no planning
containers), and its tasks SHALL be grouped by status (done, in progress, blocked, planned, abandoned) with
sub-tasks marked `└` and a planned task's unfinished dependencies in the `after` column. The `after` column
SHALL say `ready` exactly for the tasks `next` lists as ready (both use `angon.tasks.graph.readiness`).
Refs: task #0064 · task #0076

#### Scenario: abandoned task
- **GIVEN** a milestone with one done, four open and one abandoned task
- **WHEN** its progress is computed
- **THEN** it is 1 of 5

#### Scenario: same ready set as next
- **GIVEN** a milestone with a ready task, a waiting task, a story with a planned child and a task with a dead
  dependency
- **WHEN** the roadmap's `after` column is computed and `tasks.py next` runs
- **THEN** the tasks marked `ready` are exactly the ready tasks of `next` (the story shows `—`, its child `ready`)

### Requirement: Output formats
`--format box` (default) SHALL print box-drawing tables fitted to the terminal width clamped to 80..140 columns with
emoji counted as two columns; `--format md` SHALL print Markdown tables without wrapping and with `|` escaped, and the hint line with its commands in backticks; `--format html` SHALL write the whole page that `build-map` writes to `tasks/ROADMAP.html` (all milestones, the backlog and the ideas; `--milestone` is ignored) and print `Roadmap generated in: tasks/ROADMAP.html`, the path relative to the project root.
Refs: task #0064, task #0065, task #0070

#### Scenario: narrow terminal
- **GIVEN** a terminal of 80 columns
- **WHEN** any view is printed as box text
- **THEN** no line is wider than 80 display columns and the rows of a table have equal width

### Requirement: HTML page from build-map
`tasks.py build-map` SHALL write `tasks/ROADMAP.html`: the milestones table, links to the sections, and every milestone,
the backlog and the ideas as `<details>` sections on one page, open for milestones in progress and closed for the
rest. The file SHALL be written when the config key `tasks.roadmap_html` is true (default); when it is false build-map
SHALL NOT write it and SHALL leave an existing file alone. The path is fixed.
Refs: task #0065

#### Scenario: written by build-map
- **GIVEN** a project with milestones and no config key `tasks.roadmap_html`
- **WHEN** `tasks.py build-map` runs
- **THEN** `tasks/ROADMAP.html` exists, the in-progress milestone's section is `open` and the others are not

#### Scenario: switched off by config
- **GIVEN** `"tasks": {"roadmap_html": false}` in the config
- **WHEN** `tasks.py build-map` runs
- **THEN** no `tasks/ROADMAP.html` is written, and an existing one keeps its content

### Requirement: Self-contained, auto-refreshing page
The page SHALL be a single file with inline style (light and dark) and script and no external reference, SHALL reload
itself every 30 seconds keeping the scroll position and the sections the reader opened or closed (`sessionStorage`, failures ignored; the sections are re-applied before the scroll is restored), and SHALL end with
`generated at YYYY-MM-DD HH:MM` in local time.
Refs: task #0065, #0073

#### Scenario: opened section survives the refresh
- **GIVEN** the reader opened a closed section (or closed an open one)
- **WHEN** the page reloads itself
- **THEN** the section has the state the reader left it in and the scroll position is restored

#### Scenario: no external references
- **GIVEN** any project
- **WHEN** the page is generated
- **THEN** it has `<meta http-equiv="refresh" content="30">`, the generated-at footer, and no `http://`, `https://`,
  `src=`, `<link` or `@import`

### Requirement: HTML escaping
Every title, description and cell text on the page SHALL be HTML-escaped.
Refs: task #0065

#### Scenario: markup in a title
- **GIVEN** a task titled `<b>Bold</b> & co`
- **WHEN** the page is generated
- **THEN** it contains `&lt;b&gt;Bold&lt;/b&gt; &amp; co` and no `<b>Bold</b>`

### Requirement: Read-only, through the library
The view SHALL read tasks only through `angon.tasks` (`task.json` is the source, not `tasks_map.json`) and `roadmap.py` SHALL NOT
write anything except `tasks/ROADMAP.html` with `--format html` (the page `build-map` also writes).
Refs: ADR 0010 · task #0064

#### Scenario: from another directory
- **GIVEN** a rendered instance
- **WHEN** `.claude/angon/bin/roadmap.py` runs from any working directory without `--project-dir`
- **THEN** the project is found from the script's own path

### Requirement: make target
The ops component's seeded Makefile SHALL have a `roadmap` target taking `milestone=` and `format=`. An existing
Makefile is project-owned and is not changed by a render.
Refs: task #0064

#### Scenario: arguments passed through
- **GIVEN** the seeded Makefile
- **WHEN** `make -n roadmap milestone=M2 format=md` runs
- **THEN** it runs `roadmap.py --milestone M2 --format md`
