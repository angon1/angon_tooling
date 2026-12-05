# guards

## Purpose
The PreToolUse guard hooks (`tooling_guard.py` in core, `env_guard.py`, `git_guard.py`, `worktree_guard.py`,
`owner_guard.py` in tasks (with `team` only), `tmp_guard.py`) block an
agent's tool call by exiting 2. Claude Code treats any other non-zero exit as non-blocking, so a guard that crashes
would let the call through; this capability makes every guard fail closed. The rules of each guard live in its own
file ([env-guard.md](env-guard.md), [git-guard.md](git-guard.md)); tmp-guard and tooling-guard are below.

## Requirements

### Requirement: A crashing guard blocks
Every PreToolUse guard SHALL exit 2 on an uncaught exception, with a message on stderr that names the guard, the
exception, and says the user can run the command themselves with `!`. Other hooks (session status, statusline,
context monitor, usage guard, report capture) stay fail-open.
Refs: task #0110

#### Scenario: guard crashes on its input
- **GIVEN** a rendered project with the tooling, env, git and tmp guards
- **WHEN** a guard gets input it crashes on (e.g. a JSON value that is not an event object)
- **THEN** it exits 2 and prints `<guard>: crashed (<ExcType>: <message>) — blocked to be safe`, plus the hint to
  run the command yourself with `! <command>` if it is fine

### Requirement: Edit/Write and Bash writes into another owner's task dir blocked
With the `tasks` component and the `team` key (ADR 0031), render SHALL register the PreToolUse hook `owner_guard.py`
(matcher `Bash|Edit|Write|MultiEdit|NotebookEdit`); without `team` it is not registered. The hook SHALL block (exit 2) an
edit whose path lies in a task dir whose task.json `owner` is another developer (not the `git config user.email` of the
team clone; with `team.backend` `drive` the global `user.email`): the path resolves against the event cwd, `..` is normalised and symlinks are followed, so `tasks/<dir>/`
and `team/tasks/<dir>/` match alike; the whole dir counts, `tmp/` too. The message SHALL name the owner and
`tasks.py claim <id> --take-over --reason "..."`. The developer's own task dirs, unowned task dirs and paths outside a
task dir pass. A Bash command SHALL be blocked with the same message when its text names such a dir (the dir name or
`tasks/<id>_`, relative or absolute) and carries a write marker: a `>`/`>>` redirect into the dir, `write_text`,
`write_bytes`, `open(..., 'w'|'a')`, `sed -i`, or `tee`, `cp`, `mv`, `rm`, `touch`, `mkdir` as a command. A read-only
command naming the dir (`cat`, `ls`, `grep`, a redirect out of it) and `tasks.py` (its own owner check) pass. The
match is on the text, not a shell parser. Documented limits (ADR 0004): Bash writes the text does not show (a path
built in a variable, a write after `cd` into the dir) pass (publish keeps them out of the remote: tasks.md "sync
loses no data"; on a drive nothing publishes, so the guard and the `tasks.py` owner check are the only protection
and such a write reaches the other machines through the sync client); a marker command that only reads the dir
(`cp` out of it) is blocked too; an `owner` field changed by hand. Variant table: `OWNER_GUARD_ROWS` (OWN01-OWN33)
in `tests/guard_variants.py`.
Refs: ADR 0031 · tasks #0262, #0273, #0284 · `tests/test_owner_guard.py`, `tests/test_team_drive.py`

#### Scenario: a heredoc python write into a taken-over task's memo
- **WHEN** developer B took task 0001 over and A's agent runs
  `python3 - <<'EOF' ... Path('tasks/0001_x/memo.md').write_text(...) ... EOF`
- **THEN** owner-guard blocks it (exit 2) naming B and `tasks.py claim 0001 --take-over`, and
  `cat tasks/0001_x/memo.md` still passes

#### Scenario: edit in another owner's task dir
- **GIVEN** a team project on machine B and task 0001 owned by `a@x`
- **WHEN** an agent on B edits `tasks/0001_x/memo.md`, relative or absolute, or through `team/tasks/0001_x/`
- **THEN** the edit is blocked and the message names owner `a` and `--take-over`; an edit of B's own task or of an
  unowned task passes

