"""Write openapi.json from the route table in app.py. `--check` exits 1 when the committed file is stale."""
import json
import sys
from pathlib import Path

from app import ROUTES, SCHEMAS

TARGET = Path(__file__).resolve().parent / "openapi.json"


def build():
    paths = {}
    for method, path, op_id, summary, req, res in ROUTES:
        op = {"operationId": op_id, "summary": summary,
              "responses": {"200": {"description": "ok", "content": {"application/json": {
                  "schema": {"$ref": f"#/components/schemas/{res}"}}}}}}
        if "{id}" in path:
            op["parameters"] = [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}]
        if req:
            op["requestBody"] = {"required": True, "content": {"application/json": {
                "schema": {"$ref": f"#/components/schemas/{req}"}}}}
        paths.setdefault(path, {})[method] = op
    return {"openapi": "3.1.0", "info": {"title": "Shop API", "version": "1.0.0"}, "paths": paths,
            "components": {"schemas": SCHEMAS}}


def render():
    return json.dumps(build(), indent=2) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text() != render():
            print("openapi.json is stale: run python3 export_openapi.py", file=sys.stderr)
            sys.exit(1)
    else:
        TARGET.write_text(render())
