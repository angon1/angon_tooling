"""OpenAPI JSON reading (ADR 0013 sections 5, 7): the compact operation rows and table of `contracts show`, and the
additive/breaking classification of a change (`contracts diff`, the task check). Pure and deterministic: rows
sorted by path, then method."""
import json

from angon.contracts.registry import ContractError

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


def parse(data: bytes, where: str) -> dict:
    """The JSON document in data; ContractError naming `where` when it is not valid JSON."""
    try:
        return json.loads(data)
    except ValueError as exc:
        raise ContractError(f"{where}: not valid JSON ({exc})")


# --- classification (ADR 0013 section 5) --------------------------------------------------------------------------

SCHEMAS = "#/components/schemas/"
SHAPE = ("type", "$ref", "format")  # the fields whose change breaks a schema or a property


def classify(old: dict, new: dict) -> tuple:
    """(kind, rows) of the change from spec old to spec new: kind is None (equal), "additive" or "breaking" (any
    breaking row); rows are (kind, text), operations first (by path, method), then schemas (by name).
    Breaking: an operation removed; a required parameter added (also optional -> required), removed or its schema
    changed (`$ref` parameters resolved); a request body made required; a `type`/`$ref`/`format` change of a
    request body or 2xx response schema; a components schema removed; a property removed from `required`; a
    `type`/`$ref`/`format` change of a schema, its array `items` or a property; a new required property in a schema
    reachable via `$ref` from a request body or parameter; an optional property removed from a schema reachable
    from a response. Everything else is additive. Limits: inline schemas are not compared beyond their
    `type`/`$ref`/`format`, enums, oneOf/allOf/anyOf have no semantics."""
    if old == new:
        return None, []
    rows = _operation_rows(old, new) + _schema_rows(old, new, _reachable(new, _request_refs(new)),
                                                     _reachable(new, _response_refs(new)))
    if not rows:
        rows = [("additive", "no operation or schema change (descriptions, metadata)")]
    return ("breaking" if any(k == "breaking" for k, _ in rows) else "additive"), rows


def _ops(spec: dict) -> dict:
    """{(path, method): (operation, {(in, name): parameter})}; path-level parameters merged under the operation's."""
    out = {}
    for path, item in (spec.get("paths") or {}).items():
        for method in (m for m in item if m in METHODS):
            params = [_resolve(spec, p["$ref"]) if "$ref" in p else p
                      for p in item.get("parameters", []) + item[method].get("parameters", [])]
            params = {(p.get("in"), p.get("name")): p for p in params if p}
            out[(path, method)] = (item[method], params)
    return out


def _operation_rows(old: dict, new: dict) -> list:
    old_ops, new_ops = _ops(old), _ops(new)
    rows = []
    for key in sorted(old_ops.keys() | new_ops.keys()):
        name = f"{key[1].upper()} {key[0]}"
        if key not in new_ops:
            rows.append(("breaking", f"operation {name} removed"))
        elif key not in old_ops:
            rows.append(("additive", f"operation {name} added"))
        else:
            (op_was, params_was), (op_now, params_now) = old_ops[key], new_ops[key]
            rows += _parameter_rows(name, params_was, params_now)
            body_was, body_now = op_was.get("requestBody") or {}, op_now.get("requestBody") or {}
            if body_now.get("required") and not body_was.get("required"):
                rows.append(("breaking", f"{name}: request body made required"))
            rows += _content_rows(f"{name}: request body", body_was, body_now)
            resp_was, resp_now = op_was.get("responses") or {}, op_now.get("responses") or {}
            for code in sorted(c for c in resp_was.keys() & resp_now.keys() if str(c).startswith("2")):
                rows += _content_rows(f"{name}: response {code}", resp_was[code] or {}, resp_now[code] or {})
    return rows


def _content_rows(where: str, old: dict, new: dict) -> list:
    """Shape rows of the schemas of the media types in both old and new `content`."""
    old_c, new_c = old.get("content") or {}, new.get("content") or {}
    return [row for media in sorted(old_c.keys() & new_c.keys())
            for row in _shape_rows(f"{where} {media}", (old_c[media] or {}).get("schema") or {},
                                   (new_c[media] or {}).get("schema") or {})]


