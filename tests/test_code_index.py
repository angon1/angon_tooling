"""code_index.py (components/maps/bin): deterministic code index, query and explain (map variant (c), task #0090)."""
import importlib.util
import json
import re
import shutil
import sys

import pytest

from conftest import TOOLING, run

SCRIPT = TOOLING / "components/maps/bin/code_index.py"
spec = importlib.util.spec_from_file_location("code_index", SCRIPT)
ci = importlib.util.module_from_spec(spec)
_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ inside components/ (shipped tree)
spec.loader.exec_module(ci)
sys.dont_write_bytecode = _bytecode

GIT_ENV = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+0000",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

PY_APP = '''"""Shop API: routes and handlers."""
import json
from dataclasses import dataclass
from .util import helper

ITEMS = []
_private = 1


@dataclass
class Response:
    """One HTTP response.

    More text.
    """
    status: int

    def render(self, indent: int = 2) -> str:
        """Render as JSON."""
        return json.dumps(self.status, indent=indent)


def handle(method, path, body=None):
    """Dispatch one request."""
    return Response(200)
'''

PY_EXPORT = '''"""Write openapi.json."""
from app import handle, ITEMS


def build():
    return handle("get", "/items")
'''

OPENAPI = json.dumps({"openapi": "3.0.0", "paths": {
    "/items": {"get": {"operationId": "list_items", "responses": {"200": {}}},
               "post": {"operationId": "create_item", "responses": {"201": {}}}},
    "/items/{id}": {"get": {"operationId": "get_item", "responses": {"200": {}}}}}}, indent=2) + "\n"

TS_CLIENT = '''import type { Item, NewItem } from "./api/schema";
import axios from 'axios';

// List all items.
export async function listItems(base: string): Promise<Item[]> {
  return (await fetch(`${base}/items`)).json();
}

export async function createItem(base: string, body: NewItem): Promise<Item> {
  const res = await fetch(`${base}/items`, { method: "POST", body: JSON.stringify(body) });
  return res.json();
}

function local() { return fetch(url); }
'''

TS_SCHEMA = '''// Generated.
export type Item = { id: number; };
export interface Operations { list_items: () => Item[]; }
export const VERSION = "1";
'''


TS_DOCS = '''/**
 * Get one item.
 *
 * Throws on 404.
 */
export function getItem(id: number) { return id; }

// Item URL.
// Relative to base.
export const itemUrl = (id: number) => `/items/${id}`;

/* plain */
export class Store {}
'''


def commit(repo, files):
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        run(["git", "init", "-q", "-b", "main", str(repo)])
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    run(["git", "-C", str(repo), "add", "-A"])
    run(["git", "-C", str(repo), "commit", "-qm", "c"], env=GIT_ENV)


