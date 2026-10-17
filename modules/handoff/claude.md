## Context handoff
Long coordinator sessions degrade. A hook warns you when the context passes {{handoff_warn_at}} tokens
(every request re-reads the whole context, so big sessions burn usage fast).
- When it does, tell the user in one line and recommend **`/angon-handoff`**. It writes
  `tasks/NNNN_slug/handoff_<date>.md` and gives the user a prompt for a fresh session.
- Also offer a handoff yourself at milestone boundaries if the session has been long.
- Never let the session drift into auto-compaction without having offered a handoff first.
- When resuming a task, also read the newest `handoff_*.md` in its dir, if there is one (`/angon-next`
  does this for every in-progress task).
