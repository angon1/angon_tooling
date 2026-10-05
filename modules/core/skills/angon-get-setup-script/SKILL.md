---
name: angon-get-setup-script
description: Create setup_<project>.sh in project_dir — a shareable script another developer runs to recreate this project on their machine (clones angon_tooling and every repo, installs the project's angon config, creates names-only env files, runs install.sh, then tells them to run claude + /angon-init). Use when the user wants to share the project / onboard a teammate / set it up on another machine.
argument-hint: "[--allow-missing]"
---

# angon-get-setup-script

Arguments: `$ARGUMENTS`

1. Run `python3 angon_tooling/scripts/angon.py export-setup` (add `--allow-missing` only if the user agrees to
   leave out repos that have no remote). It validates the config, reads every repo's `origin` URL and writes
   `setup_<project>.sh` to project_dir. The script holds its own step-by-step guide (prerequisites from the
   repo stacks, the steps up to the first task, and the env names without a local default that must be
   handed over). It prints the guide when setup finishes; Run without arguments (or with `--guide`), it only prints the usage and the guide.
2. If it fails because a repo (or angon_tooling) has no `origin` remote: tell the user which ones, and that
   they must be pushed somewhere the other developer can reach (offer `gh repo create <name> --private
   --source <dir> --push` only on their explicit request).
3. Review its output with the user:
   - **access:** private repos need the other developer to be a collaborator; SSH URLs need their SSH key
     (HTTPS URLs need `gh auth login` or a token). The script checks access first and creates nothing
     without it;
   - **warnings:** a local-path origin cannot be cloned on another machine;
   - **env files:** the script creates `envs/*.env` with the variable NAMES only. `/angon-init` later fills
     the local defaults from each repo's `.env.example`. The guide (`--guide`) lists the names without a default: tell
     the user to hand those values over through their usual secure channel, never in the script, chat or a
     repo. If a local-stack value is listed there, it belongs in `.env.example` as a dev-only default;
   - **not included:** `tasks/`, `notes/` and the maps in `docs/` stay private. The other developer
     regenerates maps with `/angon-update-repo-map all` + `/angon-update-project-map`.
4. Only the `.sh` file is sent. How the other developer uses it (the printed guide has the details):
   `bash setup_<project>.sh <parent_dir>` (`.` = here) → `cd <project dir>` → `claude` + `/angon-init` (it finds the config,
   offers to regenerate as-is or adjust personal settings such as the context window, and fills the local env
   defaults) → fill in the remaining secrets in `envs/*.env` → restart Claude. The script is safe to send:
   it holds no secrets. Re-run this skill after adding a repo
   or changing the config.
