#!/usr/bin/env python3
"""Generate a deterministic schema map of a Postgres database: <map>.md (token-dense, for agents) and
<map>.json (machine-readable, also holds the alembic revision it was mapped at).

  DATABASE_URI=... python dbmap.py <db name> <path/to/schema.md>

Run it through `.claude/angon/bin/dbmcp map <db>`, which supplies DATABASE_URI from the env files and psycopg.
Everything happens in one read-only transaction over pg_catalog. Prints a short change summary.
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

USER_SCHEMAS = ("n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_toast%%' "
                "AND n.nspname NOT LIKE 'pg\\_temp%%'")
Q_RELATIONS = f"""
SELECT n.nspname, c.relname, c.relkind, c.reltuples::bigint, obj_description(c.oid, 'pg_class')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm') AND {USER_SCHEMAS} AND NOT c.relispartition
"""
Q_COLUMNS = f"""
SELECT n.nspname, c.relname, a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
       pg_get_expr(d.adbin, d.adrelid), col_description(c.oid, a.attnum), a.attidentity, a.attgenerated
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE c.relkind IN ('r', 'p', 'v', 'm') AND a.attnum > 0 AND NOT a.attisdropped AND {USER_SCHEMAS}
  AND NOT c.relispartition
"""
Q_CONSTRAINTS = f"""
SELECT n.nspname, c.relname, con.conname, con.contype,
       ARRAY(SELECT a.attname::text FROM unnest(con.conkey) WITH ORDINALITY k(num, ord)
             JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.num ORDER BY k.ord),
       fn.nspname, fc.relname,
       ARRAY(SELECT a.attname::text FROM unnest(con.confkey) WITH ORDINALITY k(num, ord)
             JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.num ORDER BY k.ord),
       con.confdeltype, pg_get_constraintdef(con.oid)
FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_class fc ON fc.oid = con.confrelid LEFT JOIN pg_namespace fn ON fn.oid = fc.relnamespace
WHERE con.contype IN ('p', 'f', 'u', 'c') AND {USER_SCHEMAS}
"""
Q_INDEXES = f"""
SELECT n.nspname, t.relname, i.relname, ix.indisunique, pg_get_indexdef(ix.indexrelid)
FROM pg_index ix JOIN pg_class i ON i.oid = ix.indexrelid JOIN pg_class t ON t.oid = ix.indrelid
JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE {USER_SCHEMAS} AND NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conindid = ix.indexrelid)
"""
Q_ENUMS = f"""
SELECT n.nspname, t.typname, array_agg(e.enumlabel::text ORDER BY e.enumsortorder)
FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid JOIN pg_namespace n ON n.oid = t.typnamespace
WHERE {USER_SCHEMAS} GROUP BY n.nspname, t.typname
"""
KINDS = {"r": "table", "p": "table", "v": "view", "m": "materialized view"}
ON_DELETE = {"c": "cascade", "n": "set null", "d": "set default", "r": "restrict", "a": None}
SERIAL_RE = re.compile(r"^nextval\('[^']+_seq'::regclass\)$")
INDEX_RE = re.compile(r" USING (\w+) \((.*?)\)(?: INCLUDE \((.*?)\))?(?: WHERE (.*))?$")


def qualify(schema, name):
    return name if schema == "public" else f"{schema}.{name}"


def build_model(db, server_version, revision, relations, columns, constraints, indexes, enums):
    """Turn catalog rows into the JSON model. Pure; sorted, so the output is deterministic."""
    tables = {}
    for schema, name, kind, rows, comment in relations:
        if name == "alembic_version":  # bookkeeping; its revision is in the header
            continue
        tables[qualify(schema, name)] = {
            "kind": KINDS[kind], "rows_estimate": rows if rows is not None and rows >= 0 else None,
            "comment": comment, "columns": [], "primary_key": [], "foreign_keys": [], "unique": [],
            "checks": [], "indexes": []}
    for schema, rel, num, name, typ, notnull, default, comment, identity, generated in sorted(columns, key=lambda r: (r[0], r[1], r[2])):
        t = tables.get(qualify(schema, rel))
        if t is None:
            continue
        col = {"name": name, "type": typ, "nullable": not notnull, "default": default, "comment": comment}
        if identity:
            col["default"] = "identity"
        elif default and SERIAL_RE.match(default):
            col["default"] = "serial"
        if generated:
            col["generated"] = default
            col["default"] = None
        t["columns"].append(col)
    for schema, rel, cname, ctype, cols, fschema, frel, fcols, deltype, definition in constraints:
        t = tables.get(qualify(schema, rel))
        if t is None:
            continue
        if ctype == "p":
            t["primary_key"] = list(cols)
        elif ctype == "u":
            t["unique"].append(list(cols))
        elif ctype == "c":
            t["checks"].append(definition)
        elif ctype == "f":
            t["foreign_keys"].append({"columns": list(cols), "ref_table": qualify(fschema, frel),
                                      "ref_columns": list(fcols), "on_delete": ON_DELETE.get(deltype)})
    for schema, rel, iname, unique, definition in indexes:
        t = tables.get(qualify(schema, rel))
        if t is None:
            continue
        m = INDEX_RE.search(definition)
        idx = {"name": iname, "unique": unique}
        if m:
            idx.update(method=m.group(1), columns=m.group(2), include=m.group(3), where=m.group(4))
        else:
            idx["definition"] = definition
        t["indexes"].append(idx)
    for t in tables.values():
        t["unique"].sort()
        t["checks"].sort()
        t["foreign_keys"].sort(key=lambda f: f["columns"])
        t["indexes"].sort(key=lambda i: i["name"])
    return {
        "database": db, "engine": "postgres", "server_version": server_version,
        "alembic_revision": revision, "mapped_at": dt.datetime.now().isoformat(timespec="seconds"),
        "tables": dict(sorted(tables.items())),
        "enums": {qualify(s, n): list(labels) for s, n, labels in sorted(enums)},
    }


def column_line(col, t):
    parts = [f"- {col['name']} {col['type']}"]
    if not col["nullable"]:
        parts.append("!")
    if col.get("generated"):
        parts.append(f"generated({col['generated']})")
    elif col["default"]:
        parts.append(f"={col['default']}")
    if col["name"] in t["primary_key"] and len(t["primary_key"]) == 1:
        parts.append("PK")
    for fk in t["foreign_keys"]:
        if fk["columns"] == [col["name"]]:
            ref = f"→ {fk['ref_table']}.{fk['ref_columns'][0]}"
            parts.append(ref + (f" (on delete {fk['on_delete']})" if fk["on_delete"] else ""))
    if [col["name"]] in t["unique"]:
        parts.append("UQ")
    if col["comment"]:
        parts.append(f"— {col['comment']}")
    return " ".join(parts)


def render_md(model, map_rel):
    rev = model["alembic_revision"]
    out = [f"# DB schema — {model['database']} (postgres {model['server_version']})", "",
           f"> GENERATED by dbmap.py at {model['mapped_at']} · alembic revision: "
           f"{'`' + rev + '`' if rev else 'none'} · regenerate with `/angon-update-db-map {model['database']}`, "
           f"never edit by hand. Machine-readable: `{map_rel[:-3]}.json`.",
           "> Notation: `name type` · `!` NOT NULL · `=default` · PK · UQ · `→ table.col` FK · ~rows (estimate). "
           "Tables outside `public` are schema-qualified.", ""]
    if model["enums"]:
        out.append("## Enums")
        out += [f"- {name}: {', '.join(labels)}" for name, labels in model["enums"].items()]
        out.append("")
    for name, t in model["tables"].items():
        rows = "" if t["kind"] != "table" else (f" ~{t['rows_estimate']} rows" if t["rows_estimate"] is not None else " ~? rows")
        kind = "" if t["kind"] == "table" else f" ({t['kind']})"
        out.append(f"## {name}{kind}{rows}" + (f" — {t['comment']}" if t["comment"] else ""))
        out += [column_line(c, t) for c in t["columns"]]
        extra = []
        if len(t["primary_key"]) > 1:
            extra.append(f"PK ({', '.join(t['primary_key'])})")
        extra += [f"UQ ({', '.join(u)})" for u in t["unique"] if len(u) > 1]
        extra += [f"FK ({', '.join(f['columns'])}) → {f['ref_table']} ({', '.join(f['ref_columns'])})"
                  + (f" on delete {f['on_delete']}" if f["on_delete"] else "")
                  for f in t["foreign_keys"] if len(f["columns"]) > 1]
        extra += t["checks"]
        for i in t["indexes"]:
            if "definition" in i:
                extra.append(f"IDX {i['definition']}")
            else:
                extra.append(f"{'UQ ' if i['unique'] else ''}IDX {i['name']} {i['method']} ({i['columns']})"
                             + (f" INCLUDE ({i['include']})" if i["include"] else "")
                             + (f" WHERE {i['where']}" if i["where"] else ""))
        if extra:
            out.append("  " + " · ".join(extra))
        out.append("")
    if not model["tables"]:
        out.append("_No tables yet._")
    return "\n".join(out).rstrip() + "\n"


def diff_summary(old, new):
    if old is None:
        return f"first map: {len(new['tables'])} tables/views, {len(new['enums'])} enums"
    ot, nt = old.get("tables", {}), new["tables"]
    lines = []
    added, removed = sorted(set(nt) - set(ot)), sorted(set(ot) - set(nt))
    if added:
        lines.append(f"added: {', '.join(added)}")
    if removed:
        lines.append(f"removed: {', '.join(removed)}")
    for name in sorted(set(nt) & set(ot)):
        oc = {c["name"]: c for c in ot[name]["columns"]}
        nc = {c["name"]: c for c in nt[name]["columns"]}
        changes = [f"+{c}" for c in nc if c not in oc] + [f"-{c}" for c in oc if c not in nc]
        changes += [f"~{c} ({oc[c]['type']}→{nc[c]['type']})" for c in nc if c in oc and oc[c]["type"] != nc[c]["type"]]
        changes += [f"~{c} (nullable→{'yes' if nc[c]['nullable'] else 'no'})" for c in nc
                    if c in oc and oc[c]["nullable"] != nc[c]["nullable"]]
        for key in ("foreign_keys", "indexes", "unique", "checks", "primary_key"):
            if ot[name].get(key) != nt[name].get(key):
                changes.append(f"{key} changed")
        if changes:
            lines.append(f"{name}: {', '.join(changes)}")
    if old.get("enums") != new["enums"]:
        lines.append("enums changed")
    if old.get("alembic_revision") != new["alembic_revision"]:
        lines.append(f"alembic revision: {old.get('alembic_revision')} → {new['alembic_revision']}")
    return "\n".join(lines) or "no schema changes"


def fetch(uri):
    import psycopg  # provided by `uv run --with psycopg[binary]` (see dbmcp map)

    with psycopg.connect(uri, connect_timeout=10) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute("SHOW server_version")
            version = cur.fetchone()[0].split()[0]
            cur.execute("SELECT to_regclass('alembic_version') IS NOT NULL")
            revision = None
            if cur.fetchone()[0]:
                cur.execute("SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version")
                revision = cur.fetchone()[0]
            rows = []
            for q in (Q_RELATIONS, Q_COLUMNS, Q_CONSTRAINTS, Q_INDEXES, Q_ENUMS):
                cur.execute(q)
                rows.append(cur.fetchall())
    return version, revision, rows


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    db, md_path = argv[0], Path(argv[1])
    uri = os.environ.get("DATABASE_URI")
    if not uri:
        print("dbmap: DATABASE_URI is not set — run through `.claude/angon/bin/dbmcp map <db>`", file=sys.stderr)
        return 2
    try:
        version, revision, rows = fetch(uri)
    except Exception as exc:  # never echo the URI; psycopg errors do not include the password
        print(f"dbmap: cannot read the catalog of '{db}': {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    model = build_model(db, version, revision, *rows)
    json_path = md_path.with_suffix(".json")
    old = None
    if json_path.exists():
        try:
            old = json.loads(json_path.read_text())
        except ValueError:
            pass
    md_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        map_rel = str(md_path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        map_rel = str(md_path)
    md_path.write_text(render_md(model, map_rel))
    json_path.write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n")
    print(f"{map_rel}: {len(model['tables'])} tables/views, alembic revision {revision or 'none'}")
    print(diff_summary(old, model))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
