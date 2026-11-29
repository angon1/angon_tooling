# 0028 — The tooling collects and sends no data; network calls only where the user asked for one

- **Status:** accepted
- **Date:** 2026-11-29
- **Decided by:** project owner, 2026-11-29, task #0183 (M7 review, task #0009)
- **Relates to:** ADR 0027 (release archives), task #0175 (feedback export, network allowlist)

## Context
angon runs inside the user's projects, next to their code, clients and credentials. The beta asks testers for
feedback, and later work will be tempted by an update check, usage telemetry or a plugin marketplace. This is a
design guideline, not a public promise: breaking it should be a deliberate decision, not a side effect.

## Decision
The tooling itself does not collect or send data anywhere. Two exceptions: (a) commands whose purpose is the
network and that the user configured or ran knowingly: `git push`/`fetch`, `gh pr` and `gh release` calls, the
setup script's download, the db port check, the ops health probe (the README "Network" table); (b) what Claude
Code sends on its own, independent of the tooling, which is outside our control.

## Consequences
- The feedback export stays a local file that the user reviews and sends themselves; angon never posts it.
- A new network call needs a row in the README "Network" table and an entry in `tests/test_network_allowlist.py`.
- No telemetry, no update check that phones home; usage numbers come only from local inputs.
