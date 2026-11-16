# claude-code-compat

## Purpose
The hooks depend on Claude Code behavior (transcript format, version). When that drifts, the tooling says so
instead of failing silently.

## Requirements

### Requirement: Claude Code version warning
The session status SHALL add one line to the `[angon status]` block when the installed Claude Code (read from
`claude --version`) is outside the tested major.minor range (`TESTED_CLAUDE_CODE` in `session_status.py`), and
SHALL add nothing when the version is inside the range or cannot be read.
Refs: task #0038

#### Scenario: version outside the range
- **GIVEN** the tested range is 2.1–2.1 and `claude --version` prints `2.2.0 (Claude Code)`
- **WHEN** the session starts
- **THEN** the status contains exactly one line `Claude Code 2.2.0 is outside the tested range 2.1–2.1: hooks may misbehave; mention it to the user.`

#### Scenario: version inside the range or unreadable
- **GIVEN** `claude --version` prints `2.1.400 (Claude Code)`, or no `claude` is on PATH
- **WHEN** the session starts
- **THEN** the status has no Claude Code version line

### Requirement: Context monitor says when it is blind
The context monitor SHALL print once per session that it is blind when the transcript is at least 1 MB and no
token usage can be read from it, and SHALL stay silent for a small transcript without usage.
Refs: task #0038

#### Scenario: large transcript without usage
- **GIVEN** a transcript of 1 MB or more whose assistant entries carry no usage
- **WHEN** the user submits a prompt, twice
- **THEN** the first call prints `Context monitor is blind` and the second prints nothing

#### Scenario: small transcript without usage
- **GIVEN** a transcript under 1 MB without usage
- **WHEN** the user submits a prompt
- **THEN** nothing is printed
