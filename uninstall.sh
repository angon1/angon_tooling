#!/usr/bin/env bash
# Remove angon_tooling from the project_dir that contains this checkout (its parent dir). Without --yes it only
# prints the plan. Project data (tasks/, notes/, docs/, angon_local/), the config and your own files stay; delete
# angon_tooling/ yourself afterwards.
set -euo pipefail

# logical pwd (not -P): angon_tooling may be a symlink inside project_dir
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/scripts/angon.py" --project-dir "$(dirname "$here")" uninstall "$@"
