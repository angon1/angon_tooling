"""OpenAPI JSON reading (ADR 0013 section 7): the compact operation rows and table of `contracts show`.
Pure and deterministic: rows sorted by path, then method."""

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def operations(spec: dict) -> list:
    """[{method, path, operation, body, responses}] of every operation in spec["paths"], sorted by path then
    method: operation = operationId or summary; body = request body schema name, or its required fields as
    "{a, b}", or "" without a body; responses = the response codes, sorted, comma-joined."""
    rows = []
    for path, item in sorted((spec.get("paths") or {}).items()):
        for method in sorted(m for m in item if m in METHODS):
            op = item[method]
            rows.append({"method": method, "path": path, "operation": op.get("operationId") or op.get("summary") or "",
                         "body": _body(op.get("requestBody")), "responses": ",".join(sorted(op.get("responses") or {}))})
    return rows


def _body(request_body):
    if not request_body:
        return ""
    for media in (request_body.get("content") or {}).values():
        schema = media.get("schema") or {}
        if "$ref" in schema:
            return schema["$ref"].rsplit("/", 1)[-1]
        return "{" + ", ".join(sorted(schema.get("required", []))) + "}"
    return ""


def table(rows: list) -> str:
    """The rows as aligned columns under a header line (method upper-case); "(no operations)" when empty."""
    if not rows:
        return "(no operations)"
    lines = [("METHOD", "PATH", "OPERATION", "BODY", "RESPONSES")]
    lines += [(r["method"].upper(), r["path"], r["operation"] or "-", r["body"] or "-", r["responses"] or "-")
              for r in rows]
    widths = [max(len(line[i]) for line in lines) for i in range(4)]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(line, widths)) + "  " + line[4] for line in lines)
