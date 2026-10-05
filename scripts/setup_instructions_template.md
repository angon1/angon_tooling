# Setting up @PROJECT@

Step-by-step guide for a new developer, written by angon_tooling (`angon.py export-setup`) on @DATE@ together
with `@SCRIPT@`. Send both files. Neither one has secrets in it.

## What you get
A project dir (`@DIR_NAME@/`) holding angon_tooling, every repo of the project and the project's angon config.
Claude Code runs in that dir as a coordinator that delegates work per repo.
@REPOS_LIST@

## Before you start
@PREREQS@
- Access to every repo above. Private repos need you as a collaborator. SSH URLs need your SSH key, and HTTPS
  URLs need `gh auth login` or a token. The script checks access first and creates nothing without it.

## Steps
1. **Run the script** in the dir that should hold the project:
   ```bash
   bash @SCRIPT@ [parent_dir]        # creates <parent_dir>/@DIR_NAME@ (default: the current dir)
   cd @DIR_NAME@
   ```
   You can run it again: it keeps existing clones, the config and env files.
1. **Generate the Claude instance:** run `claude`, then type `/angon-init`. It finds the project config and
   asks how to proceed. Choose **regenerate as-is**, unless you want to change a personal setting such as the
   context window.@SYNC_NOTE@
@ENV_STEP@
1. **Restart Claude** (`exit`, then `claude` again in `@DIR_NAME@/`). The generated agents, skills and hooks
   load only at session start.
@RUN_STEPS@
1. **Build the maps** (code orientation for the agents; not shared, so each developer generates them):
   `/angon-update-repo-map all`, then `/angon-update-project-map`.@DB_MAP@
1. **Start working:** `/angon-new-task next` takes the next planned task, or `/angon-new-task <type> <slug>
   <repos>` starts an ad-hoc one.

## If something goes wrong
- **"no access to …"** from the script: ask the project owner for access, or fix your SSH key / `gh auth`.
- **A specialist agent is "not found"**: Claude was not restarted after `/angon-init` (step "Restart Claude").
@TROUBLESHOOTING@- Tooling friction (a skill, hook or rule that gets in the way) is logged by Claude in
  `notes/angon_feedback.md`. Pass the useful entries on to the project owner.