#### Scenario: the guard on a drive
- **GIVEN** machines A and B on one drive folder (`team.backend` `drive`) and task 0001 owned by `a@x`, synced
- **WHEN** an agent edits `tasks/0001_x/memo.md` on B, then on A
- **THEN** the hook is registered on both, B's edit is blocked naming owner `a`, A's edit passes

### Requirement: tmp-guard matches a system temp path only where a command can use it
tmp-guard SHALL block a Bash command only when a system temp root (`/tmp`, `/var/tmp`, the `TMPDIR` value) starts
a word of a command that can name a host path (or follows `=`, a quote, `(`, `<`, `>`, `:` in it), or when
`mktemp` is a command word without `-p`, `--tmpdir` or a template with a directory. Write tools are blocked on any
path under a temp root. A leading shell keyword (`if`, `while`, `until`, `do`, `!`, ...) is skipped: the program
after it decides.
Refs: task #0144, #0195

#### Scenario: relative task tmp dirs and patterns pass
- **GIVEN** `du -sh tasks/0016_*/tmp`, `ls tasks/0128_*/tmp` or `rsync -a --exclude='/*/tmp/' a/ b/`
- **WHEN** tmp-guard checks it
- **THEN** it passes; `echo hi > /tmp/a`, `cd /var/tmp`, `sort -o /tmp/x a`, `x=/tmp/a` and `mktemp -d` are
  blocked

#### Scenario: mktemp inside text is not a command
- **GIVEN** `python3 -c "tmp_path_factory.mktemp('a')"` or a heredoc body containing it
- **WHEN** tmp-guard checks it
- **THEN** it passes; `x=$(mktemp -d)` is blocked

#### Scenario: a shell keyword does not hide the program
- **GIVEN** `until grep -q done /tmp/claude-<uid>/.../b1.output; do sleep 5; done` or `if ! cat /tmp/claude-<uid>/x; then ...`
- **WHEN** tmp-guard checks it
- **THEN** it passes (the keyword is skipped, the read-only program decides); `if true; then echo x > /tmp/y; fi`,
  `while true; do cp a /tmp/b; done` and `! touch /tmp/x` are blocked

#### Known limits (documented, not checked)
- Heredoc bodies are never checked, including code fed to an interpreter (`python3 - <<EOF`): prose and JSON in
  them often name temp paths.
- A command shlex cannot split falls back to a text scan for temp roots; a bare `mktemp` in it is not caught.
- Reading a file in system temp (e.g. a harness bundled-skill dir) goes through the Read tool, which is never
  blocked; Bash reads are allowed only under the harness's own `/tmp/claude-<uid>/`. The block message says so.
- Leftovers of `claude plugin eval --keep-temp` are for the owner to remove, or to allowlist in `tmp_guard.allow`.

### Requirement: tooling-guard blocks only writes into the instance
tooling-guard SHALL block edits and Bash writes into project_dir's own `angon_tooling/` and git commands there that
change history or local files (`commit`, `push`, `reset`, `pull`, `merge`, `stash`, a new `tag`/`branch`, ...), and
SHALL allow read-only git, `fetch`, `checkout` and `switch`, so the instance can be pinned to a release tag.
Refs: task #0144

#### Scenario: instance bump to a release tag
- **GIVEN** `git -C angon_tooling fetch --tags` then `git -C angon_tooling checkout v0.7.0`
- **WHEN** tooling-guard checks them
- **THEN** both pass; `git -C angon_tooling reset --hard v0.7.0` and `git -C angon_tooling pull` are blocked

#### Scenario: scratch copy under a task's tmp/
- **GIVEN** `cd tasks/0100_x/tmp/p && rm angon_tooling`, or `rm tasks/0100_x/tmp/p/angon_tooling` where that is a
  symlink to the instance
- **WHEN** tooling-guard checks it
- **THEN** it passes (paths resolve against the `cd`, a last-component symlink is not followed); an Edit through
  the symlink (`.../p/angon_tooling/README.md`) is blocked
