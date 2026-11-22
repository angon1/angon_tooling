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
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1]))  # `angon` is the library, not this file
from angon.config.base import default_project_dir, tooling_version
from angon.config.discover import cmd_discover
from angon.config.export_setup import cmd_export_setup
from angon.render.commands import cmd_apply_config, cmd_bootstrap, cmd_render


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
