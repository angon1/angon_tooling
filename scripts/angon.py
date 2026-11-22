#!/usr/bin/env python3
"""angon_tooling CLI — renders the Claude Code instance for a project_dir.

Subcommands:
  bootstrap   install only the init-phase skills (angon-init/start/adopt) into <project_dir>/.claude
  discover    print JSON describing repos, description files and the suggested init mode (used by angon-init)
  apply-config <draft.json>  validate a config draft (e.g. notes/angon.config.draft.json) and install it as
              .claude/angon.config.json — agents write the draft, so no .claude/ write prompt is needed
  render      (re)generate the instance from <project_dir>/.claude/angon.config.json
  export-setup  write setup_<project>.sh: a shareable script that recreates this project_dir elsewhere
              (clones angon_tooling + all repos, installs the config and angon_local/, install.sh)
  --version   print the tooling version (the VERSION file)

Stdlib only. The instance is fully owned by this script: every generated file is recorded in
.claude/angon/manifest.json, and files that are no longer produced (e.g. a disabled module) are removed.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1]))  # `angon` is the library, not this file
from angon.config.base import (CONFIG_REL, ENV_EXAMPLES, LOCAL_DIR, TOOLING_ROOT, default_project_dir, die,
    tooling_state, tooling_version)
from angon.config.discover import cmd_discover, git_out
from angon.config.load import ENV_NAME_RE, databases, layout, load_config, system_env
from angon.render import overlay
from angon.render.commands import cmd_apply_config, cmd_bootstrap, cmd_render
from angon.render.context import db_env_names
from angon.render.overlay import use_local_overlay
from angon.render.plan import plan_outputs


SETUP_TEMPLATE = TOOLING_ROOT / "scripts/setup_template.sh"


def example_defaults(path):
    """{NAME: has a non-empty default} from a .env.example; the values themselves are not kept."""
    out = {}
    for line in path.read_text(errors="ignore").splitlines() if path.is_file() else []:
        line = line.strip()
        line = line[7:].lstrip() if line.startswith("export ") else line
        if line and not line.startswith("#") and "=" in line:
            key, value = (x.strip() for x in line.split("=", 1))
            if ENV_NAME_RE.match(key):
                out[key] = value.strip("'\"") != ""
    return out


def env_handover(cfg, enabled, project_dir):
    """({repo path: [names without a local default in .env.example]}, [system env names]). Names only."""
    if "env" not in enabled:
        return {}, []
    repo_secrets = {}
    for r in cfg["repos"]:
        path = r.get("path", r["name"])
        example = next((project_dir / path / n for n in ENV_EXAMPLES if (project_dir / path / n).is_file()), None)
        names = [n for n, has_default in example_defaults(example).items() if not has_default] if example else []
        if names:
            repo_secrets[path] = names
    system = list(system_env(cfg).values())
    if "db" in enabled:
        system += [n for _, spec in databases(cfg) if not spec["local"] for n in db_env_names(spec) if n not in system]
    return repo_secrets, system


def setup_guide(cfg, enabled, project_dir, dir_name):
    """Plain-text step-by-step guide that setup_<project>.sh prints (after setting up, or with --guide)."""
    repos = cfg["repos"]
    tokens = {t.lower() for r in repos for t in r.get("stack", []) + r.get("profiles", [])}
    tokens |= {t.lower() for r in repos for t in (r.get("test_command") or "").split()[:1]}
    out = ["Repos:"] + [f"  - {r.get('path', r['name'])}: {r.get('description') or ''}".rstrip(": ") for r in repos]
    out += ["", "You also need:"]
    if tokens & {"python", "python-uv", "uv"} or "db" in enabled:
        out.append("  - uv (https://docs.astral.sh/uv/): Python repos and the database tools run through it")
    if tokens & {"node", "npm", "react", "typescript", "vite", "react-vite-ts"}:
        out.append("  - Node.js with npm, for the frontend repos")
    if tokens & {"docker", "docker-compose"}:
        out.append("  - Docker with the Compose plugin (docker compose), for the local stack")
    out.append("  - the Claude Code CLI: claude (https://claude.com/claude-code)")

    home = layout(cfg)["home"]
    steps = [f"cd into the project dir (<parent_dir>/{dir_name}/ unless you passed another dir_name).",
             "Run: claude   then type: /angon-init\n"
             "It finds the project config. Choose \"regenerate as-is\", unless you want to change a personal\n"
             "setting such as the context window."
             + (f"\nIt links tasks/, notes/ and docs/ into {home.get('path', home['name'])}/." if home else "")
             + ("\nIt also creates each repo's .env from its .env.example (dev-only defaults for the local stack)."
                if "env" in enabled else "")]
    repo_secrets, system = env_handover(cfg, enabled, project_dir)
    if repo_secrets:
        steps.append("Fill in the values that have no local default. Get them from the project owner through a\n"
                     "secure channel (never chat, mail or a repo) and write them into the repo's .env yourself:\n"
                     + "\n".join(f"  {path}/.env: {', '.join(n)}" for path, n in repo_secrets.items()))
    if system:
        steps.append("Remote resources (QA/staging databases, external APIs) come from your system env. Get the\n"
                     "values from the project owner through a secure channel and export them in ~/.bashrc:\n"
                     + "\n".join(f"  export {n}=..." for n in system)
                     + "\nThen open a new terminal, so Claude Code starts with them.")
    if "env" in enabled and not repo_secrets and not system:
        steps.append("Env: every variable has a local default, so there is nothing to fill in for the local\n"
                     "stack. Each repo's .env is private: never commit, share or paste it.")
    steps.append("Restart Claude (exit, then claude again in the project dir). The generated agents, skills and\n"
                 "hooks load only at session start.")
    if "ops" in enabled:
        steps.append("Start the local stack: make up (or ask Claude: /angon-ops). make status shows what runs.\n"
                     "If make says \"not configured yet\", run /angon-ops-setup in Claude first.")
    if "maps" in enabled:
        steps.append("Build the code index (code orientation for the agents, generated per developer):\n"
                     "python3 .claude/angon/bin/code_index.py build"
                     + (".\nWith the database running, also /angon-update-db-map all." if "db" in enabled else "."))
    if "tasks" in enabled:
        steps.append("Start working: ask Claude \"what is the next task?\", then \"ok, do it\".")
    out += ["", "Steps:"]
    for i, step in enumerate(steps, 1):
        first, *rest = step.split("\n")
        out += [f"  {i}. {first}"] + [f"     {line}" for line in rest]
    out += ["", "If something goes wrong:",
            "  - a specialist agent is \"not found\": restart Claude after /angon-init."]
    if "db" in enabled:
        out += ["  - dbmcp says \"looks like a compose service name\" or \"nothing accepts connections\": the",
                "    local database URL in the owner repo's .env must be the host-side one (localhost + the",
                "    published port), and the database container must be running."]
    out += ["  - Claude logs tooling friction in notes/angon_feedback.md; pass useful entries to the project owner."]
    return "\n".join(out)


def tooling_ref(warnings):
    """The angon_tooling ref the setup script should clone: '' (the remote default branch) when HEAD is on
    it, the current branch when HEAD is only on that pushed branch; a warning when HEAD is not pushed."""
    remote = git_out(TOOLING_ROOT, "branch", "-r", "--contains", "HEAD", "--format=%(refname:short)").split()
    default = git_out(TOOLING_ROOT, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main"
    branch = git_out(TOOLING_ROOT, "branch", "--show-current")
    if default in remote:
        return ""
    if branch and f"origin/{branch}" in remote:
        warnings.append(f"angon_tooling: this project is rendered from branch {branch}, not "
                        f"{default.split('/', 1)[-1]}; the script pins it (merge it to drop the pin)")
        return branch
    warnings.append(f"angon_tooling: HEAD {git_out(TOOLING_ROOT, 'rev-parse', '--short', 'HEAD')} is not pushed: "
                    f"the teammate would get an older tooling than this project is rendered with. Push it first")
    return branch if branch and f"origin/{branch}" in git_out(TOOLING_ROOT, "branch", "-r",
                                                            "--format=%(refname:short)").split() else ""


def git_origin(path, warnings):
    url = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"],
                         capture_output=True, text=True).stdout.strip()
    if url and (url.startswith(("/", ".", "file:")) or Path(url).exists()):
        warnings.append(f"{path.name}: origin is a local path ({url}); other machines cannot clone it")
    return url


def cmd_export_setup(args):
    import shlex
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    cfg = load_config(project_dir)
    _, _, enabled = plan_outputs(cfg, project_dir)  # the config must be valid before it is shared
    warnings = []
    tooling_url = args.tooling_url or git_origin(TOOLING_ROOT, warnings)
    if not tooling_url:
        die("angon_tooling has no 'origin' remote: push it somewhere shareable, or pass --tooling-url")
    default_base = cfg.get("conventions", {}).get("base_branch", "main")
    repos, missing = [], []
    for r in cfg["repos"]:
        path = r.get("path", r["name"])
        url = git_origin(project_dir / path, warnings) if (project_dir / path / ".git").exists() else ""
        if url:
            repos.append((path, url, r.get("base_branch") or default_base))
        else:
            missing.append(path)
    if missing and not args.allow_missing:
        die(f"repos without an 'origin' remote: {', '.join(missing)}; push them first "
            f"(or --allow-missing to leave them out of the script)")
    warnings += [f"{m}: no origin remote, left out of the script" for m in missing]

    slug = re.sub(r"[^a-z0-9]+", "_", cfg["project_name"].lower()).strip("_") or "project"
    dir_name = re.sub(r"[^A-Za-z0-9._-]+", "-", cfg["project_name"]).strip("-") or slug
    script = f"setup_{slug}.sh"
    out = Path(args.out) if args.out else project_dir / script
    text = SETUP_TEMPLATE.read_text()
    ref = tooling_ref(warnings)
    for key, value in {
        "@PROJECT@": cfg["project_name"].replace('"', "'"),
        "@DATE@": dt.date.today().isoformat(),
        "@SCRIPT@": script,
        "@GUIDE@": setup_guide(cfg, enabled, project_dir, dir_name),
        "@DIR_NAME@": dir_name,
        "@TOOLING_URL@": tooling_url.replace('"', "").replace("$", ""),
        "@TOOLING_REF@": ref,
        "@REPOS@": "\n".join("  " + shlex.quote("|".join(e)) for e in repos),
        "@CONFIG@": json.dumps(cfg, indent=2, ensure_ascii=False),
        "@TOOLING_COMMIT@": tooling_state()[0] or "unknown",
        "@CONFIG_SHA@": hashlib.sha256((project_dir / CONFIG_REL).read_bytes()).hexdigest()[:12],
    }.items():
        text = text.replace(key, value)
    overlay_lines, n_overlay = [], 0
    if overlay.LOCAL_ROOT:
        for f in sorted(p for p in overlay.LOCAL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            rel = f"{LOCAL_DIR}/{f.relative_to(overlay.LOCAL_ROOT)}"
            try:
                content = f.read_text()
            except UnicodeDecodeError:
                warnings.append(f"{rel}: binary file, not included in the script")
                continue
            n_overlay += 1
            tag = f"ANGON_LOCAL_{n_overlay}_END"
            overlay_lines += [f"if [ ! -f {shlex.quote(rel)} ]; then",
                        f"  mkdir -p {shlex.quote(str(Path(rel).parent))}",
                        f"  cat > {shlex.quote(rel)} <<'{tag}'", content.rstrip("\n"), tag]
            if f.stat().st_mode & 0o111:
                overlay_lines.append(f"  chmod +x {shlex.quote(rel)}")
            overlay_lines += [f'  echo "  + {rel}"', "fi"]
    text = text.replace("@LOCAL_OVERLAY@", "\n".join(overlay_lines) or "# (none)")
    out.write_text(text)
    out.chmod(0o755)
    print(f"wrote {out}")
    print(f"  angon_tooling: {tooling_url}" + (f" (ref {ref})" if ref else ""))
    for path, url, base in repos:
        print(f"  {path}: {url} ({base})")
    if n_overlay:
        print(f"  {LOCAL_DIR}/: {n_overlay} file(s) included")
    repo_secrets, system = env_handover(cfg, enabled, project_dir)
    if repo_secrets or system:
        print("  values to hand over (names only): "
              + ", ".join([f"{p}/.env: {len(n)}" for p, n in repo_secrets.items()]
                          + ([f"system env: {len(system)}"] if system else [])))
    for w in warnings:
        print(f"warning: {w}")


def main():
    ap = argparse.ArgumentParser(prog="angon", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(default_project_dir()),
                    help="project_dir to operate on (default: parent of angon_tooling)")
    ap.add_argument("--version", action="version", version=tooling_version())
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap", help="install the init-phase skills only")
    b.add_argument("--force", action="store_true")
    dsc = sub.add_parser("discover", help="print repos/stacks/modules as JSON")
    dsc.add_argument("--deep", action="store_true",
                     help="also infer conventions per repo (commits, branches, commands, docs, DB, size) and propose a "
                     "contract registry from files copied across repos")
    e = sub.add_parser("export-setup", help="write a shareable setup_<project>.sh that recreates this project_dir")
    e.add_argument("--out", help="output path (default: <project_dir>/setup_<project>.sh)")
    e.add_argument("--tooling-url", help="clone angon_tooling from here (default: its origin remote)")
    e.add_argument("--allow-missing", action="store_true", help="leave out repos that have no origin remote")
    a = sub.add_parser("apply-config", help="validate a config draft and install it as .claude/angon.config.json")
    a.add_argument("draft")
    r = sub.add_parser("render", help="(re)generate the instance from angon.config.json")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--adopt", action="store_true", help="back up and take over pre-existing files")
    args = ap.parse_args()
    {"bootstrap": cmd_bootstrap, "discover": cmd_discover, "render": cmd_render,
     "apply-config": cmd_apply_config, "export-setup": cmd_export_setup}[args.cmd](args)


if __name__ == "__main__":
    main()