def make_project(root):
    """Two repos (api: python + openapi.json, web: TS + a copy of the contract) and a config with a contract."""
    commit(root / "api", {"app.py": PY_APP, "export_openapi.py": PY_EXPORT, "util.py": "def helper():\n    pass\n",
                          "openapi.json": OPENAPI, "node_modules/x/index.js": "export function junk() {}\n"})
    commit(root / "web", {"src/client.ts": TS_CLIENT, "src/api/schema.d.ts": TS_SCHEMA,
                          "openapi/api.openapi.json": OPENAPI, "README.md": "# web\n"})
    (root / "api/untracked.py").write_text("def nope():\n    pass\n")
    cfg = {"schema_version": 2, "project_name": "demo", "modules": ["core"],
           "repos": [{"name": "api", "alias": "a", "path": "api"}, {"name": "web", "path": "web"}],
           "contracts": {"items": {"type": "openapi", "provider": "a", "source": "openapi.json",
                                   "consumers": [{"repo": "web", "copy": "openapi/api.openapi.json"}]}}}
    (root / ".claude").mkdir(parents=True)
    (root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    return root


def cli(root, *args):
    return run([sys.executable, str(SCRIPT), "--project-dir", str(root), *args], check=False)


@pytest.fixture
def project(tmp_path):
    root = make_project(tmp_path / "p")
    assert cli(root, "build").returncode == 0
    return root


def index_of(root):
    return json.loads((root / ci.INDEX_REL).read_text())


# --- extraction --------------------------------------------------------------------------------------------------

def test_python_symbols_signatures_docs_and_imports():
    e = ci.python_entry("pkg/app.py", PY_APP)
    by = {s["name"]: s for s in e["symbols"]}
    assert e["lang"] == "python"
    assert by["pkg.app"] == {"name": "pkg.app", "kind": "module", "line": 1, "doc": "Shop API: routes and handlers."}
    assert by["Response"]["kind"] == "class" and by["Response"]["doc"] == "One HTTP response.\n\nMore text."
    assert by["Response"]["line"] == 11
    assert by["Response.render"]["kind"] == "method"
    assert by["Response.render"]["signature"] == "render(self, indent: int=2) -> str"
    assert by["handle"] == {"name": "handle", "kind": "function", "line": 23, "doc": "Dispatch one request.",
                            "signature": "handle(method, path, body=None)"}
    assert by["ITEMS"]["kind"] == "constant" and "_private" not in by
    assert e["imports"] == [".util.helper", "dataclasses.dataclass", "json"]


def test_python_that_does_not_parse_keeps_the_module():
    e = ci.python_entry("bad.py", "def (:\n")
    assert [s["kind"] for s in e["symbols"]] == ["module"] and e["imports"] == []


def test_script_exports_imports_and_fetch_calls():
    e = ci.script_entry("src/client.ts", TS_CLIENT)
    assert e["lang"] == "ts"
    assert e["imports"] == ["./api/schema", "axios"]
    by = {s["name"]: s for s in e["symbols"]}
    assert set(by) == {"listItems", "createItem"}  # `local` is not exported
    assert by["listItems"] == {"name": "listItems", "kind": "function", "line": 5, "doc": "List all items.",
                               "signature": "listItems(base: string)"}
    assert e["fetch"] == [{"url": "${base}/items", "method": "GET", "line": 6, "in": "listItems"},
                          {"url": "${base}/items", "method": "POST", "line": 10, "in": "createItem"}]
    kinds = {s["name"]: s["kind"] for s in ci.script_entry("s.d.ts", TS_SCHEMA)["symbols"]}
    assert kinds == {"Item": "type", "Operations": "interface", "VERSION": "const"}


def test_script_doc_is_the_whole_comment_block_above():
    by = {s["name"]: s["doc"] for s in ci.script_entry("src/docs.ts", TS_DOCS)["symbols"]}
    assert by == {"getItem": "Get one item.\n\nThrows on 404.", "itemUrl": "Item URL.\nRelative to base.",
                  "Store": "plain"}


# --- build -------------------------------------------------------------------------------------------------------

def test_same_code_gives_a_byte_identical_index_anywhere(tmp_path):
    a = make_project(tmp_path / "a")
    b = make_project(tmp_path / "elsewhere/b")
    assert cli(a, "build").returncode == 0
    assert cli(a, "build", "--out", str(tmp_path / "again.json")).returncode == 0
    assert cli(b, "build").returncode == 0
    first = (a / ci.INDEX_REL).read_bytes()
    assert first == (tmp_path / "again.json").read_bytes() == (b / ci.INDEX_REL).read_bytes()
    text = first.decode()
    assert str(tmp_path) not in text and "/home/" not in text
    assert not re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text)  # no timestamps


def test_index_holds_tracked_code_and_head_shas(project):
    idx = index_of(project)
    assert idx["version"] == ci.VERSION
    api = idx["repos"]["api"]
    head = run(["git", "-C", str(project / "api"), "rev-parse", "HEAD"]).stdout.strip()
    assert api["path"] == "api" and api["head"] == head
    assert sorted(api["files"]) == ["app.py", "export_openapi.py", "openapi.json", "util.py"]  # no untracked, no node_modules
    assert api["files"]["openapi.json"] == {"lang": "other"}
    assert sorted(idx["repos"]["web"]["files"]) == ["README.md", "openapi/api.openapi.json", "src/api/schema.d.ts",
                                                   "src/client.ts"]


