#!/usr/bin/env bash
# angon_install.sh: install angon_tooling into a project dir in one command (a release asset of
# angon1/angon_tooling; this source has no version until scripts/build_release.py sets ANGON_VERSION).
#   curl -fsSLO https://github.com/angon1/angon_tooling/releases/latest/download/angon_install.sh && bash angon_install.sh
# Downloads the release archive and its .sha256, checks it, unpacks it to <dir>/angon_tooling/, runs install.sh there.
# ANGON_RELEASE_URL overrides the download base URL (tests: file://<dir>).
set -euo pipefail

ANGON_VERSION=""  # set by scripts/build_release.py: the release this script is an asset of
REPO="angon1/angon_tooling"

usage() {
  cat <<'EOF'
usage: bash angon_install.sh [DIR] [--dir DIR] [--version vX.Y.Z] [--yes] [-- <install.sh args>]
  DIR, --dir DIR    the project dir: created if missing (asked when not given)
  --version vX.Y.Z  install this release (default: the release this script comes from)
  --yes             ask nothing: without a dir, the default one
  -- ...            the rest goes to angon_tooling/install.sh, e.g. -- --preset recommended (no terminal needed)
EOF
}
die() { echo "angon_install: $*" >&2; exit 1; }

# --- fetch_release: shared by scripts/angon_install.sh and angon/config/setup_template.sh (a test keeps them equal) ---
fetch_release() {  # <repo> <version> <asset>: download the asset and its .sha256 into the cwd, check, unpack, remove
  local repo="$1" version="$2" asset="$3" want got
  local base="${ANGON_RELEASE_URL:-https://github.com/$repo/releases/download}/v$version"
  if ! { [ -z "${ANGON_RELEASE_URL:-}" ] && command -v gh >/dev/null &&
         gh release download -R "$repo" "v$version" -p "$asset" -p "$asset.sha256" 2>/dev/null; }; then
    if ! { curl -fsSL -o "$asset" "$base/$asset" && curl -fsSL -o "$asset.sha256" "$base/$asset.sha256"; }; then
      rm -f "$asset" "$asset.sha256"
      return 1
    fi
  fi
  want="$(cut -d' ' -f1 "$asset.sha256")"
  got="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$asset")"
  if [ "$want" != "$got" ]; then
    rm -f "$asset" "$asset.sha256"
    echo "$asset: sha256 mismatch (expected $want, got $got)" >&2
    return 1
  fi
  tar xzf "$asset" && rm -f "$asset" "$asset.sha256"
}
# --- end fetch_release ---

dir=""
version="$ANGON_VERSION"
yes=""
install_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) [ $# -ge 2 ] || { usage >&2; exit 2; }; dir="$2"; shift 2 ;;
    --dir=*) dir="${1#--dir=}"; shift ;;
    --version) [ $# -ge 2 ] || { usage >&2; exit 2; }; version="$2"; shift 2 ;;
    --version=*) version="${1#--version=}"; shift ;;
    --yes|-y) yes=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; install_args=("$@"); break ;;
    -*) echo "angon_install: unknown option: $1" >&2; usage >&2; exit 2 ;;
    *) [ -z "$dir" ] || { echo "angon_install: one project dir only" >&2; usage >&2; exit 2; }; dir="$1"; shift ;;
  esac
done
version="${version#v}"
[ -n "$version" ] || die "no release version in this script: pass --version vX.Y.Z"

command -v python3 >/dev/null || die "python3 (>= 3.12) is required"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || die "python3 >= 3.12 is required"
for tool in git tar curl; do command -v "$tool" >/dev/null || die "$tool is required"; done
command -v claude >/dev/null || echo "angon_install: warning: the 'claude' CLI is not in PATH (https://claude.com/claude-code)" >&2

if [ -z "$dir" ]; then
  # the current dir when it holds nothing but this script (mkdir x && cd x && curl ...), else ./my_project
  if [ -z "$(ls -A | grep -vx angon_install.sh)" ]; then default="."; else default="my_project"; fi
  if [ -n "$yes" ]; then
    dir="$default"
  else
    read -r -p "Project dir [$default]: " answer || die "no project dir given: bash angon_install.sh <dir>"
    dir="${answer:-$default}"
  fi
fi

mkdir -p "$dir"
abs="$(cd "$dir" && pwd)"
if [ -e "$abs/angon_tooling" ] || [ -L "$abs/angon_tooling" ]; then
  if [ -d "$abs/angon_tooling/.git" ]; then
    die "$abs already has angon_tooling/: update it instead (cd $abs && python3 angon_tooling/scripts/angon.py upgrade)"
  fi
  die "$abs already has angon_tooling/: update it instead (README \"Updating\": replace angon_tooling/ with the new archive, then render)"
fi

cd "$abs"
echo "Installing angon_tooling $version into $abs"
asset="angon_tooling-$version.tar.gz"
fetch_release "$REPO" "$version" "$asset" || die "cannot download or verify $asset (release v$version of $REPO)"
bash angon_tooling/install.sh ${install_args[@]+"${install_args[@]}"} ||
  die "install.sh failed: fix the cause above, then run it again: cd $abs && ./angon_tooling/install.sh"

echo
echo "Next: cd $abs && claude"
echo "      then type /angon-init (and restart claude after it)"
