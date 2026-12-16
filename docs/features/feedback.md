# feedback

## Purpose
Feedback on the tooling itself, kept local. The skill `/angon-feedback` (component `core`, so it ships in every
install) writes the user's own entries and builds one export file the user reviews and shares by hand. The
automatic, agent-written entries are the separate component `feedback` (package `feedback`, in preset `recommended` only in the tester archive,
task #0178); with it off, the skill
still works and nothing is logged automatically. angon sends nothing: no module of `angon/` opens a network
connection of its own, and the export code starts no process. Logic: `angon/feedback.py`, CLI
`angon.py feedback add|export`. Decided by: project owner, 2026-11-29, task #0175; the guideline is ADR 0028.

### Requirement: A human entry is a line the stats parser reads
`angon.py feedback add --category <c>[|<c>] --severity <s> [--source human|agent] "<text>"` SHALL append one line
`- <date> [<c>|<c>] (<severity>, <source>) <text>` to `notes/angon_feedback.md` (categories `skill`, `hook`, `rule`,
`map`, `agent`, `other`; severities `blocker`, `annoying`, `minor`, `positive`; source defaults to `human`), and
refuse an unknown category or severity without writing. `tasks.py stats` counts it per category.
Refs: task #0175

#### Scenario: category split
- **GIVEN** no feedback file
- **WHEN** the user runs `feedback add --category "skill|hook" --severity annoying "asked twice"`
- **THEN** the file holds `- <today> [skill|hook] (annoying, human) asked twice` and `stats` counts one `skill` and
  one `hook` entry

### Requirement: Local export, never sent
`angon.py feedback export` SHALL write `notes/angon_feedback_export.md` and send nothing. Its sections follow
`FORM_HEADINGS` in `angon/feedback.py` (the single source of the beta issue form's headings): a warning header, then
"Feedback entries" (verbatim since the install date, flagged for review), "Your answers" (questions the tester fills
in), "Versions" (angon, a Claude Code placeholder, OS family, Python, angon package/preset names, repo count, angon
stack names), "Install and usage" (`installed_at`; first render, first task created and first task closed after it,
in minutes; patterns `since`; `sessions` as an upper bound), "Process numbers" (`stats --json` counts; unknown
categories folded into `other`; `by_severity` and `by_source` counts, `unknown` for an entry without
`(severity, source)`), "Patterns" (program-level keys with calls, sessions, `shown`, the first day as days
since `since`; decisions), "Local changes" (`CLAUDE.local.md` line count, upstream overrides with their upstream
paths, the count of own local components) and "Checklist". It SHALL NOT carry the config, repo names or paths,
task titles, slugs or ids, `angon_local` component names, `CLAUDE.local.md` content or session ids. It stays within
60,000 characters, keeping the newest entries and printing `truncated: N entries`. Entries dated before
`installed_at` are left out with a line `left out: N entries dated before the install` (only when N > 0).
Refs: task #0175 · task #0187

#### Scenario: privacy
- **GIVEN** a project whose config, tasks, `CLAUDE.local.md`, `angon_local/` and pattern state name a hostname, a
  repo path, a task title and a secret-looking value, and feedback entries that name them too
- **WHEN** the user runs `feedback export`
- **THEN** none of those strings appears outside the "Feedback entries" section

#### Scenario: cap
- **GIVEN** 2,000 feedback entries
- **WHEN** the user runs `feedback export`
- **THEN** the file has at most 60,000 characters, keeps the newest entry and says `truncated: N entries`

### Requirement: The beta issue form mirrors the export
`scripts/make_beta_repo.py <dir>` (a dev script, not shipped) SHALL write the beta repo's issue form
`.github/ISSUE_TEMPLATE/beta-feedback.yml` and `README.md` from `FORM_HEADINGS`, `QUESTIONS` and `PUBLIC_CHECK` in
`angon/feedback.py`: one field per export section in the same order, "Your answers" pre-filled with the questions and
required, and "Checklist" as the required checkbox "I reviewed the export; this repo is PUBLIC". The README and
`TESTER.md` give the send steps (browser form, `gh issue create --body-file` run by the tester, a pull request over
the issue limit). README and `TESTER.md` share one "Network" section. Decided by: project owner, 2026-11-29,
task #0181. The export form sets label `beta-export`; the script also writes `beta-issue.yml` ("Beta: problem", one
problem mid-beta, label `beta-issue`: category from `install` plus `CATEGORIES`, severity from `SEVERITIES`) and
`labels.json` (both labels and one per severity), task #0183.
Refs: task #0181, task #0183 · `tests/test_beta_repo.py`

#### Scenario: a new export section
- **GIVEN** a heading added to `FORM_HEADINGS`
- **WHEN** the owner runs `make_beta_repo.py` again
- **THEN** the form has a field with that label in the same position, and the export has the same `## ` heading

### Requirement: The network allowlist
A test (`tests/test_network_allowlist.py`, AST walk over `angon/`) SHALL fail on any import of a network library
(`socket` is allowed only in `angon/db/mcp.py`; `urllib.parse` everywhere), on any program started through
`subprocess` or `os.exec*` that is not in its per-module allowlist (`git`, `gh`, `claude`, the Python interpreter and
the user's own configured commands), on a `gh` call other than `gh pr` and the one `gh api user` call of `angon/prs.py` (the own
login for `"@me"` in `hud.pr_authors`), on a process started by the export code or any angon module it imports, and on a rendered file that names `gh issue`. The skill tells the agent never to send,
post or upload feedback; the send instructions belong to the tester guide, not to rendered files.
Refs: task #0175, #0329

#### Scenario: a new network path
- **GIVEN** a module that starts `curl` or imports `urllib.request`
- **WHEN** the test suite runs
- **THEN** the allowlist test fails and names the module
