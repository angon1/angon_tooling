---
name: angon-get-setup-script
description: Create setup_<project>.sh in project_dir — a shareable script another developer runs to recreate this project on their machine (clones angon_tooling and every repo, installs the project's angon config, creates names-only env files, runs install.sh, then tells them to run claude + /angon-init). Use when the user wants to share the project / onboard a teammate / set it up on another machine.
argument-hint: "[--allow-missing]"
---

# angon-get-setup-script

Arguments: `$ARGUMENTS`

1. Run `python3 angon_tooling/scripts/angon.py export-setup` (add `--allow-missing` only if the user agrees to
   leave out repos that have no remote). It validates the config, reads every repo's `origin` URL and writes
   `setup_<project>.sh` to project_dir, plus `setup_<project>.md`: a step-by-step guide for the other developer
   (prerequisites from the repo stacks, access, the steps from running the script to the first task, and
   which env values have no local default and must be handed over).
2. If it fails because a repo (or angon_tooling) has no `origin` remote: tell the user which ones, and that
   they must be pushed somewhere the other developer can reach (offer `gh repo create <name> --private
   --source <dir> --push` only on their explicit request).
3. Review its output with the user:
   - **access:** private repos need the other developer to be a collaborator; SSH URLs need their SSH key
     (HTTPS URLs need `gh auth login` or a token). The script checks access first and creates nothing
     without it;
   - **warnings:** a local-path origin cannot be cloned on another machine;
   - **env files:** the script creates `envs/*.env` with the variable NAMES only. `/angon-init` later fills
     the local defaults from each repo's `.env.example`. The guide lists the names without a default: tell
     the user to hand those values over through their usual secure channel, never in the script, chat or a
     repo. If a local-stack value is listed there, it belongs in `.env.example` as a dev-only default;
   - **not included:** `tasks/`, `notes/` and the maps in `docs/` stay private. The other developer
     regenerates maps with `/angon-update-repo-map all` + `/angon-update-project-map`.
4. Tell the user to send **both files**. How the other developer uses them (the guide has the details):
   `bash setup_<project>.sh [parent_dir]` → `cd <project dir>` → `claude` + `/angon-init` (it finds the config,
   offers to regenerate as-is or adjust personal settings such as the context window, and fills the local env
   defaults) → fill in the remaining secrets in `envs/*.env` → restart Claude. Both files are safe to send:
   they hold no secrets. Re-run this skill after adding a repo
   or changing the config.
