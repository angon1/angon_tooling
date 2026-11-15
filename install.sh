#!/usr/bin/env bash
# Install angon_tooling into the project_dir that contains this checkout (its parent dir).
# Only the init-phase skills (angon-init, angon-start, angon-adopt) are installed here; run `claude` in
# project_dir and then `/angon-init` to finish.
#   usage: ./angon_tooling/install.sh [--force]
set -euo pipefail

# logical pwd (not -P): angon_tooling may be a symlink inside project_dir
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(dirname "$here")"

command -v python3 >/dev/null || { echo "angon: python3 is required" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "angon: python >= 3.12 is required" >&2; exit 1; }
command -v claude >/dev/null || echo "angon: warning: the 'claude' CLI was not found in PATH" >&2

python3 "$here/scripts/angon.py" --project-dir "$project_dir" bootstrap "$@"
