import json
import os
import sys

import pytest

import make_fixture as mf
from angon.contracts import cli
from angon.contracts.openapi import operations, table
from conftest import TOOLING, run

SPEC = {"paths": {
    "/b": {"post": {"summary": "Make b", "requestBody": {"content": {"application/json": {"schema": {
        "type": "object", "required": ["y", "x"]}}}}, "responses": {"422": {}, "201": {}}}},
    "/a": {"get": {"operationId": "get_a", "responses": {"200": {}}},
           "delete": {"operationId": "del_a", "requestBody": {"content": {"application/json": {"schema": {
               "$ref": "#/components/schemas/DelA"}}}}, "responses": {"204": {}}},
           "parameters": [{"name": "q", "in": "query"}]},
}}


def test_operations_are_sorted_compact_rows():
    assert operations(SPEC) == [
        {"method": "delete", "path": "/a", "operation": "del_a", "body": "DelA", "responses": "204"},
        {"method": "get", "path": "/a", "operation": "get_a", "body": "", "responses": "200"},
        {"method": "post", "path": "/b", "operation": "Make b", "body": "{x, y}", "responses": "201,422"},
    ]


def test_table_aligns_columns():
    lines = table(operations(SPEC)).splitlines()
    assert lines[0].split() == ["METHOD", "PATH", "OPERATION", "BODY", "RESPONSES"]
    assert lines[1].split() == ["DELETE", "/a", "del_a", "DelA", "204"]
    assert lines[2].split() == ["GET", "/a", "get_a", "-", "200"]
    assert len({line.index("/") for line in lines[1:]}) == 1
    assert table([]) == "(no operations)"


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    env = {"HOME": str(home), "GIT_CONFIG_GLOBAL": str(home / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        yield mf.make_fixture(tmp_path_factory.mktemp("shop") / "p", render=True)
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def contracts(shop, *args, check=True):
    return run([sys.executable, str(shop["project_dir"] / ".claude/angon/bin/contracts.py"), *args], check=check)


def test_who_consumes_items_is_web(shop):
    assert contracts(shop, "who-consumes", "items").stdout == "web\n"


def test_list_one_line_per_contract(shop):
    assert contracts(shop, "list").stdout.split() == ["items", "openapi", "api", "->", "web"]


def test_show_lists_the_operations_of_the_committed_source(shop):
    src = shop["repos"]["api"] / "openapi.json"
    committed = src.read_text()
    src.write_text(json.dumps({"paths": {"/dirty": {"get": {"responses": {"200": {}}}}}}))  # working tree only
    try:
        out = contracts(shop, "show", "items").stdout
    finally:
        src.write_text(committed)
    lines = out.splitlines()
    assert lines[0] == "items (openapi) api:openapi.json @ main"
    rows = [line.split() for line in lines[2:]]
    assert rows == [["GET", "/items", "list_items", "-", "200"], ["POST", "/items", "create_item", "NewItem", "200"],
                    ["GET", "/items/{id}", "get_item", "-", "200"]]


def test_show_path_filters_by_prefix(shop):
    rows = contracts(shop, "show", "items", "--path", "/items/").stdout.splitlines()[2:]
    assert [r.split()[:2] for r in rows] == [["GET", "/items/{id}"]]


def test_show_task_reads_the_frozen_copy(shop):
    frozen = shop["project_dir"] / "tasks/0082_items_v2/contract/items.json"
    frozen.parent.mkdir(parents=True)
    frozen.write_text(json.dumps({"paths": {"/v2/items": {"get": {"operationId": "list_v2", "responses": {"200": {}}}}}}))
    out = contracts(shop, "show", "items", "--task", "82").stdout.splitlines()
    assert out[0] == "items (openapi) tasks/0082_items_v2/contract/items.json"
    assert [r.split()[:3] for r in out[2:]] == [["GET", "/v2/items", "list_v2"]]


def test_show_task_without_frozen_copy_names_the_expected_path(shop):
    (shop["project_dir"] / "tasks/0083_consumer").mkdir(parents=True)
    r = contracts(shop, "show", "items", "--task", "0083", check=False)
    assert r.returncode == 1 and r.stdout == ""
    assert "tasks/0083_consumer/contract/items.json" in r.stderr
    r = contracts(shop, "show", "items", "--task", "0099", check=False)
    assert r.returncode == 1 and "tasks/0099_*/contract/items.json" in r.stderr


@pytest.mark.parametrize("cmd", [["show", "nope"], ["who-consumes", "nope"]])
def test_unknown_id_exits_1(shop, cmd):
    r = contracts(shop, *cmd, check=False)
    assert r.returncode == 1 and r.stdout == ""
    assert r.stderr == "contracts: error: unknown contract 'nope' (known: items)\n"


def test_missing_source_on_base_exits_1(shop, tmp_path):
    cfg = json.loads((shop["project_dir"] / ".claude/angon.config.json").read_text())
    cfg["contracts"]["items"]["source"] = "gone.json"
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    (tmp_path / "api").symlink_to(shop["repos"]["api"])
    r = run([sys.executable, "-m", "angon", "contracts", "--project-dir", str(tmp_path), "show", "items"],
            cwd=TOOLING, check=False)
    assert r.returncode == 1 and "api: gone.json not found on refs/heads/main" in r.stderr


def test_file_and_narrative_show(tmp_path):
    from conftest import git_repo
    git_repo(tmp_path / "api", {"corpus.yaml": "a: 1\n"}, branch="trunk")
    cfg = {"repos": [{"name": "api", "base_branch": "trunk"}, {"name": "web"}],
           "contracts": {"corpus": {"type": "file", "provider": "api", "source": "corpus.yaml",
                                    "consumers": [{"repo": "web", "copy": "c.yaml"}]},
                         "proxy": {"type": "narrative", "provider": "api"}}}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    import hashlib
    from contextlib import redirect_stdout
    from io import StringIO
    buf = StringIO()
    with redirect_stdout(buf):
        assert cli.main(["show", "corpus"], project_dir=tmp_path) == 0
        assert cli.main(["show", "proxy"], project_dir=tmp_path) == 0
        assert cli.main(["who-consumes", "proxy"], project_dir=tmp_path) == 0
    assert buf.getvalue().splitlines() == [
        "corpus (file) api:corpus.yaml @ trunk",
        f"sha256 {hashlib.sha256(b'a: 1' + bytes([10])).hexdigest()}",
        "size 5",
        "proxy (narrative): described in docs/api-contracts.md",
    ]


def test_contracts_commands_in_rendered_allowlist(shop):
    allow = json.loads((shop["project_dir"] / ".claude/settings.json").read_text())["permissions"]["allow"]
    for cmd in ("list", "show *", "who-consumes *", "diff *", "check"):
        assert f"Bash(python3 .claude/angon/bin/contracts.py {cmd})" in allow
    # `check --task` runs project commands: it stays on ask (an exact `check` rule does not match it)
    assert not any("contracts.py check " in a for a in allow)


def test_check_on_the_fixture_in_sync_then_broken_copy(shop):
    r = contracts(shop, "check")
    assert (r.returncode, r.stdout) == (0, "items  web  ok\n")
    state = json.loads((shop["project_dir"] / ".claude/angon/state/contracts.json").read_text())
    assert state["contracts"] == {"items": {"consumers": {"web": "ok"}}} and set(state["base_shas"]) == {"api", "web"}
    web = shop["repos"]["web"]
    (web / "openapi/api.openapi.json").write_text('{"broken": true}\n')
    run(["git", "-C", str(web), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "[0001] break the copy"])
    try:
        r = contracts(shop, "check", check=False)
        assert (r.returncode, r.stdout) == (1, "items  web  drift\n")
    finally:
        run(["git", "-C", str(web), "reset", "-q", "--hard", "HEAD~1"])


# --- diff (ADR 0013 section 5) ----------------------------------------------------------------------------------

def git_api(shop, *args):
    return run(["git", "-C", str(shop["repos"]["api"]), "-c", "user.email=t@t", "-c", "user.name=t", *args])


def test_diff_on_the_base_branch_is_no_change(shop):
    r = contracts(shop, "diff", "items")
    assert (r.returncode, r.stdout) == (0, "items (openapi) api:openapi.json main -> main\nno change\n")


def test_diff_vs_the_providers_current_branch(shop):
    src = shop["repos"]["api"] / "openapi.json"
    spec = json.loads(src.read_text())
    spec["paths"]["/items/{id}"]["delete"] = spec["paths"]["/items/{id}"].pop("get")
    spec["components"]["schemas"]["NewItem"]["required"].append("sku")
    git_api(shop, "checkout", "-qb", "feature/0090-items-v2")
    try:
        src.write_text(json.dumps(spec, indent=2) + "\n")
        git_api(shop, "commit", "-qam", "[0090] items v2")
        src.write_text("{}\n")  # the working tree is never read
        r = contracts(shop, "diff", "items")
    finally:
        git_api(shop, "checkout", "-qf", "main")
        git_api(shop, "branch", "-qD", "feature/0090-items-v2")
    assert r.returncode == 0  # informational: breaking is not an error
    assert r.stdout.splitlines() == [
        "items (openapi) api:openapi.json main -> feature/0090-items-v2",
        "breaking",
        "  additive  operation DELETE /items/{id} added",
        "  breaking  operation GET /items/{id} removed",
        "  breaking  NewItem.sku: new required property (request)",
    ]


def test_diff_task_reads_the_frozen_copy(shop):
    spec = json.loads((shop["repos"]["api"] / "openapi.json").read_text())
    spec["paths"]["/tags"] = {"get": {"operationId": "list_tags", "responses": {"200": {}}}}
    spec["components"]["schemas"]["Item"]["required"].append("sku")
    frozen = shop["project_dir"] / "tasks/0091_tags/contract/items.json"
    frozen.parent.mkdir(parents=True)
    frozen.write_text(json.dumps(spec))
    assert contracts(shop, "diff", "items", "--task", "91").stdout.splitlines() == [
        "items (openapi) api:openapi.json main -> tasks/0091_tags/contract/items.json",
        "additive",
        "  additive  operation GET /tags added",
        "  additive  Item.sku: new required property (response only)",
    ]


def test_diff_file_any_change_is_breaking_and_narrative_refuses(tmp_path):
    from conftest import git_repo
    git_repo(tmp_path / "api", {"corpus.yaml": "a: 1\n"})
    (tmp_path / "tasks/0005_corpus/contract").mkdir(parents=True)
    (tmp_path / "tasks/0005_corpus/contract/corpus.yaml").write_text("a: 2\n")
    cfg = {"repos": [{"name": "api"}],
           "contracts": {"corpus": {"type": "file", "provider": "api", "source": "corpus.yaml"},
                         "proxy": {"type": "narrative", "provider": "api"}}}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        assert cli.main(["diff", "corpus", "--task", "5"], project_dir=tmp_path) == 0
        assert cli.main(["diff", "proxy"], project_dir=tmp_path) == 1
    lines = out.getvalue().splitlines()
    assert lines[:2] == ["corpus (file) api:corpus.yaml main -> tasks/0005_corpus/contract/corpus.yaml", "breaking"]
    assert lines[2].startswith("  breaking  corpus.yaml changed (sha256 ") and len(lines) == 3
    assert err.getvalue() == "contracts: error: proxy is narrative: it has no source to diff\n"
