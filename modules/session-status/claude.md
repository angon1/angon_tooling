## Session status
At session start (and after /clear or compaction) a hook injects a short `[angon status]` block:
- tasks in progress;
- each repo's branch and whether it is clean;
- stale database maps;
- whether the tooling instance is older than angon_tooling.

Use it to orient yourself. Mention anything that needs the user's attention (a dirty repo, a branch that
doesn't match its task, a stale instance) in your first reply.
