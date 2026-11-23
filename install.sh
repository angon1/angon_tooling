#!/usr/bin/env bash
# Install angon_tooling into the project_dir that contains this checkout (its parent dir): the install wizard
# writes the config draft (notes/angon.config.draft.json), then the init-phase skills (angon-init, angon-start,
# angon-adopt) are installed. Run `claude` in project_dir and then `/angon-init` to finish.
set -euo pipefail

usage() {
  cat <<'EOF'
usage: ./angon_tooling/install.sh [--preset <names>] [--reconfigure] [--force] [--help]
  --preset a,b    answer every question: these packages/presets, defaults for the rest (no terminal needed)
  --reconfigure   change the answers of an existing config (pre-filled); /angon-init applies them
  --force         reinstall the init skills when they exist
EOF
}

wizard_args=()
force=()
reconfigure=""
while [ $# -gt 0 ]; do
  case "$1" in
    --preset) [ $# -ge 2 ] || { usage >&2; exit 2; }; wizard_args+=(--preset "$2"); shift 2 ;;
    --preset=*) wizard_args+=(--preset "${1#--preset=}"); shift ;;
    --reconfigure) reconfigure=1; wizard_args+=(--reconfigure); shift ;;
    --force) force=(--force); shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "angon: unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

# logical pwd (not -P): angon_tooling may be a symlink inside project_dir
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(dirname "$here")"

command -v python3 >/dev/null || { echo "angon: python3 is required" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "angon: python >= 3.12 is required" >&2; exit 1; }
command -v claude >/dev/null || echo "angon: warning: the 'claude' CLI was not found in PATH" >&2

angon() { python3 "$here/scripts/angon.py" --project-dir "$project_dir" "$@"; }

# empty arrays expand with ${a[@]+...}: bash 3.2 (macOS) treats "${a[@]}" of an empty array as unset under set -u
[ -n "$reconfigure" ] || angon bootstrap --check ${force[@]+"${force[@]}"}
angon wizard ${wizard_args[@]+"${wizard_args[@]}"}
if [ -n "$reconfigure" ]; then
  echo "next: /angon-init in claude applies it"
else
  angon bootstrap ${force[@]+"${force[@]}"}
fi
