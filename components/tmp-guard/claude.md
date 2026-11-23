## No system temp
A hook (tmp-guard) blocks writes to the system temp dirs (`/tmp`, `$TMPDIR`): use the task's `tmp/`. If it blocks
something legitimate, tell the user; don't work around it.
