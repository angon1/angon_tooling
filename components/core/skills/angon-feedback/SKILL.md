---
name: angon-feedback
description: Record the user's own feedback on the angon tooling (category, severity) in notes/angon_feedback.md, or build the local export notes/angon_feedback_export.md they review and share by hand. Use when the user wants to give feedback on angon, report a problem with the tooling, or export / share their feedback.
argument-hint: "[export | <what happened>]"
---

# angon-feedback

Arguments: `$ARGUMENTS`

Both commands only write local files under `notes/`. Never send, post or upload feedback yourself, and do not
offer to: sharing is the user's own step.

**An entry** (the default): take from the user's words the text, one or more categories (`skill`, `hook`, `rule`,
`map`, `agent`, `other`) and a severity (`blocker`, `annoying`, `minor`, `positive`); ask only for what is unclear.
Keep the user's wording. Run
`python3 angon_tooling/scripts/angon.py feedback add --category <c>[|<c>] --severity <s> "<text>"` and show the
line it prints.

**Export** (`export`, "share my feedback"): run `python3 angon_tooling/scripts/angon.py feedback export`, then tell
the user, briefly:
- the file is `notes/angon_feedback_export.md`; nothing was sent;
- review and redact it before sharing, the "Feedback entries" section first (it can name paths, clients, code);
- fill in "Your answers" and tick the checklist; how to share it: "Send it" in `TESTER.md` (tester archive
  only), otherwise wherever the user reports angon issues.
