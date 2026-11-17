# roadmap

## Purpose
A read-only view of the plan in `tasks/`: milestones with progress, one milestone's task tree, the backlog and the
ideas. The model and views are `angon/tasks/roadmap.py`, the text and Markdown renderers
`angon/tasks/roadmap_render.py`; `roadmap.py` (`modules/tasks/bin/roadmap.py`) is the command line and `make roadmap`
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

### Requirement: Milestone order
Milestones SHALL be listed in topological order of their `depends_on` among milestones, ties by id; a cycle SHALL
fall back to id order.
Refs: task #0064

#### Scenario: order differs from id order
- **GIVEN** milestone `0004` depends on `0005`, which depends on `0003`
- **WHEN** the milestones view is built
- **THEN** the order is `0003`, `0005`, `0004`

### Requirement: Progress and sections
A milestone's progress SHALL count its descendant work tasks that are not abandoned (no ideas, no planning
containers), and its tasks SHALL be grouped by status (done, in progress, blocked, planned, abandoned) with
sub-tasks marked `└` and a planned task's unfinished dependencies in the `after` column.
Refs: task #0064

#### Scenario: abandoned task
- **GIVEN** a milestone with one done, four open and one abandoned task
- **WHEN** its progress is computed
- **THEN** it is 1 of 5

### Requirement: Output formats
`--format box` (default) SHALL print box-drawing tables fitted to the terminal width clamped to 80..140 columns with
emoji counted as two columns; `--format md` SHALL print Markdown tables without wrapping and with `|` escaped.
Refs: task #0064

#### Scenario: narrow terminal
- **GIVEN** a terminal of 80 columns
- **WHEN** any view is printed as box text
- **THEN** no line is wider than 80 display columns and the rows of a table have equal width

### Requirement: Read-only, through the library
The view SHALL read tasks only through `angon.tasks` (`task.json` is the source, not `tasks_map.json`) and SHALL NOT
write anything.
Refs: ADR 0010 · task #0064

#### Scenario: from another directory
- **GIVEN** a rendered instance
- **WHEN** `.claude/angon/bin/roadmap.py` runs from any working directory without `--project-dir`
- **THEN** the project is found from the script's own path

### Requirement: make target
The ops module's seeded Makefile SHALL have a `roadmap` target taking `milestone=` and `format=`. An existing
Makefile is project-owned and is not changed by a render.
Refs: task #0064

#### Scenario: arguments passed through
- **GIVEN** the seeded Makefile
- **WHEN** `make -n roadmap milestone=M2 format=md` runs
- **THEN** it runs `roadmap.py --milestone M2 --format md`
