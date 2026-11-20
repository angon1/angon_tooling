## No system temp
Writes to `/tmp`, `/var/tmp` and `$TMPDIR` (also a harness scratchpad) are blocked by a hook (tmp-guard): use
the task's `tmp/`. If it blocks something legitimate, tell the user; don't work around it.
