## Session status
At session start (and after /clear or compaction) a hook injects a short `[angon status]` block:
- tasks in progress;
- each repo's branch and whether it is clean;
- stale database maps;
- the `## Standing orders` of an in-progress milestone memo (the owner's standing go-aheads, e.g. "push + PR after
  every task"; they never widen a repo's git level);
- another coordinator session active in this project_dir within 10 minutes (seen by the HUD or its session start);
- whether the tooling instance is older than angon_tooling.

Use it to orient yourself. Mention anything that needs the user's attention (a dirty repo, a branch that
doesn't match its task, a stale instance) in your first reply.
