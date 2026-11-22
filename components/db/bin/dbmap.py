#!/usr/bin/env python3
"""Generate a deterministic schema map of a Postgres database; run through `dbmcp map <db>` (logic: angon/db/dbmap.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.db.dbmap import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
