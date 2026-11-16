# shop api

Tiny in-memory items API (stdlib only). `app.py` holds the route table; `export_openapi.py` turns it into the
committed `openapi.json` (`python3 export_openapi.py`, `--check` exits 1 when the file is stale).

Tests: `python3 -m unittest discover -s tests -t .`
