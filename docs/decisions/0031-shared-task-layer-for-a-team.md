# 0031 — Shared task layer for a team: a trunk-based git team repo behind a sync adapter

- **Status:** accepted
- **Date:** 2026-12-01
- **Decided by:** project owner, 2026-12-01, task #0256
- **Relates to:** ADR 0024 (task ids), ADR 0028 (network calls), ADR 0029 (worktrees), ADR 0022 (a disabled
  component leaves nothing), ADR 0004 (L1 limits)

## Context
`tasks/` and `notes/` are private and unversioned on one machine (or gitignored in the `layout.home` hub). Several
developers, each with their own coordinator, must see and share them. Facts in the code today: no `owner` field;
local ids are `max + 1` with an atomic `mkdir tasks/.ids/NNNN`, atomic on one disk only; `next` holds a ready task
while any `in_progress` task uses its repo or git root; task.json `worktree` records a slot path of one machine.
Requirements set by the owner for this decision (task #0255): share `tasks/` fully and `notes/` without
`notes/scratch/` and `angon_feedback.md`, derived files regenerated locally; every task claim forces a sync and fails
loudly when the sync is not possible; only a task's owner writes its task dir; two developers may work on one code
repo, so `next` does not hold for another developer's task but shows it and warns on overlap; on sync-client drives a
best-effort lock with conflict-copy detection, on S3 a hard lock. The tool is stdlib Python with git as its only
external program.

## Options
1. **Separate team git repo, trunk-based** — claim = a commit setting `owner`, published by push; a rejected push is
   a lost race (compare-and-swap). Synchronous, fails visibly offline, full history, no new dependency (git is
   required already), deterministic tests with a bare repo and two clones. Cost: one more private repo per project
   on the host the team already uses (GitHub, GitLab, Azure DevOps).
2. **Sync-client drive (OneDrive/SharePoint, Google Drive, Dropbox, SMB) with a lockfile per task** — no
   dependency, native in Microsoft environments. But the tool cannot force or observe the client's sync, so the
   claim is not atomic across machines (both "win" until the copies meet) and the forced-sync requirement cannot be
   met, only approximated by write, settle, re-read and a conflict-copy scan. No history.
3. **S3 with conditional writes** (`If-None-Match: *` for the lock, `If-Match: <etag>` for updates) — a hard lock and
   synchronous sync, but SigV4 signing and credentials by hand in stdlib, AWS setup on every machine, a new network
   call, history only with bucket versioning, a fake HTTP server for tests.

## Decision
Option 1 first, behind one sync adapter interface (`pull`, `publish` with compare-and-swap semantics, `claim`;
vision §4.4) so options 2 and 3 can be added as backends later without changing skills. It is the only
zero-dependency option that meets "forced sync on claim, failing loudly", and every angon project already has git
hosting.

1. **Config and layout.** `team: {backend: "git", remote, path: "team"}` (opt-in, off by default; an
   `options.json` entry). The render clones or inits the team repo at `<project_dir>/team/` and makes `tasks/` and
   `notes/` symlinks into it (the `layout.home` symlink path); `team` together with `layout.dirs` holding `tasks` or
   `notes` is a config error. The render writes the team repo's `.gitignore` and `.gitattributes` and sets the
   task.json merge driver. Without `team` nothing changes (golden renders and `tasks_cli.json` unchanged).
2. **Shared set.** Synced: task dirs and `notes/`. Never synced: `tasks_map.json`, `STATUS.md`, `ROADMAP.html`
   (rebuilt after every pull), `tasks/.lock`, `tasks/.ids/`, `notes/scratch/`, `notes/angon_feedback*.md`,
   `**/.conflicts/`, `conflicts.log`, and each task's `tmp/`.
3. **Only `tasks.py` syncs.** Sync runs inside the library (git as a subprocess, under `task_lock`); the git guard
   blocks agent git commands in `team/` as it does for `tasks/`. One commit per publish: `sync: <owner>@<host> <what>`.
4. **Sync points.** Claim (`update --status in_progress`, `new` in progress) and create (`new`, `new-batch`) are
   transactions: pull, run the operation on the fresh state, publish; a rejected publish pulls and re-runs the same
   operation (at most 3 rounds); any failure is loud and leaves nothing claimed or created. Close runs its gates
   locally, then publishes; when offline the close stands and the status shows it unpublished. Session start and
   handoff pull and publish, `next` pulls; their failures are reported in the session status, not fatal.
   `tasks.py sync` runs a pull and publish on demand.
5. **Owner.** `owner` = `git config user.email` of the team clone, displayed by its local part or `user.name`; no
   config key (the project config is shared). Set by the claim, cleared by `tasks.py release` (owner only), taken over
   by `tasks.py claim <id> --take-over --reason ...` (logged in the memo) when the owner is away; written only in team
   mode. A task with an owner is written only by its owner: the library refuses, a file-tool guard rule blocks
   Edit/Write into its dir, and publish never stages it (a stray change is kept under `.conflicts/` and restored).
   Unowned tasks (planned work, ideas, roadmap, milestone and backlog containers) are written by anyone and merged
   by the field rules (6).
6. **Ids.** The grammar and every existing id of ADR 0024 stay; no migration. Ids are collision-free because they
   are allocated inside the create transaction on the freshly pulled state and are final only once published; a lost
   race re-runs the create, so nothing is renumbered or rewritten. A duplicate ticket is refused by the existing
   check. `new` fails loudly offline.
7. **Scheduler.** `next` and `after_close` count as running only in-progress tasks owned by the current developer
   (or unowned); another owner's tasks never hold a repo, git root, part or worktree slot and are listed as
   `also_in_progress` with their owner. Warnings, never holds: a picked task sharing a repo or part with another
   owner's task, and two developers' in-progress tasks with intersecting `touched` paths. Contract conflicts
   (ADR 0013) still hold against everyone. A task flagged `conflict` is held until resolved.
8. **Conflicts.** Nothing is lost: the losing version goes to `<dir>/.conflicts/<UTC time>-<host>/` with a line in
   `conflicts.log`. Deterministic repair: two claims → first published wins, the loser fails loudly; task.json via
   the merge driver (list fields union; status furthest in the lifecycle; other scalars the owner's side, else the
   remote's); text files via git's merge when clean. Everything else (non-mergeable text, `done` vs `abandoned`,
   deleted vs changed) keeps the remote version, sets `conflict: true` (synced), shows in the session status, and is
   cleared by `tasks.py sync --resolve <id>`. `sync --repair` is idempotent.
   Update 2026-12-03 (task #0274): same-owner scalars now remote-wins (the value published first), like any other
   task's; decided by: project owner, 2026-12-03, task #0274.
9. **Per-machine state.** Worktree slots (ADR 0029), `.lock`, `.ids/`, derived maps and HUD state stay local. The
   task.json `worktree` field is still written but read only for the current owner's tasks.
10. **Joining.** `tasks.py team init` turns the existing local `tasks/` and `notes/` into the team repo (own active
    tasks get `owner`); `tasks.py team join` clones and is refused while the local `tasks/` already holds task
    dirs.

## Consequences
- The claim is real for git: two developers can no longer start one task; ids do not collide; history of who
  claimed and closed what is in the team repo log (the S8 measurement source).
- Claim and create need the network; reading and working on claimed tasks do not.
- `git fetch`/`push` of the team remote is a user-configured network call (ADR 0028 exception a): a row in the README
  "Network" table and in `tests/test_network_allowlist.py`.
- New tests: two project_dirs joined to one bare repo on one disk, one scenario per conflict type (vision §4.4, S8).
- Revisit when a team cannot host a git repo for the tasks (drive backend), or wants S3.

## Limits
- The same owner on two machines is not protected by ownership; the merge rules and the conflict flag cover it.
- Bash writes into another owner's dir that the command text does not name (a variable path, a `cd` first) bypass
  the guard (ADR 0004); publish keeps them out of the remote. A command that names the dir with a write marker is
  blocked (task #0284).
- Publish reads a task dir's owner from the local task.json (a take-over writes it before publishing): an `owner`
  field changed by hand passes the filter (task #0262).
- The filter judges by the local state before the fetch: an edit to a task with no owner locally, which another
  developer claimed on the remote meanwhile, is merged in by the rebase (task #0262).
- The merge driver path in the clone's `.git/config` is absolute; moving project_dir needs a render.

## Deferred
M12 delivers the git backend; the drive backend is a stretch at its end, cut first.
Update 2026-12-01: the drive backend was delivered in M12 (tasks #0267, #0268); details in `docs/architecture.md`.
Update 2026-12-03 (task #0275): the scanner does not match `x-<HOST>.json` copies (false positives on ordinary
names); duplicate-id repair flags in-progress/blocked duplicates and the referrers of a renumbered id.
- Drive backend (option 2): `claim` = an `O_EXCL` lockfile with a settle window and a re-read, a scanner for
  sync-client conflict copies (`x (1).json`, `x-<HOST>.json`, `x (… conflicted copy …).md`), duplicate-id repair
  by `created` order; documented as best effort.
- S3 backend (option 3): conditional writes, SigV4 in stdlib.
- Per-write `rev` and content hashes (vision §4.4): git's merge base serves as the common ancestor; a drive or S3
  backend adds them.
- Two id sources (two boards, or a board plus local ids across machines).
