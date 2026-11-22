#!/usr/bin/env python3
"""Deterministic code index of the project's repos (map variant (c)): symbols from code, contract edges from the
registry, queried instead of reading a map.

  code_index.py build [--project-dir D] [--out FILE]      write the index (default docs/index/code-index.json)
  code_index.py query ["<words>"] [--repo R]... [--kind K]... [--name REGEX] [--names-only] [--budget N]
                                                           best hits, one line each: symbol  kind  repo/file:line — first
                                                           doc line; without words: every filtered hit by repo/file/line
  code_index.py explain <symbol>                           one symbol (`name`, `Class.method`, `repo:name`), its full
                                                           docstring and its direct neighbours: members, imports,
                                                           importers, contract edges, matching fetch calls / operations

Exit codes: 0 ok, 1 error (no index, bad config), 3 ambiguous symbol (candidates listed), 4 no match.
Stdlib only. Python is read with `ast`; TS/JS with a small regex pass; files are the repo's tracked files.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

_HERE = Path(os.path.abspath(__file__))
_LIB = _HERE.parents[1] / "lib"  # instance: .claude/angon/lib; checkout: the tooling root
sys.path.insert(0, str(_LIB if _LIB.is_dir() else _HERE.parents[3]))
from angon.contracts.openapi import operations  # noqa: E402
from angon.contracts.registry import ContractError, load  # noqa: E402

CONFIG_REL = Path(".claude/angon.config.json")
INDEX_REL = "docs/index/code-index.json"
VERSION = 2
SKIP_DIRS = {".git", ".claude", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox",
             ".mypy_cache", ".pytest_cache", "angon_tooling", "graphify-out"}
PY = (".py",)
SCRIPT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
BUDGET = 30


def repo_files(repo_path: Path) -> list:
    """Relative POSIX paths of the files to index: git-tracked files (os.walk when not a git repo), without any
    path part in SKIP_DIRS; sorted."""
    proc = subprocess.run(["git", "-C", str(repo_path), "ls-files", "-z"], capture_output=True, text=True)
    if proc.returncode == 0:
        names = [n for n in proc.stdout.split("\0") if n]
    else:
        names = [str(PurePosixPath(Path(d, f).relative_to(repo_path)))
                 for d, dirs, files in os.walk(repo_path) for f in files]
    return sorted(n for n in names
                  if not SKIP_DIRS.intersection(PurePosixPath(n).parts) and (repo_path / n).is_file())


def _doc(doc):
    return doc.strip() if doc else ""


def _first_line(doc):
    return doc.strip().splitlines()[0].strip() if doc and doc.strip() else ""


def _module_name(rel):
    parts = list(PurePosixPath(rel).with_suffix("").parts)
    if parts and parts[-1] == "__init__" and len(parts) > 1:
        parts.pop()
    return ".".join(parts)


def _signature(node):
    sig = f"{node.name}({ast.unparse(node.args)})"
    return sig + (f" -> {ast.unparse(node.returns)}" if node.returns else "")


CONSTANT = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _py_symbols(body, prefix, in_class):
    out = []
    for node in body:
        if isinstance(node, ast.ClassDef):
            name = prefix + node.name
            out.append({"name": name, "kind": "class", "line": node.lineno,
                        "doc": _doc(ast.get_docstring(node))})
            out += _py_symbols(node.body, name + ".", True)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append({"name": prefix + node.name, "kind": "method" if in_class else "function",
                        "line": node.lineno, "doc": _doc(ast.get_docstring(node)),
                        "signature": _signature(node)})
        elif not in_class and isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and CONSTANT.match(t.id):
                    out.append({"name": t.id, "kind": "constant", "line": node.lineno, "doc": ""})
    return out


def python_entry(rel: str, text: str) -> dict:
    """{lang, imports, symbols} of one Python file: the module (docstring), classes, functions and methods
    (signature, docstring), UPPER_CASE module constants; imports as dotted names
    (`from a import b` -> `a.b`). A file that does not parse yields the module symbol only."""
    module = {"name": _module_name(rel), "kind": "module", "line": 1, "doc": ""}
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {"lang": "python", "imports": [], "symbols": [module]}
    module["doc"] = _doc(ast.get_docstring(tree))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            imports.update(f"{base}.{a.name}" if node.module else f"{base}{a.name}" for a in node.names)
    return {"lang": "python", "imports": sorted(imports), "symbols": [module, *_py_symbols(tree.body, "", False)]}


IDENT = r"[A-Za-z_$][\w$]*"
EXPORT_FN = re.compile(rf"^\s*export\s+(?:default\s+)?(?:async\s+)?function\s*\*?\s*({IDENT})\s*(\([^)]*\))?")
EXPORT_DECL = re.compile(rf"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?"
                         rf"(class|interface|type|enum|const|let|var)\s+({IDENT})")
ANY_FN = re.compile(rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*({IDENT})"
                    rf"|^\s*(?:export\s+)?(?:const|let|var)\s+({IDENT})\s*=\s*(?:async\s*)?(?:\(|function|{IDENT}\s*=>)")
IMPORT = re.compile(r"""^\s*(?:import|export)\s+(?:type\s+)?(?:[\w*{}\s,$]+\s+from\s+)?['"]([^'"]+)['"]""")
REQUIRE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
FETCH = re.compile(r"""\bfetch\(\s*(`[^`]*`|'[^']*'|"[^"]*")""")
METHOD = re.compile(r"""\bmethod\s*:\s*['"`](\w+)['"`]""")


def _comment_above(lines, i):
    """The `/* ... */` block or the consecutive `//` lines right above lines[i], markers stripped ("" when none)."""
    j = i - 1
    if j >= 0 and lines[j].strip().endswith("*/"):
        while j > 0 and not lines[j].strip().startswith("/*"):
            j -= 1
        block = [re.sub(r"^/\*+|\*+/$|^\*", "", l.strip()).strip() for l in lines[j:i]]
    else:
        while j >= 0 and lines[j].strip().startswith("//"):
            j -= 1
        block = [l.strip().lstrip("/").strip() for l in lines[j + 1:i]]
    return "\n".join(block).strip()


def script_entry(rel: str, text: str) -> dict:
    """{lang, imports, symbols, fetch} of one TS/JS file: exported functions/classes/types/interfaces/consts/enums
    (doc = the comment block right above), imported module specifiers, `fetch(` calls with a literal URL
    ({url, method, line, in})."""
    lines = text.splitlines()
    symbols, imports, fetch, current = [], set(), [], None
    for n, line in enumerate(lines, 1):
        m = ANY_FN.match(line)
        if m:
            current = m.group(1) or m.group(2)
        if m := EXPORT_FN.match(line):
            symbols.append({"name": m.group(1), "kind": "function", "line": n, "doc": _comment_above(lines, n - 1),
                            "signature": m.group(1) + (m.group(2) or "(...)")})
        elif m := EXPORT_DECL.match(line):
            kind = {"let": "variable", "var": "variable"}.get(m.group(1), m.group(1))
            symbols.append({"name": m.group(2), "kind": kind, "line": n, "doc": _comment_above(lines, n - 1)})
        if m := IMPORT.match(line):
            imports.add(m.group(1))
        imports.update(REQUIRE.findall(line))
        for f in FETCH.finditer(line):
            method = METHOD.search(line)
            fetch.append({"url": f.group(1)[1:-1], "method": method.group(1).upper() if method else "GET",
                          "line": n, "in": current})
    lang = "ts" if PurePosixPath(rel).suffix in (".ts", ".tsx") else "js"
    return {"lang": lang, "imports": sorted(imports), "symbols": symbols, "fetch": fetch}


def _repo_path(cfg, name):
    entry = next(r for r in cfg["repos"] if r["name"] == name)
    return entry.get("path", name)


def _op_line(text, path, method):
    """1-based line of `method` under the `"path":` key of an OpenAPI JSON text (None when not found)."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip().startswith(json.dumps(path) + ":")), None)
    if start is None:
        return None
    key = json.dumps(method) + ":"
    return next((i + 1 for i in range(start, len(lines)) if lines[i].strip().startswith(key)), start + 1)


def contract_entries(project_dir: Path, cfg: dict) -> list:
    """The registry's contracts: {id, type, provider, source, consumers [{repo, copy}], operations [{method, path,
    operation, line}]} (operations only for openapi, read from the provider's working tree)."""
    out = []
    for c in sorted(load(cfg).values(), key=lambda c: c.id):
        ops = []
        src = project_dir / _repo_path(cfg, c.provider) / c.source if c.source else None
        if c.type == "openapi" and src and src.is_file():
            text = src.read_text(errors="replace")
            try:
                spec = json.loads(text)
            except ValueError:
                spec = {}
            ops = [{"method": o["method"], "path": o["path"], "operation": o["operation"],
                    "line": _op_line(text, o["path"], o["method"])} for o in operations(spec)]
        out.append({"id": c.id, "type": c.type, "provider": c.provider, "source": c.source,
                    "consumers": sorted(({"repo": x.repo, "copy": x.copy} for x in c.consumers),
                                        key=lambda x: (x["repo"], x["copy"] or "")),
                    "operations": ops})
    return out


def _git_head(path):
    proc = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def read_config(project_dir: Path) -> dict:
    try:
        return json.loads((project_dir / CONFIG_REL).read_text())
    except (OSError, ValueError) as exc:
        raise ContractError(f"cannot read {CONFIG_REL}: {exc}")


def build(project_dir: Path) -> dict:
    """The whole index of project_dir: {version, repos {name: {path, head, files}}, contracts}."""
    cfg = read_config(project_dir)
    repos = {}
    for r in cfg.get("repos", []):
        rel = r.get("path", r["name"])
        path = project_dir / rel
        entry = {"path": rel, "head": None, "files": {}}
        if r.get("alias") and r["alias"] != r["name"]:
            entry["alias"] = r["alias"]
        if path.is_dir():
            entry["head"] = _git_head(path)
            for f in repo_files(path):
                suffix = PurePosixPath(f).suffix
                if suffix in PY:
                    entry["files"][f] = python_entry(f, (path / f).read_text(errors="replace"))
                elif suffix in SCRIPT:
                    entry["files"][f] = script_entry(f, (path / f).read_text(errors="replace"))
                else:
                    entry["files"][f] = {"lang": "other"}
        repos[r["name"]] = entry
    return {"version": VERSION, "repos": repos, "contracts": contract_entries(project_dir, cfg)}


def dumps(index: dict) -> str:
    """Deterministic JSON text of the index (sorted keys, trailing newline)."""
    return json.dumps(index, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


# --- reading the index -------------------------------------------------------------------------------------------

def rows(index: dict) -> list:
    """Every queryable entry as a flat dict: symbols, fetch calls, non-code files, contracts and operations."""
    out = []
    for repo, r in sorted(index["repos"].items()):
        base = {"repo": repo, "rpath": r["path"], "alias": r.get("alias")}
        for f, e in sorted(r["files"].items()):
            if e["lang"] == "other":
                out.append({**base, "name": f, "kind": "file", "file": f, "line": None, "doc": ""})
                continue
            out += [{**base, **s, "file": f, "lang": e["lang"]} for s in e["symbols"]]
            out += [{**base, "name": f"fetch {x['url']}", "kind": "fetch", "file": f, "line": x["line"],
                     "doc": f"{x['method']} in {x['in']}" if x["in"] else x["method"], **x} for x in e.get("fetch", [])]
    for c in index["contracts"]:
        r = index["repos"].get(c["provider"], {"path": c["provider"]})
        base = {"repo": c["provider"], "rpath": r["path"], "alias": r.get("alias"), "file": c["source"],
                "contract": c["id"]}
        targets = ", ".join(x["repo"] for x in c["consumers"]) or "-"
        out.append({**base, "name": c["id"], "kind": "contract", "line": None,
                    "doc": f"{c['type']} {c['provider']} -> {targets}"})
        out += [{**base, "name": o["operation"] or f"{o['method'].upper()} {o['path']}", "kind": "operation",
                 "line": o["line"], "doc": f"{o['method'].upper()} {o['path']} (contract {c['id']})",
                 "method": o["method"].upper(), "path": o["path"]} for o in c["operations"]]
    return out


def _loc(row):
    return row["rpath"] + (f"/{row['file']}" if row.get("file") else "") + (f":{row['line']}" if row.get("line") else "")


def line_of(row) -> str:
    label = row.get("signature") or row["name"]
    doc = _first_line(row.get("doc"))
    return f"{label}  {row['kind']}  {_loc(row)}" + (f"  — {doc}" if doc else "")


def tokens(text: str) -> set:
    out = set()
    for part in re.split(r"[^A-Za-z0-9]+", text or ""):
        if part:
            out.add(part.lower())
            out.update(w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", part))
    return out


def query(index: dict, words: str = "", budget: int = BUDGET, repos=(), kinds=(), name=None,
          names_only=False) -> tuple:
    """(lines, exit code) of the best hits for words, kept when they pass the filters (repo name or alias, kind,
    case-insensitive regex searched in the name); without words every filtered row, by repo/file/line. 4 when
    nothing matches."""
    wanted = sorted(tokens(words))
    pattern = re.compile(name, re.IGNORECASE) if name else None
    scored = []
    for row in rows(index):
        if (repos and not {row["repo"], row.get("alias")} & set(repos)) or (kinds and row["kind"] not in kinds) \
                or (pattern and not pattern.search(row["name"])):
            continue
        names = tokens(row["name"])
        hay = " ".join(str(row.get(k) or "") for k in ("name", "signature", "kind", "file", "doc", "url")).lower()
        score = sum(3 if w in names else 1 if w in hay else 0 for w in wanted)
        if score or not wanted:
            scored.append((-score, row["repo"], row.get("file") or "", row.get("line") or 0, row["name"], row))
    if not scored:
        return [f"no match for {words!r} with these filters (try other words or filters, or code_index.py build "
                "when the code changed)"], 4
    scored.sort(key=lambda s: s[:5])
    show = (lambda r: f"{r['name']}  {r['kind']}  {_loc(r)}") if names_only else line_of
    lines = [show(s[-1]) for s in scored[:budget]]
    if len(scored) > budget:
        lines.append(f"... truncated, {len(scored) - budget} more (narrow the query or raise --budget)")
    return lines, 0


def _norm_url(url):
    return re.sub(r"\$\{[^}]*\}|\{[^}]*\}", "{}", url).split("?")[0].rstrip("/")


def _calls(fetch_row, op_row):
    url, path = _norm_url(fetch_row["url"]), _norm_url(op_row["path"])
    return fetch_row["method"] == op_row["method"] and bool(path) and (url == path or url.endswith(path))


def _py_import_target(file, imp):
    """An import of a Python file, resolved to an absolute dotted name (relative imports against its package)."""
    if not imp.startswith("."):
        return imp
    level = len(imp) - len(imp.lstrip("."))
    package = _module_name(file).split(".")[:-1]
    package = package[:len(package) - (level - 1)] if level > 1 else package
    return ".".join([*package, imp.lstrip(".")]).strip(".")


def _script_stem(file):
    p = str(PurePosixPath(file))
    for ext in (".d.ts", *SCRIPT):
        if p.endswith(ext):
            p = p[: -len(ext)]
            break
    return p[: -len("/index")] if p.endswith("/index") else p


def _script_import_target(file, imp):
    return os.path.normpath(str(PurePosixPath(file).parent / imp)) if imp.startswith(".") else None


def importers(index, row) -> list:
    """`repo/file` of the files in the row's repo that import it (Python: module or module.symbol; TS/JS: the file)."""
    files = index["repos"][row["repo"]]["files"]
    out = []
    if row.get("lang") == "python":
        module = _module_name(row["file"])
        target = module if row["kind"] == "module" else f"{module}.{row['name'].split('.')[0]}"
        for f, e in files.items():
            if f != row["file"] and e["lang"] == "python":
                hits = {_py_import_target(f, i) for i in e["imports"]}
                if target in hits or (row["kind"] == "module" and any(h.startswith(module + ".") for h in hits)):
                    out.append(f)
    elif row.get("lang") in ("ts", "js"):
        stem = _script_stem(row["file"])
        out = [f for f, e in files.items()
               if f != row["file"] and e["lang"] in ("ts", "js")
               and stem in {_script_import_target(f, i) for i in e["imports"]}]
    return [f"{row['rpath']}/{f}" for f in sorted(out)]


def _contract_line(index, cid):
    c = next(c for c in index["contracts"] if c["id"] == cid)
    path = lambda repo: index["repos"].get(repo, {"path": repo})["path"]
    copies = ", ".join(path(x["repo"]) + (f"/{x['copy']}" if x["copy"] else "") for x in c["consumers"]) or "-"
    return f"contract {cid}: {path(c['provider'])}" + (f"/{c['source']}" if c["source"] else "") + f" -> {copies}"


def _file_contracts(index, repo, file):
    return [c["id"] for c in index["contracts"]
            if (c["provider"] == repo and c["source"] == file)
            or any(x["repo"] == repo and x["copy"] == file for x in c["consumers"])]


def _resolve(index, all_rows, symbol):
    repo_filter, name = None, symbol
    head, sep, tail = symbol.partition(":")
    if sep and any(head in (repo, r["path"], r.get("alias")) for repo, r in index["repos"].items()):
        repo_filter, name = head, tail
    out = []
    for row in all_rows:
        if row["kind"] == "fetch":
            continue
        if repo_filter and repo_filter not in (row["repo"], row["rpath"], row.get("alias")):
            continue
        is_file = row["kind"] in ("module", "file") and f"{row['rpath']}/{row['file']}" == name
        if row["name"] == name or row["name"].endswith("." + name) or is_file:
            out.append(row)
    return out


def explain(index: dict, symbol: str) -> tuple:
    """(lines, exit code) of one symbol and its direct neighbours; 3 ambiguous, 4 no match."""
    all_rows = rows(index)
    found = _resolve(index, all_rows, symbol)
    if not found:
        return [f"no match for {symbol!r} (try code_index.py query)"], 4
    if len(found) > 1:
        return [f"ambiguous: {len(found)} candidates for {symbol!r} (use repo:name or Class.name)",
                *(f"  {line_of(r)}" for r in found)], 3
    (row,) = found
    lines = [line_of(row)]
    if "\n" in row.get("doc", ""):
        lines += [f"    {l}" if l else "" for l in row["doc"].splitlines()]
    same_file = [r for r in all_rows if r["repo"] == row["repo"] and r.get("file") == row.get("file")
                 and r is not row and r["kind"] not in ("contract", "operation")]
    if row["kind"] in ("contract", "operation"):
        lines.append(_contract_line(index, row["contract"]))
        if row["kind"] == "contract":
            lines += [f"operation: {line_of(r)}" for r in all_rows
                      if r["kind"] == "operation" and r["contract"] == row["contract"]]
        else:
            lines += [f"called by: {line_of(r)}" for r in all_rows if r["kind"] == "fetch" and _calls(r, row)]
        return lines, 0
    if row["kind"] in ("module", "file"):
        lines += [f"defines: {line_of(r)}" for r in same_file if r["kind"] != "fetch"]
        entry = index["repos"][row["repo"]]["files"][row["file"]]
        lines += [f"imports: {i}" for i in entry.get("imports", [])]
    else:
        module = next((r for r in same_file if r["kind"] == "module"), None)
        if module:
            lines.append(f"in: {line_of(module)}")
        lines += [f"member: {line_of(r)}" for r in same_file if r["name"].startswith(row["name"] + ".")]
        ops = [r for r in all_rows if r["kind"] == "operation"]
        for f in same_file:
            if f["kind"] == "fetch" and f.get("in") == row["name"]:
                lines.append(f"fetch: {line_of(f)}")
                lines += [f"calls: {line_of(o)}" for o in ops if _calls(f, o)]
    lines += [f"imported by: {f}" for f in importers(index, row)]
    lines += [_contract_line(index, cid) for cid in _file_contracts(index, row["repo"], row.get("file"))]
    return lines, 0


def stale(project_dir: Path, index: dict) -> list:
    """One line per repo whose HEAD differs from the sha recorded in the index."""
    out = []
    for name, r in sorted(index["repos"].items()):
        now = _git_head(project_dir / r["path"]) if r["head"] else None
        if r["head"] and now != r["head"]:
            out.append(f"code_index: index is stale for {name} (index {r['head'][:7]}, HEAD {(now or '-')[:7]}): "
                       "run code_index.py build")
    return out


def _regex(text):
    try:
        re.compile(text)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"bad regex {text!r}: {exc}")
    return text


def main(argv=None, project_dir=None) -> int:
    ap = argparse.ArgumentParser(prog="code_index", description="deterministic code index: build, query, explain")
    ap.add_argument("--project-dir", default=str(project_dir or Path.cwd()))
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help=f"write the index (default {INDEX_REL})")
    b.add_argument("--out", help="output file")
    q = sub.add_parser("query", help="best hits for some words and/or filters, one line each")
    q.add_argument("words", nargs="?", default="", help="words to score (optional when a filter is given)")
    q.add_argument("--repo", action="append", default=[], help="only this repo (name or alias); repeatable")
    q.add_argument("--kind", action="append", default=[],
                   help="only this kind (function, method, class, constant, module, file, fetch, contract, "
                        "operation; TS/JS: type, interface, enum, const, variable); repeatable")
    q.add_argument("--name", type=_regex, help="only names matching this regex (case-insensitive, e.g. 'create|update')")
    q.add_argument("--names-only", action="store_true", help="print `name  kind  repo/file:line` only")
    q.add_argument("--budget", type=int, default=BUDGET, help=f"max hit lines (default {BUDGET})")
    e = sub.add_parser("explain", help="one symbol, its full docstring and its direct neighbours")
    e.add_argument("symbol")
    args = ap.parse_args(argv)
    if args.cmd == "query" and not (args.words.strip() or args.repo or args.kind or args.name):
        print(f"code_index: error: query needs words or a filter (--repo, --kind, --name)\n{q.format_usage()}",
              end="", file=sys.stderr)
        return 1
    root = Path(args.project_dir).resolve()
    try:
        if args.cmd == "build":
            index = build(root)
            out = Path(args.out) if args.out else root / INDEX_REL
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(dumps(index))
            files = [e for r in index["repos"].values() for e in r["files"].values()]
            print(f"code index: {len(index['repos'])} repos, {len(files)} files, "
                  f"{sum(len(e.get('symbols', [])) for e in files)} symbols, {len(index['contracts'])} contracts "
                  f"-> {out}")
            return 0
        path = root / INDEX_REL
        if not path.is_file():
            raise ContractError(f"no index at {INDEX_REL} (run code_index.py build)")
        index = json.loads(path.read_text())
        if index.get("version") != VERSION:
            raise ContractError(f"index version {index.get('version')}, this code_index.py reads {VERSION}: "
                                "rebuild (code_index.py build)")
    except ContractError as exc:
        print(f"code_index: error: {exc}", file=sys.stderr)
        return 1
    for line in stale(root, index):
        print(line, file=sys.stderr)
    if args.cmd == "query":
        lines, code = query(index, args.words, args.budget, args.repo, args.kind, args.name, args.names_only)
    else:
        lines, code = explain(index, args.symbol)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    # .claude/angon/bin/code_index.py -> project_dir
    sys.exit(main(project_dir=_HERE.parents[3]))
