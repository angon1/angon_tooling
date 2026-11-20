## Session HUD
The status line shows the in-progress task(s) with the next unchecked step of the memo's Plan, the model, the context
use, the branch of the task's repos (open PRs of those repos follow as `#N - url - title - status`, from a cache refreshed in the background; `≠ <branch>` marks a repo on another branch than the task's). Keep the memo's
`## Plan` checklist current: it feeds the "next:" step. `hud.max_tasks` in the config sets how many tasks it lists.
The model line also shows the 5h / weekly usage (`5h 72% ↻14:30 · 7d 31%`) when Claude Code sends it. When a message
`[angon usage]` appears (the 5h window is at `hud.usage_warn_at`, default 90 %, or `hud.usage_warn_at_high_context`, default 85 %,
when the context is above 200k tokens; or the weekly window is at `hud.usage_warn_at_weekly`, default 90 %): start no new subagents, save the task memo now, tell the user in one line and offer
`/angon-handoff`. Do not run it without their ok.
