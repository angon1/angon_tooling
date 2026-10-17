## No system temp
Writes to `/tmp`, `/var/tmp` and `$TMPDIR` are **blocked by a hook** (tmp-guard). This includes any
scratchpad directory the harness suggests. Put scratch files in the current task's `tmp/`, helper scripts in
`scripts/` and output dumps in `logs/`. With no task, use `notes/scratch/`. For `mktemp`, pass
`-p tasks/<task>/tmp`. If the hook blocks something legitimate, tell the user; don't work around it.
