"""Copy the api contract into openapi/api.openapi.json. `--check` exits 1 when the copy differs.
Default source is ../api/openapi.json (the sibling repo in project_dir); `--source <file>` overrides it."""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ROOT / "openapi" / "api.openapi.json"

ap = argparse.ArgumentParser()
ap.add_argument("--check", action="store_true")
ap.add_argument("--source", default=str(ROOT.parent / "api" / "openapi.json"))
args = ap.parse_args()
source = Path(args.source)
if args.check:
    if not COPY.exists() or COPY.read_bytes() != source.read_bytes():
        print(f"{COPY.name} differs from {source}: run python3 scripts/sync_contract.py, then gen_types.py", file=sys.stderr)
        sys.exit(1)
else:
    shutil.copyfile(source, COPY)