def _parameter_rows(op: str, old: dict, new: dict) -> list:
    rows = []
    for key in sorted(old.keys() | new.keys(), key=lambda k: (str(k[0]), str(k[1]))):
        was, now = old.get(key), new.get(key)
        req_was, req_now = bool(was and was.get("required")), bool(now and now.get("required"))
        label = f"parameter {key[0]} {key[1]}"
        if req_now and not req_was:
            rows.append(("breaking", f"{op}: required {label} added"))
        elif req_was and now is None:
            rows.append(("breaking", f"{op}: required {label} removed"))
        elif req_was and was.get("schema") != now.get("schema"):
            rows.append(("breaking", f"{op}: required {label} schema changed"))
        elif req_was and not req_now:
            rows.append(("additive", f"{op}: {label} no longer required"))
        elif was is None:
            rows.append(("additive", f"{op}: optional {label} added"))
        elif now is None:
            rows.append(("additive", f"{op}: optional {label} removed"))
    return rows


def _refs(node) -> set:
    """Every `$ref` string anywhere in node."""
    if isinstance(node, dict):
        return {v for k, v in node.items() if k == "$ref" and isinstance(v, str)} | set().union(
            *(_refs(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(_refs(v) for v in node))
    return set()


def _resolve(spec: dict, ref: str):
    node = spec
    for part in ref.removeprefix("#/").split("/"):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _request_refs(spec: dict) -> set:
    """The `$ref`s of every request body and parameter."""
    todo = set()
    for item in (spec.get("paths") or {}).values():
        todo |= _refs(item.get("parameters", []))
        for method in (m for m in item if m in METHODS):
            todo |= _refs([item[method].get("requestBody"), item[method].get("parameters", [])])
    return todo


def _response_refs(spec: dict) -> set:
    """The `$ref`s of every response."""
    return _refs([item[m].get("responses") for item in (spec.get("paths") or {}).values() for m in item
                  if m in METHODS])


def _reachable(spec: dict, todo: set) -> set:
    """Names of the components schemas reachable via `$ref` (transitively) from the refs in todo."""
    seen = set()
    while todo:
        ref = todo.pop()
        if ref in seen:
            continue
        seen.add(ref)
        todo |= _refs(_resolve(spec, ref))
    return {r.removeprefix(SCHEMAS) for r in seen if r.startswith(SCHEMAS)}


def _shape_rows(where: str, old: dict, new: dict) -> list:
    rows = [("breaking", f"{where}: {f} {old.get(f, '-')} -> {new.get(f, '-')}") for f in SHAPE
            if old.get(f) != new.get(f)]
    if isinstance(old.get("items"), dict) and isinstance(new.get("items"), dict):
        rows += _shape_rows(f"{where}[]", old["items"], new["items"])
    return rows


def _schema_rows(old: dict, new: dict, request: set, response: set) -> list:
    old_s = (old.get("components") or {}).get("schemas") or {}
    new_s = (new.get("components") or {}).get("schemas") or {}
    rows = []
    for name in sorted(old_s.keys() | new_s.keys()):
        if name not in new_s:
            rows.append(("breaking", f"schema {name} removed"))
            continue
        if name not in old_s:
            rows.append(("additive", f"schema {name} added"))
            continue
        was, now = old_s[name], new_s[name]
        rows += _shape_rows(name, was, now)
        props_was, props_now = was.get("properties") or {}, now.get("properties") or {}
        req_was, req_now = set(was.get("required", [])), set(now.get("required", []))
        for prop in sorted(props_was.keys() | props_now.keys() | req_was | req_now):
            where = f"{name}.{prop}"
            if prop in req_was and prop not in req_now:
                rows.append(("breaking", f"{where}: removed from required"))
            elif prop in req_now and prop not in req_was:
                rows.append(("breaking", f"{where}: new required property (request)") if name in request
                            else ("additive", f"{where}: new required property (response only)"))
            elif prop not in props_was:
                rows.append(("additive", f"{where}: optional property added"))
            elif prop not in props_now:
                rows.append(("breaking", f"{where}: optional property removed (response)") if name in response
                            else ("additive", f"{where}: optional property removed"))
            if prop in props_was and prop in props_now:
                rows += _shape_rows(where, props_was[prop], props_now[prop])
    return rows
