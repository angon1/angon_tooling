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
   angon_tooling unpacked from a release archive (no `.git`) needs no remote: the script downloads that release.
2. If it fails because a repo (or angon_tooling) has no `origin` remote: tell the user which ones, and that
   they must be pushed somewhere the other developer can reach (offer `gh repo create <name> --private
   --source <dir> --push` only on their explicit request).
3. Review its output with the user:
   - **access:** private repos need the other developer to be a collaborator (a personal account's private
     repos allow only write access for collaborators — GitHub rejects a read invite with 422; read-only roles
     need an organization). Invite with `gh api -X PUT repos/<owner>/<repo>/collaborators/<user>`, once per
     repo, after the user's ok; SSH URLs need their SSH key
     (HTTPS URLs need `gh auth login` or a token). The script checks access first and creates nothing
     without it;
   - **warnings:** a local-path origin cannot be cloned on another machine;
   - **env:** the script writes no env files. `/angon-init` creates each repo's `.env` from its
     `.env.example`. The guide (`--guide`) lists, by name only:
     - the repo variables without a local default;
     - the system env names (`system_env`, remote databases) to export in `~/.bashrc`.

     Tell the user to hand those values over through their usual secure channel, never in the script, chat or
     a repo. If a local-stack value is listed there, it belongs in `.env.example` as a dev-only default.
   - **layout:** a docs/hub repo (`layout.home`) is cloned like every other repo. The first render recreates
     the `tasks/`, `notes/`, `docs/` links into it.
{{#team}}
   - **team:** the team repo (`team.remote`) is checked and cloned like a repo; the first render links `tasks/` and
     `notes/` into it, so the shared tasks come along. The other developer needs access to it and sets their owner
     id (`git -C <team.path> config user.email ...`; the guide says so). A project_dir that already has local task
     dirs is not joined by the script: `tasks.py team join` refuses it until they are moved away.
{{/team}}
   - **not included:** private `tasks/` and `notes/`, and an untracked `docs/`. The other developer builds the
     code index with `code_index.py build` and writes the project map with `/angon-update-project-map`.
4. Only the `.sh` file is sent. How the other developer uses it (the printed guide has the details):
   `bash setup_<project>.sh <parent_dir>` (`.` = here) → `cd <project dir>` → `claude` + `/angon-init` (it finds the config,
   offers to regenerate as-is or adjust personal settings such as the context window, and fills the local env
   defaults) → fill in the remaining secrets in the repo `.env` files and `~/.bashrc` → restart Claude. The script is safe to send:
   it holds no secrets. Re-run this skill after adding a repo
   or changing the config.
