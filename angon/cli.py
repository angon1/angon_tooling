"""angon_tooling CLI — renders the Claude Code instance for a project_dir.

Subcommands:
  bootstrap   install only the init-phase skills (angon-init/start/adopt) into <project_dir>/.claude
  wizard      ask the install choices (language, packages, git level, work mode, env access) and write the config draft
              notes/angon.config.draft.json (run by install.sh; --preset answers them without a terminal)
  init-step   print JSON: the init mode and the config keys still missing; seeds notes/angon.config.draft.json
              (used by angon-init)
  discover    print JSON describing repos, stacks, components, packages and description files (used by angon-adopt)
  apply-config <draft.json>  validate a config draft (e.g. notes/angon.config.draft.json) and install it as
              .claude/angon.config.json — agents write the draft, so no .claude/ write prompt is needed
  render      (re)generate the instance from <project_dir>/.claude/angon.config.json
  doctor      read-only check of the instance: Claude Code version, config, git hooks, outdated angon_local
              overrides, stale instance; one fix line per problem, exit 1 when there is any
  export-setup  write setup_<project>.sh: a shareable script that recreates this project_dir elsewhere
              (clones angon_tooling + all repos, installs the config and angon_local/, install.sh)
  feedback add|export  your own feedback entry in notes/angon_feedback.md, or the local export
              notes/angon_feedback_export.md to review and share by hand (nothing is sent; /angon-feedback)
  uninstall   print what removing angon from project_dir does; --yes does it (generated files, .claude/angon/, git
              hooks with chained originals restored; project data and the config stay; uninstall.sh)
  upgrade     upgrade a git checkout of angon_tooling: refuse local changes, fetch tags, check out the tag --ref
              (default: the newest vX.Y.Z tag; branches are refused), render and doctor with the new code; then
              restart the session
  contracts   the contract registry: list, show, who-consumes, diff, check (`contracts --help`)
  --version   print the tooling version (the VERSION file)

Stdlib only. render records every file it generates in .claude/angon/manifest.json and removes the files it no
longer produces (e.g. of a disabled component); files outside the manifest are never overwritten silently.
"""
import argparse
import sys
from pathlib import Path

from angon.config.base import default_project_dir


def version():
    """Content of the VERSION file next to the package, or "unknown" when there is none (rendered instance)."""
    path = Path(__file__).resolve().parent.parent / "VERSION"
    return path.read_text().strip() if path.exists() else "unknown"


def main(argv=None):
    """Run the CLI (`python3 -m angon`, `scripts/angon.py`); return the exit code."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["contracts"]:
        from angon.contracts.cli import main as contracts_main
        return contracts_main(argv[1:])
    ap = argparse.ArgumentParser(prog="angon", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(default_project_dir()),
                    help="project_dir to operate on (default: parent of angon_tooling)")
    ap.add_argument("--version", action="version", version=version())
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap", help="install the init-phase skills only")
    b.add_argument("--force", action="store_true")
    b.add_argument("--check", action="store_true", help="only check that the skills can be installed; write nothing")
    w = sub.add_parser("wizard", help="ask the install choices and write notes/angon.config.draft.json")
    w.add_argument("--preset", help="comma list of packages/presets; defaults for the rest, no questions")
    w.add_argument("--reconfigure", action="store_true", help="change the answers of the existing config")
    sub.add_parser("init-step", help="print the init mode and the missing config keys as JSON; seed the draft")
    dsc = sub.add_parser("discover", help="print repos, stacks, components, packages and presets as JSON")
    dsc.add_argument("--deep", action="store_true",
                     help="also infer conventions per repo (commits, branches, commands, docs, DB, size) and propose a "
                     "contract registry from files copied across repos")
    e = sub.add_parser("export-setup", help="write a shareable setup_<project>.sh that recreates this project_dir")
    e.add_argument("--out", help="output path (default: <project_dir>/setup_<project>.sh)")
    e.add_argument("--tooling-url", help="clone angon_tooling from here (default: its origin remote; "
                   "from a release archive the script downloads that release)")
    e.add_argument("--allow-missing", action="store_true", help="leave out repos that have no origin remote")
    a = sub.add_parser("apply-config", help="validate a config draft and install it as .claude/angon.config.json")
    a.add_argument("draft")
    r = sub.add_parser("render", help="(re)generate the instance from angon.config.json")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--adopt", action="store_true", help="back up and take over pre-existing files")
    fb = sub.add_parser("feedback", help="add a feedback entry or write the local export (nothing is sent)")
    fsub = fb.add_subparsers(dest="feedback_cmd", required=True)
    fa = fsub.add_parser("add", help="append one entry to notes/angon_feedback.md")
    fa.add_argument("--category", required=True, help="one or more of skill|hook|rule|map|agent|other, split by |")
    fa.add_argument("--severity", required=True, help="blocker, annoying, minor or positive")
    fa.add_argument("--source", default="human", help="human (default) or agent")
    fa.add_argument("text")
    fsub.add_parser("export", help="write notes/angon_feedback_export.md")
    u = sub.add_parser("uninstall", help="print the uninstall plan; --yes removes the instance (project data stays)")
    u.add_argument("--yes", action="store_true", help="do it (without: print the plan, change nothing)")
    up = sub.add_parser("upgrade", help="check out a release of angon_tooling, then render and doctor with it")
    up.add_argument("--ref", help="release tag to check out, pre-release tags included; branches are refused "
                                   "(default: the newest vX.Y.Z tag)")
    sub.add_parser("doctor", help="check the instance (read-only); one fix line per problem, exit 1 if any")
    args = ap.parse_args(argv)
    if args.cmd == "discover":
        from angon.config.discover import cmd_discover as command
    elif args.cmd == "init-step":
        from angon.config.init_step import cmd_init_step as command
    elif args.cmd == "wizard":
        from angon.config.wizard import cmd_wizard as command
    elif args.cmd == "doctor":
        from angon.doctor import cmd_doctor as command
    elif args.cmd == "upgrade":
        from angon.upgrade import cmd_upgrade as command
    elif args.cmd == "feedback":
        from angon.feedback import cmd_feedback as command
    elif args.cmd == "uninstall":
        from angon.uninstall import cmd_uninstall as command
    elif args.cmd == "export-setup":
        from angon.config.export_setup import cmd_export_setup as command
    else:  # imported per command, so --version and contracts stay cheap
        from angon.render import commands
        command = {"bootstrap": commands.cmd_bootstrap, "render": commands.cmd_render,
                   "apply-config": commands.cmd_apply_config}[args.cmd]
    return command(args) or 0
