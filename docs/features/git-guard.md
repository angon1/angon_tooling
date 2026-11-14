# git-guard

## Purpose
A PreToolUse hook on Bash that stops an agent from breaking the project's git rules by accident. It is an
accident guard, not a security boundary.

## Requirements

### Requirement: Attribution check follows the config
The guard SHALL block a commit whose message carries a Claude/Anthropic `Co-Authored-By` trailer only while
`git_guard.hide_attribution` is true or unset.
Refs: task #0018

#### Scenario: attribution hidden (default)
- **GIVEN** a project whose config has no `git_guard.hide_attribution` key, or has it set to true
- **WHEN** the agent runs `git commit` with a Claude `Co-Authored-By` trailer in `-m` or in the `-F` file
- **THEN** the guard blocks the command and names the trailer as the reason

#### Scenario: attribution allowed
- **GIVEN** a project whose config sets `git_guard.hide_attribution` to false
- **WHEN** the agent runs `git commit` with a Claude `Co-Authored-By` trailer in `-m` or in the `-F` file
- **THEN** the guard lets the command through
