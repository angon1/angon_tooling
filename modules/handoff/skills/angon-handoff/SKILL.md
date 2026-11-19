---
name: angon-handoff
description: Write a handoff so a fresh coordinator session can continue the current work without losing anything — a handoff_<date>.md in the task dir plus a ready-to-paste prompt. Use when context is getting heavy, when the user asks for a handoff / new session / fresh start, or before a large new milestone.
argument-hint: "[task id — defaults to the current task]"
---

# angon-handoff

Prepare a clean switch to a new coordinator session. Arguments: `$ARGUMENTS`

## 1. Pick the task
- Use the task given in `$ARGUMENTS`, else the task this session has been working on.
- If there is none, or it is ambiguous, check `tasks/tasks_map.json` for `in_progress` tasks and ask.
- Several sibling tasks of one milestone, or planning a milestone that has no tasks yet: the handoff goes in
  the milestone's dir (`/angon-next` reads handoffs there too).
- Work that has no task goes to `notes/handoff_<YYYY-MM-DD_HHMM>.md`.

## 2. Bring the task files up to date first
- Update `memo.md` (progress log, tests) and `decisions.md` with anything decided in this session that is not
  written down yet.
- Run `python3 .claude/angon/bin/tasks.py update <id> --touch ...` for paths touched in this session.

The handoff must point to these files, not duplicate them.

## 3. Write `tasks/NNNN_slug/handoff_<YYYY-MM-DD_HHMM>.md`
```markdown
# Handoff — <task id> <title> — <date time>

## Goal
<1–3 sentences: what we are ultimately doing>

## Where we are
<current milestone/step; what is done; what is in progress, with its exact state>

<output of `python3 .claude/angon/bin/tasks.py pr-state <id>`, pasted as is in a code block>

## Settled — do not re-ask
<bullets of decisions made with the user — each with the user's words quoted, linking to decisions.md ids where they exist>

## Open questions
<questions awaiting the user, with the recommended answer if one exists>

## Next steps
1. <concrete, actionable, in order>

## Read first (in this order)
- <path> — <why>

## Gotchas
<anything surprising learned in this session that is not captured elsewhere: failed approaches, environment quirks>
```
Branch, PR and CI state come only from that `pr-state` output, never from memory: run it while writing the handoff
(it exits 0 and says so when gh is missing or offline). Keep it tight: facts, paths and decisions, no narration. A reader with zero context must be able to continue.

## 4. Cleanup
Run `python3 .claude/angon/bin/tasks.py cleanup`. If it lists anything, show the list once; for a `logs/` over 5 MB
ask: delete, or keep for good (`logs/KEEP` with the reason). Logs the memo cites are copied into the task's own
`logs/` first. After the user's ok delete with `tasks.py cleanup --delete <paths>` (not the top-level directories listed as "decide by hand": it refuses the whole call); if it refuses a path,
analyse what it is and suggest to the user what to do. Never delete anything inside a repo, env files or data volumes. Record the removals in the memo.

## 5. Give the user the switch instructions
Print a short message in the user's language:
- one line saying the handoff is ready, with its path;
- how to continue: start a new session in project_dir (`claude`) and ask **"what is next?"**. `/angon-next`
  finds this handoff by itself (the newest `handoff_*.md` of the in-progress task), so no prompt is needed;
- for a precise restart, a ready-to-paste prompt as well, in a code block:
  ```
  Continue task <id> (<title>). Read <handoff path> first, then the files listed under "Read first".
  Do not re-ask settled decisions. Start with: <next step 1>.
  ```
- a reminder to close this session.