def test_contract_edges_come_from_the_registry(project):
    (c,) = index_of(project)["contracts"]
    assert {k: c[k] for k in ("id", "type", "provider", "source")} == {
        "id": "items", "type": "openapi", "provider": "api", "source": "openapi.json"}
    assert c["consumers"] == [{"repo": "web", "copy": "openapi/api.openapi.json"}]
    assert [(o["method"], o["path"], o["operation"]) for o in c["operations"]] == [
        ("get", "/items", "list_items"), ("post", "/items", "create_item"), ("get", "/items/{id}", "get_item")]
    assert all(o["line"] > 1 for o in c["operations"])
    lines = OPENAPI.splitlines()
    get, post = c["operations"][0]["line"], c["operations"][1]["line"]  # the method key under its path
    assert lines[get - 2].strip().startswith('"/items"') and lines[get - 1].strip().startswith('"get"')
    assert lines[post - 1].strip().startswith('"post"')


def test_build_without_config_fails(tmp_path):
    out = cli(tmp_path, "build")
    assert out.returncode == 1 and "angon.config.json" in out.stderr


# --- query / explain ---------------------------------------------------------------------------------------------

def test_query_prints_one_line_per_hit(project):
    out = cli(project, "query", "dispatch request")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines()[0] == "handle(method, path, body=None)  function  api/app.py:23  — Dispatch one request."


def test_query_finds_operations_and_fetch_calls(project):
    lines = cli(project, "query", "list items").stdout.splitlines()
    assert any(l.startswith("list_items  operation  api/openapi.json:") and "GET /items" in l for l in lines)
    assert any(l.startswith("listItems(base: string)  function  web/src/client.ts:5") for l in lines)


def test_query_budget_truncates(project):
    lines = cli(project, "query", "items", "--budget", "2").stdout.splitlines()
    assert len(lines) == 3 and re.fullmatch(r"\.\.\. truncated, \d+ more \(.*\)", lines[2])


def test_query_without_a_match_exits_4(project):
    out = cli(project, "query", "zebra")
    assert out.returncode == 4 and "no match" in out.stdout


def test_explain_shows_direct_neighbours(project):
    out = cli(project, "explain", "handle")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines()[0].startswith("handle(method, path, body=None)  function  api/app.py:23")
    assert "imported by: api/export_openapi.py" in out.stdout
    assert "in: app  module  api/app.py:1" in out.stdout
    cls = cli(project, "explain", "Response").stdout
    assert "member: render(self, indent: int=2) -> str  method  api/app.py:" in cls


def test_explain_follows_the_contract_across_repos(project):
    out = cli(project, "explain", "list_items").stdout
    assert "contract items: api/openapi.json -> web/openapi/api.openapi.json" in out
    assert "called by: fetch ${base}/items  fetch  web/src/client.ts:6  — GET in listItems" in out
    fn = cli(project, "explain", "createItem").stdout
    assert "calls: create_item  operation  api/openapi.json:" in fn
    mod = cli(project, "explain", "api/openapi.json").stdout
    assert "contract items: api/openapi.json -> web/openapi/api.openapi.json" in mod


def test_explain_ambiguous_exits_3_and_repo_prefix_narrows(project):
    commit(project / "web", {"src/handle.ts": "export function handle() {}\n"})
    assert cli(project, "build").returncode == 0
    out = cli(project, "explain", "handle")
    assert out.returncode == 3
    assert "ambiguous" in out.stdout and "api/app.py:23" in out.stdout and "web/src/handle.ts:1" in out.stdout
    assert cli(project, "explain", "web:handle").returncode == 0
    assert cli(project, "explain", "a:handle").returncode == 0  # alias


def test_explain_without_a_match_exits_4(project):
    assert cli(project, "explain", "nothing_here").returncode == 4


def test_stale_index_is_named_on_stderr(project):
    assert cli(project, "query", "handle").stderr == ""
    commit(project / "api", {"new.py": "X = 1\n"})
    err = cli(project, "query", "handle").stderr
    assert "stale" in err and "api" in err and "build" in err


def test_query_shows_only_the_first_doc_line(project):
    out = cli(project, "query", "http response")
    assert out.stdout.splitlines()[0] == "Response  class  api/app.py:11  — One HTTP response."
    assert "More text" not in out.stdout


def test_explain_prints_the_full_docstring(project):
    lines = cli(project, "explain", "Response").stdout.splitlines()
    assert lines[:4] == ["Response  class  api/app.py:11  — One HTTP response.",
                         "    One HTTP response.", "", "    More text."]
    assert lines[4].startswith("in: ")


def names_only(root, *args):
    out = cli(root, "query", *args, "--names-only")
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout.splitlines()


def test_query_filters_by_repo_name_or_alias_and_kind(project):
    assert names_only(project, "--repo", "web", "--kind", "function") == [
        "listItems  function  web/src/client.ts:5", "createItem  function  web/src/client.ts:9"]
    assert names_only(project, "--repo", "a", "--kind", "function") == [
        "handle  function  api/app.py:23", "build  function  api/export_openapi.py:5", "helper  function  api/util.py:1"]
    assert names_only(project, "--repo", "api", "--repo", "web", "--kind", "class", "--kind", "interface") == [
        "Response  class  api/app.py:11", "Operations  interface  web/src/api/schema.d.ts:3"]


def test_query_name_regex_alternatives_ignore_case(project):
    assert names_only(project, "--name", "CREATE|list_") == [
        "list_items  operation  api/openapi.json:5", "create_item  operation  api/openapi.json:11",
        "createItem  function  web/src/client.ts:9"]


def test_query_words_are_scored_then_filtered(project):
    assert names_only(project, "list", "--kind", "function") == ["listItems  function  web/src/client.ts:5"]
    assert names_only(project, "list", "--repo", "api") == ["list_items  operation  api/openapi.json:5"]


def test_query_without_words_lists_by_repo_file_line(project):
    assert names_only(project, "--repo", "web") == [
        "README.md  file  web/README.md", "openapi/api.openapi.json  file  web/openapi/api.openapi.json",
        "Item  type  web/src/api/schema.d.ts:2", "Operations  interface  web/src/api/schema.d.ts:3",
        "VERSION  const  web/src/api/schema.d.ts:4", "listItems  function  web/src/client.ts:5",
        "fetch ${base}/items  fetch  web/src/client.ts:6", "createItem  function  web/src/client.ts:9",
        "fetch ${base}/items  fetch  web/src/client.ts:10"]
    lines = cli(project, "query", "--repo", "web", "--kind", "function").stdout.splitlines()
    assert lines == ["listItems(base: string)  function  web/src/client.ts:5  — List all items.",
                     "createItem(base: string, body: NewItem)  function  web/src/client.ts:9"]


def test_query_filters_keep_budget_and_no_match(project):
    lines = cli(project, "query", "--repo", "web", "--budget", "2").stdout.splitlines()
    assert len(lines) == 3 and lines[2].startswith("... truncated, 7 more")
    assert cli(project, "query", "--kind", "nothing").returncode == 4


def test_query_needs_words_or_a_filter(project):
    out = cli(project, "query")
    assert out.returncode == 1 and "--repo" in out.stderr and out.stdout == ""


def test_index_of_another_version_asks_for_a_rebuild(project):
    path = project / ci.INDEX_REL
    path.write_text(json.dumps({**index_of(project), "version": 1}))
    for args in (("query", "handle"), ("explain", "handle")):
        out = cli(project, *args)
        assert out.returncode == 1 and "rebuild" in out.stderr and "code_index.py build" in out.stderr


def test_missing_index_exits_1(tmp_path):
    root = make_project(tmp_path / "p")
    out = cli(root, "query", "x")
    assert out.returncode == 1 and "build" in out.stderr


def test_instance_copy_runs_from_the_rendered_lib(project, tmp_path):
    """Rendered layout: .claude/angon/bin/code_index.py imports angon from ../lib."""
    bin_dir = project / ".claude/angon/bin"
    bin_dir.mkdir(parents=True)
    shutil.copy(SCRIPT, bin_dir / "code_index.py")
    shutil.copytree(TOOLING / "angon", project / ".claude/angon/lib/angon")
    out = run([sys.executable, str(bin_dir / "code_index.py"), "query", "handle"], cwd=tmp_path, check=False)
    assert out.returncode == 0 and "api/app.py:23" in out.stdout, out.stderr
